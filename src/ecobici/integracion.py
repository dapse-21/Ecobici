"""Paso 5. Integración de viajes y cicloestaciones.

Un left anti join mide qué estaciones de los viajes no existen en el catálogo
(integridad referencial). Después, un broadcast join enlaza cada viaje con su
estación de retiro y de arribo: el catálogo (cientos de filas) se copia a cada
ejecutor y los viajes (millones) no se redistribuyen. Los viajes sin enlace se
conservan para el análisis temporal y sólo se excluyen del espacial.
"""
from __future__ import annotations

from pyspark.sql import functions as F

from .comun import Rutas, escribir_json, registro, sesion_spark

log = registro("integracion")


def ejecutar(cfg: dict) -> dict:
    spark = sesion_spark(cfg)
    rutas = Rutas.desde(cfg)
    viajes = spark.read.parquet(str(rutas.clean_viajes))
    est = spark.read.parquet(str(rutas.clean_estaciones)).select("estacion_id", "nombre", "lon", "lat")
    total = viajes.count()

    # Integridad referencial: left anti join por cada extremo del viaje.
    faltan_ret = viajes.join(est, viajes.estacion_retiro == est.estacion_id, "left_anti")
    faltan_arr = viajes.join(est, viajes.estacion_arribo == est.estacion_id, "left_anti")
    ids_faltantes = (faltan_ret.select(F.col("estacion_retiro").alias("id"))
                     .union(faltan_arr.select(F.col("estacion_arribo").alias("id")))
                     .groupBy("id").agg(F.count("*").alias("viajes"))
                     .orderBy(F.desc("viajes")))
    n_ret, n_arr = faltan_ret.count(), faltan_arr.count()

    def lado(prefijo: str):
        return F.broadcast(est.select(
            F.col("estacion_id").alias(f"estacion_{prefijo}"),
            F.col("nombre").alias(f"nombre_{prefijo}"),
            F.col("lon").alias(f"lon_{prefijo}"),
            F.col("lat").alias(f"lat_{prefijo}"),
        ))

    integrados = (viajes
                  .join(lado("retiro"), "estacion_retiro", "left")
                  .join(lado("arribo"), "estacion_arribo", "left")
                  .withColumn("enlazado", F.col("lat_retiro").isNotNull() & F.col("lat_arribo").isNotNull()))
    integrados.write.mode("overwrite").partitionBy("anio", "mes").parquet(str(rutas.clean_integrados))

    n_int = spark.read.parquet(str(rutas.clean_integrados)).count()
    enlazados = spark.read.parquet(str(rutas.clean_integrados)).filter("enlazado").count()
    reporte = {
        "viajes_clean": total,
        "viajes_integrados": n_int,
        "conteo_preservado": n_int == total,  # descarta duplicación en las uniones
        "viajes_con_retiro_fuera_de_catalogo": n_ret,
        "viajes_con_arribo_fuera_de_catalogo": n_arr,
        "pct_viajes_sin_enlace": round(100.0 * (total - enlazados) / total, 4) if total else 0.0,
        "estaciones_fuera_de_catalogo": [r.asDict() for r in ids_faltantes.limit(50).collect()],
    }
    escribir_json(rutas.reportes / "integracion.json", reporte)
    if not reporte["conteo_preservado"]:
        raise RuntimeError(f"La integración cambió el número de viajes: {total} -> {n_int}")
    log.info("Integración: %.2f %% de viajes sin enlace espacial", reporte["pct_viajes_sin_enlace"])
    return reporte
