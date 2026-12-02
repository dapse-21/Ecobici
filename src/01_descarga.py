"""Paso 1: descarga y registro de origen (manifiesto con hash SHA-256)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ecobici import descarga  # noqa: E402
from ecobici.comun import cargar_config  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="Ruta a params.yaml")
    args = ap.parse_args()
    descarga.ejecutar(cargar_config(args.config))
