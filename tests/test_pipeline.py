"""Pruebas del pipeline con datos pequeños (sintéticos y construidos a mano)."""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ))

from ecobici import analitica, limpieza, nosql, sinteticos  # noqa: E402
from ecobici.comun import Rutas, cargar_config, detener_spark, sesion_spark  # noqa: E402


@pytest.fixture(scope="session")
def cfg(tmp_path_factory):
    base = tmp_path_factory.mktemp("datos")
    c = cargar_config(rutas={"datos": str(base)}, spark={"master": "local[2]", "particiones_shuffle": 2},
                     nosql={"motor": "memoria"})
    yield c
    detener_spark()


@pytest.fixture(scope="session")
def spark(cfg):
    return sesion_spark(cfg)


@pytest.fixture(scope="session")
def ejecucion(cfg, spark):
    import run_pipeline

    resumen_sint = sinteticos.generar(Rutas.desde(cfg), 2024, [3, 9], viajes_por_dia=80, n_estaciones=20)
    res = run_pipeline.correr(cfg, detener=False)
    return resumen_sint, res


# --- Unidades -----------------------------------------------------------------

def test_encabezados_de_ambas_variantes_se_unifican():
    for enc in (sinteticos.ENCABEZADO_A, sinteticos.ENCABEZADO_B):
        assert sorted(limpieza.mapa_columnas(enc).values()) == sorted(limpieza.CANONICAS)


def test_encabezado_incompleto_falla():
    with pytest.raises(ValueError):
        limpieza.mapa_columnas(["Genero_Usuario", "Bici"])


def test_normalizar_id(spark):
    from pyspark.sql import functions as F

    df = spark.createDataFrame([(" 007",), ("0",), ("12 ",), ("",), (None,), ("000",)], "v string")
    res = [r[0] for r in df.select(limpieza.normalizar_id(F.col("v"))).collect()]
    assert res == ["7", "0", "12", None, None, "0"]


def _fila(est_r, f_r, h_r, est_a, f_a, h_a, edad=30, genero="F"):
    return (genero, edad, "1", est_r, f_r, h_r, est_a, f_a, h_a, "x.csv", 2024, 1)


def test_validacion_y_tipado(cfg, spark):
    filas = [
        _fila("1", "15/01/2024", "08:00:00", "2", "15/01/2024", "08:20:00"),         # válido
        _fila("1", "2024-01-15", "23:50:00", "2", "2024-01-16", "0:10:00"),          # cruza medianoche
        _fila(None, "15/01/2024", "08:00:00", "2", "15/01/2024", "08:20:00"),        # sin estación
        _fila("1", "31/02/2024", "08:00:00", "2", "15/01/2024", "08:20:00"),         # fecha inválida
        _fila("1", "15/01/2024", "08:00:00", "2", "15/01/2024", "08:00:30"),         # < 1 min
        _fila("1", "15/01/2024", "08:00:00", "2", "15/01/2024", "12:00:00"),         # > 180 min
        _fila("1", "15/01/2023", "08:00:00", "2", "15/01/2023", "08:20:00"),         # fuera del periodo
        _fila("1", "15/01/2024", "08:00:00", "2", "15/01/2024", "08:20:00", 120, ""),  # edad y género sin dato
    ]
    esquema = ("genero string, edad int, bici string, estacion_retiro string, fecha_retiro string, "
               "hora_retiro string, estacion_arribo string, fecha_arribo string, hora_arribo string, "
               "archivo_origen string, anio int, mes int")
    df = limpieza.validar(limpieza.tipar_y_derivar(spark.createDataFrame(filas, esquema), cfg), cfg)
    r = df.collect()
    assert [x["motivo_rechazo"] for x in r] == [
        None, None, "sin_estacion_retiro", "fecha_hora_retiro_invalida",
        "duracion_menor_al_minimo", "duracion_mayor_al_maximo", "fuera_de_periodo", None]
    assert r[0]["duracion_min"] == 20 and r[0]["hora"] == 8 and r[0]["dia_semana"] == 1
    assert r[0]["tipo_dia"] == "laborable"
    assert r[1]["duracion_min"] == 20  # medianoche medida con marcas de tiempo completas
    assert r[7]["edad"] is None and r[7]["genero"] == limpieza.SIN_DATO


def test_tipo_de_dia_excluye_festivos(cfg, spark):
    filas = [_fila("1", d, "10:00:00", "2", d, "10:20:00") for d in
             ("05/02/2024", "06/02/2024", "10/02/2024")]  # festivo lunes, martes, sábado
    esquema = ("genero string, edad int, bici string, estacion_retiro string, fecha_retiro string, "
               "hora_retiro string, estacion_arribo string, fecha_arribo string, hora_arribo string, "
               "archivo_origen string, anio int, mes int")
    tipos = [x["tipo_dia"] for x in
             limpieza.tipar_y_derivar(spark.createDataFrame(filas, esquema), cfg).collect()]
    assert tipos == ["festivo", "laborable", "fin_de_semana"]


def test_idb_y_desbalance_recurrente(cfg, spark):
    # Estación A: 2 días con 8 retiros y 2 arribos (IDB 0.6) y 1 día con 3 movimientos.
    # Estación B: recibe esos viajes; C y D quedan balanceadas.
    filas = []
    for dia in (2, 3):
        t = datetime(2024, 1, dia, 8)
        filas += [("A", "B", t, t, dia)] * 8 + [("B", "A", t, t, dia)] * 2
        filas += [("C", "D", t, t, dia)] * 5 + [("D", "C", t, t, dia)] * 5
    t = datetime(2024, 1, 4, 8)
    filas += [("A", "B", t, t, 4)] * 3
    df = spark.createDataFrame(filas, "estacion_retiro string, estacion_arribo string, "
                                      "ts_retiro timestamp, ts_arribo timestamp, d int")
    df.selectExpr("*", "to_date(ts_retiro) AS fecha").createOrReplaceTempView("viajes")
    spark.sql(analitica.SQL_IDB_DIARIO).createOrReplaceTempView("idb_diario")
    db = cfg["desbalance"]
    des = {r["estacion_id"]: r for r in spark.sql(analitica.SQL_DESBALANCE.format(
        minimo=db["movimientos_minimos_dia"], umbral=db["umbral_idb"])).collect()}
    assert des["A"]["dias_con_movimiento"] == 3 and des["A"]["dias_evaluados"] == 2
    assert des["A"]["dias_desbalance"] == 2 and des["A"]["idb_promedio"] == pytest.approx(0.6)
    assert des["B"]["idb_promedio"] == pytest.approx(-0.6)
    assert des["C"]["dias_desbalance"] == 0 and des["C"]["idb_promedio"] == 0


# --- Pipeline completo ----------------------------------------------------------

def test_pipeline_conserva_todos_los_registros(ejecucion):
    sint, res = ejecucion
    lim = res["03_limpieza"]
    assert lim["leidos"] == sint["viajes"] == res["02_calidad"]["registros_leidos"]
    assert lim["validos"] + lim["cuarentena"] == lim["leidos"]
    for motivo in ("sin_estacion_retiro", "fecha_hora_retiro_invalida", "duracion_menor_al_minimo",
                   "duracion_mayor_al_maximo", "duplicado"):
        assert lim["por_motivo"].get(motivo, 0) > 0, motivo


def test_catalogo_rechaza_documentos_defectuosos(ejecucion):
    _, res = ejecucion
    est = res["04_estaciones"]
    assert est["cuarentena"] == {"identificador_repetido": 2, "sin_geometria": 1, "fuera_de_cdmx": 1}
    assert est["validas"] == 19  # 20 generadas menos la que tiene id repetido


def test_integracion_y_validez(ejecucion, cfg):
    _, res = ejecucion
    integ = res["05_integracion"]
    assert integ["conteo_preservado"]
    assert "9999" in {e["id"] for e in integ["estaciones_fuera_de_catalogo"]}
    kpis = res["06_analitica"]
    assert all(kpis["validacion"].values())
    assert kpis["detalle"]["viajes_validos"] == res["03_limpieza"]["validos"]
    assert 0 <= kpis["K3_pct_estaciones_desbalance_recurrente"] <= 100
    ref = kpis["K2_duracion_mediana_min"]
    assert 5 < ref["global"] < 30 and {"laborable", "fin_de_semana"} <= ref.keys()


def test_salidas_curated(ejecucion, cfg):
    rutas = Rutas.desde(cfg)
    docs = [json.loads(x) for x in (rutas.curated / "estaciones.jsonl").read_text().splitlines()]
    assert docs and {"_id", "actividad", "perfil_horario", "desbalance"} <= docs[0].keys()
    assert all(len(d["perfil_horario"]) <= 24 for d in docs)
    for f in ("tablero.html", "g1_demanda.png", "g2_desbalance.png", "g3_perfiles.png"):
        assert (rutas.figuras / f).stat().st_size > 0
    manifiesto = json.loads(rutas.manifiesto.read_text())
    assert all(len(a["sha256"]) == 64 for a in manifiesto["archivos"])


def test_nosql_carga_y_consultas(ejecucion, cfg):
    _, res = ejecucion
    r = res["07_nosql"]
    assert r["carga"]["recuperacion_ok"]
    assert r["carga"]["documentos_en_coleccion"] == r["carga"]["documentos_cargados"] > 0
    assert r["verificacion"]["reproduce_total_viajes"]
    c1 = r["C1_redistribucion"]
    assert all(f["idb_promedio"] > 0 for f in c1)
    assert [f["actividad"] for f in c1] == sorted((f["actividad"] for f in c1), reverse=True)
    c2 = r["C2_retiros_hora"]["estaciones"]
    assert c2 and [f["retiros"] for f in c2] == sorted((f["retiros"] for f in c2), reverse=True)
    grupos = {g["grupo"]: g for g in r["C3_clasificacion_idb"]}
    assert set(grupos) <= {"acumula", "equilibrio", "pierde"}
    evaluadas = res["06_analitica"]["detalle"]["estaciones_evaluadas"]
    assert sum(g["estaciones"] for g in grupos.values()) == evaluadas
    assert sum(g["recurrentes"] for g in grupos.values()) == res["06_analitica"]["detalle"]["estaciones_recurrentes"]


def test_nosql_recarga_es_idempotente(ejecucion, cfg):
    import mongomock

    rutas = Rutas.desde(cfg)
    docs = nosql.leer_documentos(rutas)
    db = mongomock.MongoClient()["ecobici"]
    nosql.cargar(db, docs, {"detalle": {}})
    segunda = nosql.cargar(db, docs, {"detalle": {}})
    assert segunda["insertados"] == 0 and segunda["documentos_en_coleccion"] == len(docs)


def test_url_mongodb():
    url = nosql.url_mongodb("7.0.14")
    assert url.startswith("https://fastdl.mongodb.org/") and url.endswith("-7.0.14.tgz")
