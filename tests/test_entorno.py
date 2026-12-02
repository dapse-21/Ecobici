"""Pruebas de la comprobación de versiones de Python y Java."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ecobici import comun  # noqa: E402


def _java_falso(tmp_path, texto):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    java = bin_ / "java"
    java.write_text(f"#!/bin/sh\necho '{texto}' >&2\n")
    java.chmod(0o755)
    return tmp_path


@pytest.mark.parametrize("texto, mayor", [
    ('openjdk version "17.0.12" 2024-07-16', 17),
    ('openjdk version "23" 2024-09-17', 23),
    ('java version "1.8.0_402"', 8),
])
def test_version_java(tmp_path, monkeypatch, texto, mayor):
    monkeypatch.setenv("JAVA_HOME", str(_java_falso(tmp_path, texto)))
    assert comun.version_java()[0] == mayor


def test_java_23_da_mensaje_claro(tmp_path, monkeypatch):
    monkeypatch.delenv("ECOBICI_OMITIR_VERIFICACION", raising=False)
    monkeypatch.setenv("JAVA_HOME", str(_java_falso(tmp_path, 'openjdk version "23.0.1"')))
    with pytest.raises(comun.EntornoIncompatible, match="Java 23 no es compatible"):
        comun.verificar_entorno()


def test_python_incompatible(monkeypatch):
    monkeypatch.delenv("ECOBICI_OMITIR_VERIFICACION", raising=False)
    monkeypatch.setattr(comun, "PYTHON_COMPATIBLE", ((3, 99),))
    with pytest.raises(comun.EntornoIncompatible, match="requiere Python 3.11 o 3.12"):
        comun.verificar_entorno()


def test_se_puede_omitir(monkeypatch):
    monkeypatch.setenv("ECOBICI_OMITIR_VERIFICACION", "1")
    monkeypatch.setattr(comun, "PYTHON_COMPATIBLE", ((3, 99),))
    comun.verificar_entorno()
