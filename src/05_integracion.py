"""Paso 5: unión de viajes y cicloestaciones (broadcast join)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ecobici.comun import cargar_config, salir_si_entorno_incompatible  # noqa: E402

salir_si_entorno_incompatible()  # antes de importar PySpark
from ecobici import integracion  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="Ruta a params.yaml")
    args = ap.parse_args()
    integracion.ejecutar(cargar_config(args.config))
