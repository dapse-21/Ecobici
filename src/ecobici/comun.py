"""Utilidades compartidas: configuración, rutas, sesión de Spark y registro."""
from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

RAIZ = Path(__file__).resolve().parents[2]
CONFIG_PREDETERMINADA = RAIZ / "config" / "params.yaml"


def cargar_config(ruta: str | Path | None = None, **cambios: Any) -> dict:
    """Lee params.yaml y aplica cambios de primer nivel (útil en pruebas)."""
    ruta = Path(ruta) if ruta else CONFIG_PREDETERMINADA
    with open(ruta, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for clave, valor in cambios.items():
        if isinstance(valor, dict) and isinstance(cfg.get(clave), dict):
            cfg[clave] = {**cfg[clave], **valor}
        else:
            cfg[clave] = valor
    return cfg


@dataclass(frozen=True)
class Rutas:
    """Capas del pipeline: raw, clean, quarantine y curated."""

    base: Path

    @classmethod
    def desde(cls, cfg: dict) -> "Rutas":
        base = Path(cfg["rutas"]["datos"])
        if not base.is_absolute():
            base = RAIZ / base
        return cls(base)

    raw = property(lambda s: s.base / "raw")
    raw_viajes = property(lambda s: s.base / "raw" / "viajes")
    raw_estaciones = property(lambda s: s.base / "raw" / "estaciones")
    manifiesto = property(lambda s: s.base / "raw" / "manifiesto.json")
    clean_viajes = property(lambda s: s.base / "clean" / "viajes")
    clean_estaciones = property(lambda s: s.base / "clean" / "estaciones")
    clean_integrados = property(lambda s: s.base / "clean" / "viajes_integrados")
    cuarentena_viajes = property(lambda s: s.base / "quarantine" / "viajes")
    cuarentena_estaciones = property(lambda s: s.base / "quarantine" / "estaciones")
    curated = property(lambda s: s.base / "curated")
    reportes = property(lambda s: s.base / "curated" / "reportes")
    figuras = property(lambda s: s.base / "curated" / "figuras")


def registro(nombre: str) -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    return logging.getLogger(nombre)


_SPARK = None


def sesion_spark(cfg: dict):
    """Crea (o reutiliza) una sesión de Spark en modo local."""
    global _SPARK
    if _SPARK is not None:
        return _SPARK
    from pyspark.sql import SparkSession

    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
    sc = cfg.get("spark", {})
    _SPARK = (
        SparkSession.builder.appName("ecobici")
        .master(sc.get("master", "local[*]"))
        .config("spark.driver.memory", sc.get("memoria_driver", "4g"))
        .config("spark.sql.shuffle.partitions", str(sc.get("particiones_shuffle", 8)))
        .config("spark.sql.session.timeZone", "America/Mexico_City")
        # Un formato de fecha inválido debe producir un nulo, no una excepción.
        .config("spark.sql.legacy.timeParserPolicy", "CORRECTED")
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.ui.enabled", "false")
        .config("spark.ui.showConsoleProgress", "false")
        .getOrCreate()
    )
    _SPARK.sparkContext.setLogLevel("ERROR")
    return _SPARK


def detener_spark() -> None:
    global _SPARK
    if _SPARK is not None:
        _SPARK.stop()
        _SPARK = None


def escribir_json(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2, default=str)


def leer_json(ruta: Path) -> Any:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)
