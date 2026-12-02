"""Utilidades compartidas: configuración, rutas, sesión de Spark y registro."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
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


# Versiones con las que funciona PySpark 3.5 (y las dependencias fijadas).
PYTHON_COMPATIBLE = ((3, 11), (3, 12))
JAVA_COMPATIBLE = (17, 21)  # 17 es la recomendada; 21 también funciona con Spark 3.5


class EntornoIncompatible(RuntimeError):
    """Python o Java no tienen una versión compatible con PySpark 3.5."""


def version_java() -> tuple[int | None, str]:
    """(versión mayor, ejecutable) del Java que usará Spark: JAVA_HOME o el del PATH."""
    java_home = os.environ.get("JAVA_HOME")
    ejecutable = str(Path(java_home) / "bin" / "java") if java_home else shutil.which("java")
    if not ejecutable or not Path(ejecutable).exists():
        return None, ejecutable or "java"
    try:
        salida = subprocess.run([ejecutable, "-version"], capture_output=True, text=True,
                                timeout=30).stderr
    except (OSError, subprocess.SubprocessError):
        return None, ejecutable
    m = re.search(r'version "(\d+)(?:\.(\d+))?', salida)
    if not m:
        return None, ejecutable
    mayor = int(m.group(1))
    if mayor == 1 and m.group(2):  # formato antiguo: 1.8 -> 8
        mayor = int(m.group(2))
    return mayor, ejecutable


def verificar_entorno() -> None:
    """Falla con un mensaje claro si Python o Java no son compatibles con PySpark 3.5.

    Se puede omitir con la variable de entorno ECOBICI_OMITIR_VERIFICACION=1.
    """
    if os.environ.get("ECOBICI_OMITIR_VERIFICACION") == "1":
        return
    problemas = []
    py = sys.version_info[:2]
    if py not in PYTHON_COMPATIBLE:
        problemas.append(
            f"Python {py[0]}.{py[1]} no es compatible: PySpark 3.5 requiere Python 3.11 o 3.12 "
            f"(ejecutable: {sys.executable}).")
    java, ejecutable = version_java()
    if java is None:
        problemas.append(
            "No se encontró Java. Spark necesita Java 17: instálalo y define JAVA_HOME.")
    elif java not in JAVA_COMPATIBLE:
        detalle = (" Desde Java 23 Spark falla con 'getSubject is not supported'."
                   if java >= 23 else "")
        problemas.append(
            f"Java {java} no es compatible ({ejecutable}): Spark 3.5 requiere Java 17 "
            f"(también funciona con 21).{detalle}")
    if problemas:
        raise EntornoIncompatible(
            "Entorno incompatible con el pipeline:\n  - " + "\n  - ".join(problemas)
            + "\nEn Codespaces, reconstruye el contenedor (Rebuild Container) para usar "
              ".devcontainer/devcontainer.json; en otro equipo, consulta la sección "
              "'Instalación' del README.")


def salir_si_entorno_incompatible() -> None:
    """Para los puntos de entrada: termina con el mensaje, sin traza de error."""
    try:
        verificar_entorno()
    except EntornoIncompatible as e:
        sys.exit(str(e))


_SPARK = None


def sesion_spark(cfg: dict):
    """Crea (o reutiliza) una sesión de Spark en modo local."""
    global _SPARK
    if _SPARK is not None:
        return _SPARK
    verificar_entorno()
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
        # Versiones con las que funciona PySpark 3.5 (y las dependencias fijadas).
PYTHON_COMPATIBLE = ((3, 11), (3, 12))
JAVA_COMPATIBLE = (17, 21)  # 17 es la recomendada; 21 también funciona con Spark 3.5


class EntornoIncompatible(RuntimeError):
    """Python o Java no tienen una versión compatible con PySpark 3.5."""


def version_java() -> tuple[int | None, str]:
    """(versión mayor, ejecutable) del Java que usará Spark: JAVA_HOME o el del PATH."""
    java_home = os.environ.get("JAVA_HOME")
    ejecutable = str(Path(java_home) / "bin" / "java") if java_home else shutil.which("java")
    if not ejecutable or not Path(ejecutable).exists():
        return None, ejecutable or "java"
    try:
        salida = subprocess.run([ejecutable, "-version"], capture_output=True, text=True,
                                timeout=30).stderr
    except (OSError, subprocess.SubprocessError):
        return None, ejecutable
    m = re.search(r'version "(\d+)(?:\.(\d+))?', salida)
    if not m:
        return None, ejecutable
    mayor = int(m.group(1))
    if mayor == 1 and m.group(2):  # formato antiguo: 1.8 -> 8
        mayor = int(m.group(2))
    return mayor, ejecutable


def verificar_entorno() -> None:
    """Falla con un mensaje claro si Python o Java no son compatibles con PySpark 3.5.

    Se puede omitir con la variable de entorno ECOBICI_OMITIR_VERIFICACION=1.
    """
    if os.environ.get("ECOBICI_OMITIR_VERIFICACION") == "1":
        return
    problemas = []
    py = sys.version_info[:2]
    if py not in PYTHON_COMPATIBLE:
        problemas.append(
            f"Python {py[0]}.{py[1]} no es compatible: PySpark 3.5 requiere Python 3.11 o 3.12 "
            f"(ejecutable: {sys.executable}).")
    java, ejecutable = version_java()
    if java is None:
        problemas.append(
            "No se encontró Java. Spark necesita Java 17: instálalo y define JAVA_HOME.")
    elif java not in JAVA_COMPATIBLE:
        detalle = (" Desde Java 23 Spark falla con 'getSubject is not supported'."
                   if java >= 23 else "")
        problemas.append(
            f"Java {java} no es compatible ({ejecutable}): Spark 3.5 requiere Java 17 "
            f"(también funciona con 21).{detalle}")
    if problemas:
        raise EntornoIncompatible(
            "Entorno incompatible con el pipeline:\n  - " + "\n  - ".join(problemas)
            + "\nEn Codespaces, reconstruye el contenedor (Rebuild Container) para usar "
              ".devcontainer/devcontainer.json; en otro equipo, consulta la sección "
              "'Instalación' del README.")


_SPARK = None


def escribir_json(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2, default=str)


def leer_json(ruta: Path) -> Any:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)
