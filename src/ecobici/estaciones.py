"""Paso 4. Lectura NoSQL del catálogo de cicloestaciones (GeoJSON del SIEG).

El GeoJSON se trata como una colección de documentos con esquema en lectura:
se infiere la estructura anidada, se documenta con printSchema() y se aplana
con explode(features) a una fila por cicloestación (id, nombre, lon, lat, en
el orden de coordenadas del RFC 7946). Los documentos que incumplen las reglas
del catálogo se envían a la cuarentena con su motivo.
"""
from __future__ import annotations

import json
from pathlib import Path

from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql.types import StructType

from .comun import RAIZ, Rutas, escribir_json, registro, sesion_spark
from .limpieza import normalizar_id

log = registro("estaciones")


def leer_documentos(spark, cfg: dict, rutas: Rutas):
    lector = spark.read.option("multiLine", True).option("mode", "PERMISSIVE")
    fijo = cfg["estaciones"].get("esquema_fijo")
    if fijo:
        ruta = Path(fijo) if Path(fijo).is_absolute() else RAIZ / fijo
        lector = lector.schema(StructType.fromJson(json.loads(ruta.read_text(encoding="utf-8"))))
    archivos = sorted(str(p) for p in rutas.raw_estaciones.glob("*json"))
    if not archivos:
        raise FileNotFoundError(f"No hay GeoJSON en {rutas.raw_estaciones}")
    # Varias capturas con atributos distintos se reúnen en un solo esquema inferido.
    return lector.json(archivos)


def aplanar(docs, cfg: dict):
    e = cfg["estaciones"]
    feats = docs.select(F.explode("features").alias("f"))
    props = feats.select("f.properties.*", F.col("f.geometry.coordinates").alias("_coords"))
    return props.select(
        normalizar_id(F.col(e["campo_id"])).alias("estacion_id"),
        F.col(e["campo_nombre"]).cast("string").alias("nombre"),
        F.col("_coords")[0].cast("double").alias("lon"),
        F.col("_coords")[1].cast("double").alias("lat"),
        F.to_json(F.struct(*[c for c in props.columns if c != "_coords"])).alias("atributos"),
    )


def validar(df, cfg: dict):
    lim = cfg["limites_cdmx"]
    n_id = F.count("*").over(Window.partitionBy("estacion_id"))
    dentro = (F.col("lat").between(lim["lat_min"], lim["lat_max"])
              & F.col("lon").between(lim["lon_min"], lim["lon_max"]))
    motivo = (F.when(F.col("estacion_id").isNull(), "sin_identificador")
              .when(n_id > 1, "identificador_repetido")
              .when(F.col("lon").isNull() | F.col("lat").isNull(), "sin_geometria")
              .when(~dentro, "fuera_de_cdmx"))
    return df.withColumn("motivo_rechazo", motivo)


def ejecutar(cfg: dict) -> dict:
    spark = sesion_spark(cfg)
    rutas = Rutas.desde(cfg)
    docs = leer_documentos(spark, cfg, rutas)
    docs.printSchema()
    escribir_json(rutas.reportes / "esquema_estaciones.json", json.loads(docs.schema.json()))

    corruptos = 0
    if "_corrupt_record" in docs.columns:
        corruptos = docs.filter(F.col("_corrupt_record").isNotNull()).count()
        docs = docs.filter(F.col("_corrupt_record").isNull())

    est = validar(aplanar(docs, cfg), cfg).cache()
    validas = est.filter(F.col("motivo_rechazo").isNull()).drop("motivo_rechazo")
    rechazadas = est.filter(F.col("motivo_rechazo").isNotNull())
    # El JSON es texto sin comprimir: sólo vive en raw; aguas abajo, Parquet.
    validas.write.mode("overwrite").parquet(str(rutas.clean_estaciones))
    rechazadas.write.mode("overwrite").parquet(str(rutas.cuarentena_estaciones))

    resumen = {
        "documentos": est.count(),
        "validas": validas.count(),
        "cuarentena": {r["motivo_rechazo"]: r["n"] for r in
                       rechazadas.groupBy("motivo_rechazo").agg(F.count("*").alias("n")).collect()},
        "archivos_corruptos": corruptos,
    }
    est.unpersist()
    escribir_json(rutas.reportes / "estaciones.json", resumen)
    log.info("Estaciones: %s", resumen)
    return resumen
