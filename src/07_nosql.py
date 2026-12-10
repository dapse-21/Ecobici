"""Paso 7: carga en MongoDB y consultas C1 a C3 sobre la colección de estaciones."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ecobici import nosql  # noqa: E402
from ecobici.comun import cargar_config  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="Ruta a params.yaml")
    args = ap.parse_args()
    nosql.ejecutar(cargar_config(args.config))
