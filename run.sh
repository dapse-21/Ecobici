#!/usr/bin/env bash
# Ejecuta el pipeline sin depender de la configuración del equipo.
#
#   ./run.sh                 Corre todo el pipeline (con datos sintéticos si data/raw está vacío)
#   ./run.sh --sinteticos    Regenera los datos sintéticos y corre todo
#   ./run.sh --desde 3       Corre a partir del paso 3
#   ./run.sh --verificar     Sólo prepara el entorno y comprueba las versiones
#   ./run.sh pruebas         Corre las pruebas con pytest
#
# La primera vez prepara, dentro del proyecto, un Python 3.11 propio (.venv, creado con uv)
# con todas las dependencias, incluido Java 17 (paquete jdk4py). No usa el Python ni el
# Java del sistema, así que JAVA_HOME y la versión de Python instalada no importan.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$RAIZ"
HERRAMIENTAS="$RAIZ/.herramientas"
VENV="$RAIZ/.venv"
PY_VERSION="3.11"

info() { printf '\033[1;34m[ecobici]\033[0m %s\n' "$*"; }
falla() { printf '\033[1;31m[ecobici]\033[0m %s\n' "$*" >&2; exit 1; }

# 1. uv: gestor que descarga Python 3.11 si el sistema no lo tiene.
buscar_uv() {
  if command -v uv >/dev/null 2>&1; then command -v uv; return; fi
  for c in "$HERRAMIENTAS/bin/uv" "$HERRAMIENTAS/bootstrap/bin/uv"; do
    [ -x "$c" ] && { echo "$c"; return; }
  done
  return 1
}

UV="$(buscar_uv || true)"
if [ -z "$UV" ]; then
  info "Instalando uv en .herramientas/ (sólo la primera vez)…"
  mkdir -p "$HERRAMIENTAS"
  if command -v python3 >/dev/null 2>&1 && python3 -m venv "$HERRAMIENTAS/bootstrap" >/dev/null 2>&1 \
     && "$HERRAMIENTAS/bootstrap/bin/python" -m pip install -q --disable-pip-version-check uv; then
    UV="$HERRAMIENTAS/bootstrap/bin/uv"
  elif command -v curl >/dev/null 2>&1; then
    rm -rf "$HERRAMIENTAS/bootstrap"
    curl -LsSf https://astral.sh/uv/install.sh \
      | env UV_INSTALL_DIR="$HERRAMIENTAS/bin" UV_NO_MODIFY_PATH=1 sh >/dev/null
    UV="$HERRAMIENTAS/bin/uv"
  else
    falla "No se pudo instalar uv: se necesita python3 o curl."
  fi
fi

# 2. Entorno virtual con Python 3.11 (se recrea si existe con otra versión).
if [ -x "$VENV/bin/python" ] && ! "$VENV/bin/python" -c \
     "import sys; sys.exit(0 if sys.version_info[:2] == (3, 11) else 1)" 2>/dev/null; then
  info "El entorno .venv no usa Python $PY_VERSION; se vuelve a crear."
  rm -rf "$VENV"
fi
if [ ! -x "$VENV/bin/python" ]; then
  info "Creando .venv con Python $PY_VERSION (si no está instalado, uv lo descarga)…"
  UV_PYTHON_INSTALL_DIR="$HERRAMIENTAS/python" "$UV" venv -q --python "$PY_VERSION" "$VENV"
fi

# 3. Dependencias (sólo si requirements.txt cambió).
HUELLA="$(sha256sum requirements.txt 2>/dev/null || shasum -a 256 requirements.txt)"
HUELLA="${HUELLA%% *}"
if [ "$(cat "$VENV/.requisitos" 2>/dev/null || true)" != "$HUELLA" ]; then
  info "Instalando dependencias (PySpark, Java 17, …)…"
  VIRTUAL_ENV="$VENV" "$UV" pip install -q -r requirements.txt
  echo "$HUELLA" > "$VENV/.requisitos"
fi

# 4. Ejecutar. El código usa el Java 17 del entorno aunque JAVA_HOME apunte a otro lado.
unset PYSPARK_PYTHON PYSPARK_DRIVER_PYTHON
if [ "${1:-}" = "pruebas" ]; then
  shift
  exec "$VENV/bin/python" -m pytest -q tests "$@"
fi
if [ $# -eq 0 ] && ! ls data/raw/viajes/*.csv >/dev/null 2>&1; then
  info "No hay CSV en data/raw/viajes/: se usarán datos sintéticos."
  set -- --sinteticos
fi
exec "$VENV/bin/python" run_pipeline.py "$@"
