"""Ejecuta el pipeline completo en orden: 01 descarga … 08 visualización.

    python run_pipeline.py                 # con los datos de data/raw
    python run_pipeline.py --sinteticos    # genera antes datos sintéticos
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from ecobici.comun import (Rutas, cargar_config, detener_spark, registro,  # noqa: E402
                           salir_si_entorno_incompatible, version_java)

if __name__ == "__main__":
    salir_si_entorno_incompatible()  # antes de importar PySpark
from ecobici import (analitica, calidad, descarga, estaciones, integracion,  # noqa: E402
                     limpieza, nosql, sinteticos, visualizacion)

PASOS = [
    ("01_descarga", descarga), ("02_calidad", calidad), ("03_limpieza", limpieza),
    ("04_estaciones", estaciones), ("05_integracion", integracion),
    ("06_analitica", analitica), ("07_nosql", nosql), ("08_visualizacion", visualizacion),
]


def correr(cfg: dict, desde: int = 1, detener: bool = True) -> dict:
    log = registro("pipeline")
    resultados = {}
    try:
        for i, (nombre, modulo) in enumerate(PASOS, start=1):
            if i < desde:
                continue
            t = time.time()
            log.info("== %s ==", nombre)
            resultados[nombre] = modulo.ejecutar(cfg)
            log.info("%s terminado en %.1f s", nombre, time.time() - t)
    finally:
        if detener:
            detener_spark()
    return resultados


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--sinteticos", action="store_true", help="Generar datos sintéticos primero")
    ap.add_argument("--meses", type=int, nargs="*", default=None)
    ap.add_argument("--viajes-por-dia", type=int, default=300)
    ap.add_argument("--desde", type=int, default=1, help="Paso inicial (1-8)")
    ap.add_argument("--verificar", action="store_true",
                    help="Sólo comprobar las versiones de Python y Java")
    a = ap.parse_args()
    if a.verificar:
        print(f"Entorno compatible: Python {sys.version.split()[0]}, Java {version_java()[0]}")
        sys.exit(0)
    cfg = cargar_config(a.config)
    if a.sinteticos:
        print(sinteticos.generar(Rutas.desde(cfg), cfg["periodo"]["anio"], a.meses, a.viajes_por_dia))
    res = correr(cfg, a.desde)
    if "06_analitica" in res:
        print(json.dumps({k: v for k, v in res["06_analitica"].items() if k != "detalle"},
                         ensure_ascii=False, indent=2))
