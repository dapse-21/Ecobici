"""Paso 2. Diagnóstico de calidad de los viajes (Tabla 3 del diseño).

Mide las seis dimensiones sobre los datos crudos unificados, antes de excluir
nada, y guarda el reporte en curated/reportes/calidad.json. La integridad
referencial se completa en el paso 5, cuando el catálogo ya está limpio.
"""
from __future__ import annotations

from pyspark.sql import functions as F

from . import limpieza as L
from .comun import Rutas, escribir_json, registro, sesion_spark

log = registro("calidad")


def _pct(parte: int, total: int) -> float:
    return round(100.0 * parte / total, 4) if total else 0.0


def consistencia(rutas: Rutas) -> dict:
    """Nombres de columna y formato de fecha de cada archivo mensual."""
    archivos, variantes = [], []
    for ruta in sorted(rutas.raw_viajes.glob("*.csv")):
        enc = L.leer_encabezado(ruta)
        mapa = L.mapa_columnas(enc)
        if enc not in variantes:
            variantes.append(enc)
        with open(ruta, encoding="utf-8-sig") as f:
            f.readline()
            muestra = f.readline().split(",")
        col_fecha = next(k for k, v in mapa.items() if v == "fecha_retiro")
        fecha = muestra[enc.index(col_fecha)] if len(muestra) == len(enc) else ""
        archivos.append({
            "archivo": ruta.name,
            "variante_encabezado": variantes.index(enc) + 1,
            "formato_fecha": "AAAA-MM-DD" if "-" in fecha else "DD/MM/AAAA" if "/" in fecha else "?",
        })
    return {
        "variantes_de_encabezado": [dict(zip(v, (L.mapa_columnas(v)[c] for c in v))) for v in variantes],
        "formatos_de_fecha": sorted({a["formato_fecha"] for a in archivos}),
        "archivos": archivos,
        "decision": "Se unifican al esquema canónico antes de unir los archivos.",
    }


def integridad_temporal(conteos: dict[str, int], cfg: dict) -> dict:
    ref = cfg.get("referencia_oficial") or {}
    tol = cfg["calidad"]["tolerancia_referencia"]
    total = sum(conteos.values())
    res: dict = {"conteo_por_mes": conteos, "total": total, "tolerancia": tol}
    if ref.get("viajes_anuales"):
        dif = (total - ref["viajes_anuales"]) / ref["viajes_anuales"]
        res["anual"] = {"oficial": ref["viajes_anuales"], "diferencia": round(dif, 4),
                        "revisar": abs(dif) > tol}
    mensual = ref.get("mensual") or {}
    res["meses_a_revisar"] = [
        m for m, oficial in mensual.items()
        if oficial and abs((conteos.get(m, 0) - oficial) / oficial) > tol
    ]
    if not ref.get("viajes_anuales") and not mensual:
        res["nota"] = "Sin cifra oficial configurada en params.yaml (referencia_oficial)."
    return res


def ejecutar(cfg: dict) -> dict:
    spark = sesion_spark(cfg)
    rutas = Rutas.desde(cfg)
    c = cfg["calidad"]
    crudo = L.leer_viajes(spark, rutas).cache()
    total = crudo.count()

    # Completitud: % de nulos (o vacíos) por columna original.
    nulos = crudo.select([
        F.sum(F.when(F.col(k).isNull() | (F.trim(F.col(k).cast("string")) == ""), 1)
              .otherwise(0)).alias(k) for k in L.CANONICAS
    ]).first().asDict()

    # Validez: duración y edad fuera de rango (sobre registros con marca de tiempo).
    tip = L.tipar_y_derivar(crudo.withColumnRenamed("edad", "edad_original")
                            .withColumn("edad", F.col("edad_original")), cfg)
    v = tip.select(
        F.sum(F.when(F.col("ts_retiro").isNull() | F.col("ts_arribo").isNull(), 1).otherwise(0)).alias("ts_invalida"),
        F.sum(F.when(F.col("duracion_min") < c["duracion_min_minutos"], 1).otherwise(0)).alias("dur_baja"),
        F.sum(F.when(F.col("duracion_min") > c["duracion_max_minutos"], 1).otherwise(0)).alias("dur_alta"),
        F.sum(F.when(F.col("edad_original").isNotNull() & F.col("edad").isNull(), 1).otherwise(0)).alias("edad_fuera"),
    ).first().asDict()

    # Unicidad.
    distintos = crudo.select("huella").distinct().count()

    conteos = {f"{r['anio']}-{r['mes']:02d}": r["n"] for r in
               crudo.groupBy("anio", "mes").agg(F.count("*").alias("n")).orderBy("anio", "mes").collect()
               if r["anio"] is not None}

    reporte = {
        "registros_leidos": total,
        "completitud": {"pct_nulos_por_columna": {k: _pct(n or 0, total) for k, n in nulos.items()}},
        "validez": {
            "pct_fecha_hora_invalida": _pct(v["ts_invalida"] or 0, total),
            "pct_duracion_menor_al_minimo": _pct(v["dur_baja"] or 0, total),
            "pct_duracion_mayor_al_maximo": _pct(v["dur_alta"] or 0, total),
            "pct_edad_fuera_de_rango": _pct(v["edad_fuera"] or 0, total),
        },
        "unicidad": {"duplicados": total - distintos, "pct_duplicados": _pct(total - distintos, total)},
        "consistencia": consistencia(rutas),
        "integridad_referencial": "Se mide en el paso 5 (reportes/integracion.json).",
        "integridad_temporal": integridad_temporal(conteos, cfg),
    }
    crudo.unpersist()
    escribir_json(rutas.reportes / "calidad.json", reporte)
    log.info("Calidad: %d registros, %.2f %% duplicados", total, reporte["unicidad"]["pct_duplicados"])
    return reporte
