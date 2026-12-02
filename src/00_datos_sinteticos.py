"""Paso 0 (opcional): genera datos sintéticos en la capa raw para probar el pipeline."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ecobici import sinteticos  # noqa: E402
from ecobici.comun import Rutas, cargar_config  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="Ruta a params.yaml")
    ap.add_argument("--meses", type=int, nargs="*", default=None, help="Meses a generar (1-12)")
    ap.add_argument("--viajes-por-dia", type=int, default=300)
    ap.add_argument("--estaciones", type=int, default=60)
    ap.add_argument("--semilla", type=int, default=7)
    a = ap.parse_args()
    cfg = cargar_config(a.config)
    print(sinteticos.generar(Rutas.desde(cfg), cfg["periodo"]["anio"], a.meses,
                             a.viajes_por_dia, a.estaciones, a.semilla))
