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


@pytest.fixture
def java_del_sistema(monkeypatch):
    monkeypatch.setenv("ECOBICI_USAR_JAVA_DEL_SISTEMA", "1")
    monkeypatch.delenv("ECOBICI_OMITIR_VERIFICACION", raising=False)


def test_java_23_en_el_path_da_mensaje_claro(tmp_path, monkeypatch, java_del_sistema):
    home = _java_falso(tmp_path, 'openjdk version "23.0.1"')
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setenv("PATH", f"{home / 'bin'}:/usr/bin:/bin")
    with pytest.raises(comun.EntornoIncompatible, match="Java 23 no es compatible"):
        comun.verificar_entorno()


def test_java_home_invalido_se_ignora(monkeypatch, java_del_sistema):
    monkeypatch.setenv("JAVA_HOME", "/ruta/a/jdk-17")
    notas = comun.configurar_java()
    assert "JAVA_HOME" not in comun.os.environ
    assert notas and "/ruta/a/jdk-17" in notas[0]


def test_java_del_proyecto_tiene_prioridad(tmp_path, monkeypatch):
    monkeypatch.delenv("ECOBICI_USAR_JAVA_DEL_SISTEMA", raising=False)
    propio = _java_falso(tmp_path, 'openjdk version "17.0.9"')
    monkeypatch.setattr(comun, "_java_del_proyecto", lambda: propio)
    monkeypatch.setenv("JAVA_HOME", "/ruta/a/jdk-23")
    comun.configurar_java()
    assert comun.os.environ["JAVA_HOME"] == str(propio)
    assert comun.version_java()[0] == 17


def test_python_incompatible(monkeypatch, java_del_sistema):
    monkeypatch.setattr(comun, "PYTHON_COMPATIBLE", ((3, 99),))
    with pytest.raises(comun.EntornoIncompatible, match="requiere Python 3.11 o 3.12"):
        comun.verificar_entorno()


def test_se_puede_omitir(monkeypatch):
    monkeypatch.setenv("ECOBICI_OMITIR_VERIFICACION", "1")
    monkeypatch.setattr(comun, "PYTHON_COMPATIBLE", ((3, 99),))
    comun.verificar_entorno()
