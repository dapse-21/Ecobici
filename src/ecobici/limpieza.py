"""Paso 3. Limpieza de los viajes (Tabla 5 del diseño).

1. Lectura con esquema declarado      5. Validación (motivo_rechazo)
2. Unificación a esquema canónico     6. Deduplicación
3. Tipado de marcas de tiempo         7. Separación válidos / cuarentena
4. Derivación de columnas             8. Escritura particionada por año y mes

Ningún registro se elimina: los rechazados van a la cuarentena con su motivo.
"""
from __future__ import annotations

import re
import unicodedata
from functools import reduce
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import IntegerType, StringType, StructField, StructType

from .comun import Rutas, registro, sesion_spark

log = registro("limpieza")

# Esquema canónico y sinónimos observados en los encabezados mensuales.
CANONICAS = [
    "genero", "edad", "bici", "estacion_retiro", "fecha_retiro", "hora_retiro",
    "estacion_arribo", "fecha_arribo", "hora_arribo",
]
TIPOS = {"edad": IntegerType()}
SINONIMOS = {
    "genero_usuario": "genero", "genero": "genero",
    "edad_usuario": "edad", "edad": "edad",
    "bici": "bici",
    "ciclo_estacion_retiro": "estacion_retiro", "ciclo_estacionretiro": "estacion_retiro",
    "fecha_retiro": "fecha_retiro", "hora_retiro": "hora_retiro",
    "ciclo_estacion_arribo": "estacion_arribo", "ciclo_estacionarribo": "estacion_arribo",
    "fecha_arribo": "fecha_arribo", "hora_arribo": "hora_arribo",
}
# Formatos de fecha y hora aceptados; el primero que interpreta el texto gana.
FORMATOS = ["d/M/yyyy H:m:s", "yyyy-M-d H:m:s", "d/M/yyyy H:m", "yyyy-M-d H:m"]

SIN_DATO = "sin dato"


def normalizar_encabezado(nombre: str) -> str:
    s = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.strip().lower()).strip("_")


def leer_encabezado(ruta: Path) -> list[str]:
    with open(ruta, encoding="utf-8-sig") as f:
        return [c.strip().strip('"') for c in f.readline().rstrip("\r\n").split(",")]


def mapa_columnas(encabezado: list[str]) -> dict[str, str]:
    """Original -> canónica. Lanza error si falta una columna canónica."""
    mapa = {}
    for col in encabezado:
        canon = SINONIMOS.get(normalizar_encabezado(col))
        if canon:
            mapa[col] = canon
    faltan = set(CANONICAS) - set(mapa.values())
    if faltan:
        raise ValueError(f"Columnas sin equivalente canónico: {sorted(faltan)} en {encabezado}")
    return mapa


def _periodo_de_archivo(nombre: str) -> tuple[int | None, int | None]:
    m = re.search(r"(20\d{2})[-_]?(\d{2})", nombre)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def leer_viajes(spark: SparkSession, rutas: Rutas) -> DataFrame:
    """Etapas 1 y 2: lectura con esquema declarado y unificación por nombre."""
    archivos = sorted(rutas.raw_viajes.glob("*.csv"))
    if not archivos:
        raise FileNotFoundError(f"No hay CSV de viajes en {rutas.raw_viajes}")
    partes = []
    for ruta in archivos:
        encabezado = leer_encabezado(ruta)
        mapa = mapa_columnas(encabezado)
        esquema = StructType([
            StructField(c, TIPOS.get(mapa.get(c), StringType()), True) for c in encabezado
        ])
        df = spark.read.csv(str(ruta), header=True, schema=esquema, mode="PERMISSIVE",
                            enforceSchema=True)
        for original, canon in mapa.items():
            df = df.withColumnRenamed(original, canon)
        anio, mes = _periodo_de_archivo(ruta.name)
        df = (df.select(*CANONICAS)
              .withColumn("huella", huella())
              .withColumn("archivo_origen", F.lit(ruta.name))
              .withColumn("anio", F.lit(anio).cast("int"))
              .withColumn("mes", F.lit(mes).cast("int")))
        partes.append(df)
    return reduce(lambda a, b: a.unionByName(b), partes)


def huella():
    """Hash de los campos originales: identifica registros idénticos."""
    return F.sha2(F.concat_ws("\x1f", *[F.coalesce(F.col(c).cast("string"), F.lit("\x00"))
                                         for c in CANONICAS]), 256)


def _marca_tiempo(fecha: str, hora: str):
    texto = F.concat_ws(" ", F.trim(F.col(fecha)), F.trim(F.col(hora)))
    return F.coalesce(*[F.to_timestamp(texto, f) for f in FORMATOS])


def normalizar_id(col):
    """Texto sin espacios ni ceros a la izquierda; vacío -> nulo."""
    s = F.regexp_replace(F.regexp_replace(col.cast("string"), r"\s+", ""), r"^0+(?=.)", "")
    return F.when(s == "", None).otherwise(s)


def tipar_y_derivar(df: DataFrame, cfg: dict) -> DataFrame:
    """Etapas 3 y 4: marcas de tiempo y columnas derivadas."""
    c = cfg["calidad"]
    festivos = [str(d) for d in cfg.get("dias_festivos", [])]
    df = (df
          .withColumn("estacion_retiro", normalizar_id(F.col("estacion_retiro")))
          .withColumn("estacion_arribo", normalizar_id(F.col("estacion_arribo")))
          .withColumn("ts_retiro", _marca_tiempo("fecha_retiro", "hora_retiro"))
          .withColumn("ts_arribo", _marca_tiempo("fecha_arribo", "hora_arribo")))
    dia_iso = ((F.dayofweek("ts_retiro") + 5) % 7) + 1  # 1 = lunes … 7 = domingo
    fecha = F.to_date("ts_retiro")
    return (df
            .withColumn("duracion_min",
                        (F.unix_timestamp("ts_arribo") - F.unix_timestamp("ts_retiro")) / 60.0)
            .withColumn("fecha", fecha)
            .withColumn("hora", F.hour("ts_retiro"))
            .withColumn("dia_semana", dia_iso)
            .withColumn("tipo_dia",
                        F.when(F.col("ts_retiro").isNull(), None)
                        .when(dia_iso >= 6, "fin_de_semana")
                        .when(F.date_format(fecha, "yyyy-MM-dd").isin(festivos), "festivo")
                        .otherwise("laborable"))
            .withColumn("genero",
                        F.when(F.col("genero").isNull() | (F.trim(F.col("genero")) == ""),
                               SIN_DATO).otherwise(F.upper(F.trim(F.col("genero")))))
            # Edad fuera de rango no invalida el viaje: se registra como sin dato.
            .withColumn("edad_valida", F.col("edad").between(c["edad_min"], c["edad_max"]))
            .withColumn("edad", F.when(F.col("edad_valida"), F.col("edad")))
            .drop("edad_valida"))


def validar(df: DataFrame, cfg: dict) -> DataFrame:
    """Etapa 5: motivo_rechazo con el primer criterio incumplido (Tabla 3)."""
    c, p = cfg["calidad"], cfg["periodo"]
    dentro = F.to_date("ts_retiro").between(F.lit(p["inicio"]).cast("date"),
                                            F.lit(p["fin"]).cast("date"))
    motivo = (F.when(F.col("estacion_retiro").isNull(), "sin_estacion_retiro")
              .when(F.col("estacion_arribo").isNull(), "sin_estacion_arribo")
              .when(F.col("ts_retiro").isNull(), "fecha_hora_retiro_invalida")
              .when(F.col("ts_arribo").isNull(), "fecha_hora_arribo_invalida")
              .when(~dentro, "fuera_de_periodo")
              .when(F.col("duracion_min") < c["duracion_min_minutos"], "duracion_menor_al_minimo")
              .when(F.col("duracion_min") > c["duracion_max_minutos"], "duracion_mayor_al_maximo"))
    return df.withColumn("motivo_rechazo", motivo)


def deduplicar(df: DataFrame) -> DataFrame:
    """Etapa 6: equivalente a dropDuplicates() sobre los campos originales, pero
    las copias se marcan como 'duplicado' para conservarlas en la cuarentena."""
    w = Window.partitionBy("huella").orderBy(F.col("archivo_origen"))
    return (df.withColumn("_n", F.row_number().over(w))
            .withColumn("motivo_rechazo",
                        F.when(F.col("motivo_rechazo").isNull() & (F.col("_n") > 1), "duplicado")
                        .otherwise(F.col("motivo_rechazo")))
            .drop("_n"))


COLUMNAS_LIMPIAS = [
    "genero", "edad", "bici", "estacion_retiro", "estacion_arribo", "ts_retiro", "ts_arribo",
    "duracion_min", "fecha", "hora", "dia_semana", "tipo_dia", "archivo_origen", "anio", "mes",
]


def preparar(spark: SparkSession, cfg: dict) -> DataFrame:
    """Etapas 1 a 6 (también las usa el diagnóstico de calidad)."""
    rutas = Rutas.desde(cfg)
    return deduplicar(validar(tipar_y_derivar(leer_viajes(spark, rutas), cfg), cfg))


def ejecutar(cfg: dict) -> dict:
    spark = sesion_spark(cfg)
    rutas = Rutas.desde(cfg)
    df = preparar(spark, cfg).cache()

    # Etapa 7: separación.
    validos = df.filter(F.col("motivo_rechazo").isNull()).select(*COLUMNAS_LIMPIAS)
    cuarentena = df.filter(F.col("motivo_rechazo").isNotNull())

    # Etapa 8: escritura particionada.
    validos.write.mode("overwrite").partitionBy("anio", "mes").parquet(str(rutas.clean_viajes))
    cuarentena.write.mode("overwrite").partitionBy("anio", "mes").parquet(str(rutas.cuarentena_viajes))

    total = df.count()
    motivos = {r["motivo_rechazo"]: r["n"] for r in
               cuarentena.groupBy("motivo_rechazo").agg(F.count("*").alias("n")).collect()}
    n_cuar = sum(motivos.values())
    resumen = {"leidos": total, "validos": total - n_cuar, "cuarentena": n_cuar,
               "por_motivo": dict(sorted(motivos.items(), key=lambda kv: -kv[1]))}
    df.unpersist()
    log.info("Limpieza: %s", resumen)
    return resumen
