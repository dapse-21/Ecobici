"""Paso 1. Descarga y registro de origen (linaje) de la capa raw.

Los archivos de la capa raw no se modifican nunca. El manifiesto registra el
origen, la fecha de registro, el tamaño y el hash SHA-256 de cada archivo; en
una segunda ejecución el hash confirma que se trabaja con los mismos datos.
"""
from __future__ import annotations

import hashlib
import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .comun import Rutas, escribir_json, leer_json, registro

log = registro("descarga")


def sha256(ruta: Path, bloque: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while chunk := f.read(bloque):
            h.update(chunk)
    return h.hexdigest()


def _descargar(url: str, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".part")
    log.info("Descargando %s", url)
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.rename(destino)


def ejecutar(cfg: dict) -> dict:
    rutas = Rutas.desde(cfg)
    origenes: dict[str, str] = {}
    for tipo, carpeta in (("viajes", rutas.raw_viajes), ("estaciones", rutas.raw_estaciones)):
        for fuente in cfg.get("fuentes", {}).get(tipo) or []:
            destino = carpeta / fuente["archivo"]
            if not destino.exists():  # la capa raw es inmutable: no se sobrescribe
                _descargar(fuente["url"], destino)
            origenes[str(destino.relative_to(rutas.raw))] = fuente["url"]

    previo = {}
    if rutas.manifiesto.exists():
        previo = {a["archivo"]: a for a in leer_json(rutas.manifiesto)["archivos"]}

    archivos, cambiados = [], []
    for ruta in sorted(p for p in rutas.raw.rglob("*") if p.is_file() and p != rutas.manifiesto):
        rel = str(ruta.relative_to(rutas.raw))
        h = sha256(ruta)
        anterior = previo.get(rel)
        if anterior and anterior["sha256"] != h:
            cambiados.append(rel)
            log.warning("El archivo %s cambió desde el último registro", rel)
        archivos.append({
            "archivo": rel,
            "origen": origenes.get(rel) or (anterior or {}).get("origen") or "local",
            "fecha_registro": (anterior or {}).get("fecha_registro")
            if anterior and anterior["sha256"] == h
            else datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "bytes": ruta.stat().st_size,
            "sha256": h,
        })

    manifiesto = {"archivos": archivos, "archivos_modificados": cambiados}
    escribir_json(rutas.manifiesto, manifiesto)
    log.info("Manifiesto con %d archivos (%d modificados)", len(archivos), len(cambiados))
    return manifiesto
