"""Paso 6. Analítica con Spark SQL sobre la capa clean (resultados R1, R2, R3).

R1. Demanda por día y hora: matriz 7 × 24 con el promedio de viajes por hora,
    dividiendo el conteo entre las veces que el día aparece en el periodo.
R2. Desbalance recurrente: IDB = (R − A) / (R + A) por estación y día; una
    estación es recurrente cuando |IDB| ≥ umbral en al menos la proporción
    configurada de los días con un mínimo de movimientos.
R3. Días laborables contra fines de semana: promedio de viajes por día, perfil
    horario normalizado y duración mediana.

Los resultados se guardan en curated/ como Parquet, los indicadores K1–K3 en
reportes/kpis.json y un documento JSON Lines por cicloestación.
"""
from __future__ import annotations

import shutil

from .comun import Rutas, escribir_json, registro, sesion_spark

log = registro("analitica")


def registrar_vistas(spark, cfg: dict, rutas: Rutas) -> None:
    spark.read.parquet(str(rutas.clean_integrados)).createOrReplaceTempView("viajes")
    spark.read.parquet(str(rutas.clean_estaciones)).createOrReplaceTempView("estaciones")
    p = cfg["periodo"]
    festivos = ", ".join(f"'{d}'" for d in cfg.get("dias_festivos", [])) or "''"
    spark.sql(f"""
        SELECT fecha,
               ((dayofweek(fecha) + 5) % 7) + 1 AS dia_semana,
               CASE WHEN ((dayofweek(fecha) + 5) % 7) + 1 >= 6 THEN 'fin_de_semana'
                    WHEN date_format(fecha, 'yyyy-MM-dd') IN ({festivos}) THEN 'festivo'
                    ELSE 'laborable' END AS tipo_dia
        FROM (SELECT explode(sequence(to_date('{p["inicio"]}'), to_date('{p["fin"]}'),
                                      interval 1 day)) AS fecha)
    """).createOrReplaceTempView("calendario")


SQL_R1 = """
WITH conteo AS (SELECT dia_semana, hora, count(*) AS viajes FROM viajes GROUP BY dia_semana, hora),
     dias AS (SELECT dia_semana, count(*) AS n_dias FROM calendario GROUP BY dia_semana),
     malla AS (SELECT d.dia_semana, h.hora FROM dias d
               CROSS JOIN (SELECT explode(sequence(0, 23)) AS hora) h)
SELECT m.dia_semana, m.hora, coalesce(c.viajes, 0) AS viajes, d.n_dias,
       coalesce(c.viajes, 0) / d.n_dias AS promedio_viajes
FROM malla m JOIN dias d USING (dia_semana)
LEFT JOIN conteo c ON c.dia_semana = m.dia_semana AND c.hora = m.hora
ORDER BY m.dia_semana, m.hora
"""

SQL_ACTIVIDAD = """
WITH r AS (SELECT estacion_retiro AS estacion_id, count(*) AS retiros FROM viajes GROUP BY 1),
     a AS (SELECT estacion_arribo AS estacion_id, count(*) AS arribos FROM viajes GROUP BY 1)
SELECT estacion_id, coalesce(retiros, 0) AS retiros, coalesce(arribos, 0) AS arribos,
       coalesce(retiros, 0) + coalesce(arribos, 0) AS actividad
FROM r FULL OUTER JOIN a USING (estacion_id)
ORDER BY actividad DESC
"""

SQL_IDB_DIARIO = """
WITH movs AS (
    SELECT estacion_retiro AS estacion_id, fecha, 1 AS r, 0 AS a FROM viajes
    UNION ALL
    SELECT estacion_arribo AS estacion_id, to_date(ts_arribo) AS fecha, 0 AS r, 1 AS a FROM viajes)
SELECT estacion_id, fecha, sum(r) AS retiros, sum(a) AS arribos,
       (sum(r) - sum(a)) / (sum(r) + sum(a)) AS idb
FROM movs GROUP BY estacion_id, fecha
"""

SQL_DESBALANCE = """
SELECT estacion_id,
       count(*) AS dias_con_movimiento,
       sum(CASE WHEN retiros + arribos >= {minimo} THEN 1 ELSE 0 END) AS dias_evaluados,
       sum(CASE WHEN retiros + arribos >= {minimo} AND abs(idb) >= {umbral} THEN 1 ELSE 0 END)
           AS dias_desbalance,
       avg(CASE WHEN retiros + arribos >= {minimo} THEN idb END) AS idb_promedio
FROM idb_diario GROUP BY estacion_id
"""

SQL_R3 = """
WITH v AS (SELECT tipo_dia, count(*) AS viajes,
                  percentile_approx(duracion_min, 0.5, 10000) AS duracion_mediana_min
           FROM viajes WHERE tipo_dia IN ('laborable', 'fin_de_semana') GROUP BY tipo_dia),
     d AS (SELECT tipo_dia, count(*) AS n_dias FROM calendario GROUP BY tipo_dia)
SELECT v.tipo_dia, v.viajes, d.n_dias, v.viajes / d.n_dias AS promedio_viajes_dia,
       v.duracion_mediana_min
FROM v JOIN d USING (tipo_dia)
"""

SQL_PERFIL = """
WITH c AS (SELECT tipo_dia, hora, count(*) AS viajes FROM viajes
           WHERE tipo_dia IN ('laborable', 'fin_de_semana') GROUP BY tipo_dia, hora),
     malla AS (SELECT t.tipo_dia, h.hora
               FROM (SELECT explode(array('laborable', 'fin_de_semana')) AS tipo_dia) t
               CROSS JOIN (SELECT explode(sequence(0, 23)) AS hora) h)
SELECT m.tipo_dia, m.hora, coalesce(c.viajes, 0) AS viajes,
       100.0 * coalesce(c.viajes, 0) / sum(coalesce(c.viajes, 0)) OVER (PARTITION BY m.tipo_dia)
           AS pct_viajes
FROM malla m LEFT JOIN c ON c.tipo_dia = m.tipo_dia AND c.hora = m.hora
ORDER BY m.tipo_dia, m.hora
"""

SQL_DOCUMENTOS = """
WITH ph AS (
    SELECT estacion_id, hora, sum(r) AS retiros, sum(a) AS arribos FROM (
        SELECT estacion_retiro AS estacion_id, hora, 1 AS r, 0 AS a FROM viajes
        UNION ALL
        SELECT estacion_arribo AS estacion_id, hour(ts_arribo) AS hora, 0 AS r, 1 AS a FROM viajes)
    GROUP BY estacion_id, hora),
perfil AS (SELECT estacion_id,
                  sort_array(collect_list(struct(hora, retiros, arribos))) AS perfil_horario
           FROM ph GROUP BY estacion_id)
SELECT act.estacion_id AS _id,
       e.nombre,
       CASE WHEN e.lat IS NOT NULL THEN named_struct('type', 'Point',
            'coordinates', array(e.lon, e.lat)) END AS ubicacion,
       named_struct('retiros', act.retiros, 'arribos', act.arribos,
                    'total', act.actividad) AS actividad,
       perfil.perfil_horario,
       named_struct('idb_promedio', round(d.idb_promedio, 4),
                    'dias_evaluados', d.dias_evaluados,
                    'dias_desbalance', d.dias_desbalance,
                    'recurrente', d.recurrente) AS desbalance
FROM actividad act
LEFT JOIN estaciones e ON e.estacion_id = act.estacion_id
LEFT JOIN perfil ON perfil.estacion_id = act.estacion_id
LEFT JOIN desbalance d ON d.estacion_id = act.estacion_id
ORDER BY act.actividad DESC
"""


def ejecutar(cfg: dict) -> dict:
    spark = sesion_spark(cfg)
    rutas = Rutas.desde(cfg)
    registrar_vistas(spark, cfg, rutas)
    db = cfg["desbalance"]
    salida = rutas.curated

    def guardar(nombre: str, df):
        df.write.mode("overwrite").parquet(str(salida / nombre))
        spark.read.parquet(str(salida / nombre)).createOrReplaceTempView(nombre)
        return spark.table(nombre)

    r1 = guardar("r1_demanda_dia_hora", spark.sql(SQL_R1))
    act = guardar("actividad", spark.sql(SQL_ACTIVIDAD))
    spark.sql(SQL_IDB_DIARIO).createOrReplaceTempView("idb_diario_tmp")
    guardar("idb_diario", spark.table("idb_diario_tmp"))
    des = spark.sql(SQL_DESBALANCE.format(minimo=db["movimientos_minimos_dia"], umbral=db["umbral_idb"]))
    des = des.selectExpr("*", f"dias_evaluados > 0 AND dias_desbalance >= "
                              f"{db['proporcion_dias_recurrente']} * dias_evaluados AS recurrente")
    des = guardar("desbalance", des)
    r3 = guardar("r3_tipo_dia", spark.sql(SQL_R3))
    guardar("r3_perfil_horario", spark.sql(SQL_PERFIL))

    # Documentos por cicloestación (JSON Lines), como en una base documental.
    tmp = salida / "_estaciones_jsonl"
    spark.sql(SQL_DOCUMENTOS).coalesce(1).write.mode("overwrite").json(str(tmp))
    parte = next(tmp.glob("part-*.json"))
    shutil.move(str(parte), salida / "estaciones.jsonl")
    shutil.rmtree(tmp)

    # Indicadores.
    total = spark.table("viajes").count()
    dias_periodo = spark.table("calendario").count()
    mediana_global = spark.sql(
        "SELECT percentile_approx(duracion_min, 0.5, 10000) AS m FROM viajes").first()["m"]
    r3_filas = {r["tipo_dia"]: r.asDict() for r in r3.collect()}
    d = des.selectExpr("sum(CASE WHEN dias_evaluados > 0 THEN 1 ELSE 0 END) AS evaluadas",
                       "sum(CASE WHEN recurrente THEN 1 ELSE 0 END) AS recurrentes").first()
    evaluadas, recurrentes = d["evaluadas"] or 0, d["recurrentes"] or 0
    suma_r1 = r1.agg({"viajes": "sum"}).first()[0]
    suma_ret = act.agg({"retiros": "sum"}).first()[0]

    kpis = {
        "K1_viajes_promedio_por_dia": round(total / dias_periodo, 2),
        "K2_duracion_mediana_min": {
            "global": round(mediana_global, 2),
            **{t: round(f["duracion_mediana_min"], 2) for t, f in r3_filas.items()},
        },
        "K3_pct_estaciones_desbalance_recurrente": round(100.0 * recurrentes / evaluadas, 2)
        if evaluadas else None,
        "detalle": {
            "viajes_validos": total,
            "dias_periodo": dias_periodo,
            "estaciones_evaluadas": evaluadas,
            "estaciones_recurrentes": recurrentes,
            "r3": r3_filas,
        },
        # Validez: curated debe reproducir el total de clean.
        "validacion": {
            "r1_reproduce_total": suma_r1 == total,
            "actividad_reproduce_total": suma_ret == total,
        },
    }
    escribir_json(rutas.reportes / "kpis.json", kpis)
    log.info("K1=%s K2=%s K3=%s", kpis["K1_viajes_promedio_por_dia"],
             kpis["K2_duracion_mediana_min"], kpis["K3_pct_estaciones_desbalance_recurrente"])
    return kpis
