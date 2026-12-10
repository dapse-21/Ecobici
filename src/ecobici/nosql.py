"""Paso 7. Base de datos documental (MongoDB): carga, recuperación y consultas.

Modelo: una colección ``estaciones`` con un documento por cicloestación. Cada
documento anida lo que se consulta junto: ubicación (GeoJSON Point), actividad,
perfil de retiros y arribos por hora (24 subdocumentos) y resumen de desbalance.
Así, una consulta por estación se resuelve con una sola lectura, sin uniones.
La colección ``indicadores`` guarda K1–K3 de cada ejecución.

Consultas (resultados en reportes/consultas_nosql.json):
  C1. Estaciones con desbalance recurrente que pierden bicicletas, por actividad
      (filtro sobre subdocumentos + orden + límite): prioridad de redistribución.
  C2. Estaciones con más retiros en la hora consultada ($elemMatch sobre el
      arreglo perfil_horario, con proyección del elemento).
  C3. Agregación: clasificación de las estaciones por IDB promedio ($bucket)
      con número de estaciones y actividad total por grupo.
  Verificación: $unwind + $group del perfil horario reproduce el total de
  retiros de la capa curated.

Conexión: ``nosql.uri`` o la variable MONGO_URI; si no hay, se inicia un
``mongod`` local con los datos en data/nosql/mongodb (se descarga una sola vez
en .herramientas/mongodb). Si no es posible iniciar MongoDB, ``nosql.motor:
auto`` continúa con un motor en memoria con la misma API (mongomock).
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

from .comun import RAIZ, Rutas, escribir_json, leer_json, registro

log = registro("nosql")

HERRAMIENTAS = RAIZ / ".herramientas" / "mongodb"


# --- Servidor local -------------------------------------------------------------

def _distribucion_linux() -> str:
    datos = {}
    try:
        for linea in Path("/etc/os-release").read_text().splitlines():
            if "=" in linea:
                k, v = linea.split("=", 1)
                datos[k] = v.strip('"')
    except OSError:
        pass
    ident, ver = datos.get("ID", ""), datos.get("VERSION_ID", "")
    if ident == "debian" and ver.split(".")[0] in ("11", "12"):
        return f"debian{ver.split('.')[0]}"
    if ident == "ubuntu" and ver in ("20.04", "22.04"):
        return "ubuntu" + ver.replace(".", "")
    return "ubuntu2204"  # binario genérico que funciona en la mayoría de distribuciones recientes


def url_mongodb(version: str) -> str:
    sistema, maquina = platform.system(), platform.machine().lower()
    if sistema == "Darwin":
        arq = "arm64" if maquina in ("arm64", "aarch64") else "x86_64"
        return f"https://fastdl.mongodb.org/osx/mongodb-macos-{arq}-{version}.tgz"
    if sistema == "Linux":
        arq = "aarch64" if maquina in ("arm64", "aarch64") else "x86_64"
        return f"https://fastdl.mongodb.org/linux/mongodb-linux-{arq}-{_distribucion_linux()}-{version}.tgz"
    raise RuntimeError(f"Sistema no soportado para iniciar mongod automáticamente: {sistema}")


def _binario_mongod(version: str) -> Path:
    if shutil.which("mongod"):
        return Path(shutil.which("mongod"))
    destino = HERRAMIENTAS / version / "bin" / "mongod"
    if destino.exists():
        return destino
    url = url_mongodb(version)
    log.info("Descargando MongoDB %s (sólo la primera vez): %s", version, url)
    HERRAMIENTAS.mkdir(parents=True, exist_ok=True)
    archivo = HERRAMIENTAS / Path(url).name
    with urllib.request.urlopen(url, timeout=300) as r, open(archivo, "wb") as f:
        shutil.copyfileobj(r, f)
    with tarfile.open(archivo) as t:
        miembro = next(m for m in t.getmembers() if m.name.endswith("/bin/mongod"))
        miembro.name = "mongod"
        t.extract(miembro, destino.parent)
    archivo.unlink()
    destino.chmod(0o755)
    return destino


def _puerto_libre(puerto: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", puerto)) != 0


class ServidorLocal:
    """Inicia y detiene un mongod con los datos dentro del proyecto."""

    def __init__(self, cfg: dict, rutas: Rutas):
        n = cfg.get("nosql", {})
        self.version = str(n.get("version_mongodb", "7.0.14"))
        self.puerto = int(n.get("puerto", 27018))
        self.datos = rutas.base / "nosql" / "mongodb"
        self.proceso = None

    @property
    def uri(self) -> str:
        return f"mongodb://127.0.0.1:{self.puerto}/"

    def iniciar(self) -> str:
        if not _puerto_libre(self.puerto):
            return self.uri  # ya hay un mongod escuchando (p. ej., de una ejecución previa)
        mongod = _binario_mongod(self.version)
        self.datos.mkdir(parents=True, exist_ok=True)
        self.proceso = subprocess.Popen(
            [str(mongod), "--dbpath", str(self.datos), "--port", str(self.puerto),
             "--bind_ip", "127.0.0.1", "--logpath", str(self.datos / "mongod.log")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if self.proceso.poll() is not None:
                raise RuntimeError(f"mongod terminó al iniciar; revisa {self.datos / 'mongod.log'}")
            if not _puerto_libre(self.puerto):
                return self.uri
            time.sleep(0.5)
        raise RuntimeError("mongod no respondió a tiempo")

    def detener(self) -> None:
        if self.proceso and self.proceso.poll() is None:
            self.proceso.terminate()
            try:
                self.proceso.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proceso.kill()


def conectar(cfg: dict, rutas: Rutas):
    """Devuelve (cliente, motor, servidor_local o None)."""
    n = cfg.get("nosql", {})
    motor = n.get("motor", "auto")
    if motor != "memoria":
        import pymongo

        servidor = None
        try:
            uri = n.get("uri") or os.environ.get("MONGO_URI")
            if not uri:
                servidor = ServidorLocal(cfg, rutas)
                uri = servidor.iniciar()
            cliente = pymongo.MongoClient(uri, serverSelectionTimeoutMS=10000)
            cliente.admin.command("ping")
            return cliente, f"MongoDB {cliente.server_info()['version']}", servidor
        except Exception as e:  # noqa: BLE001
            if servidor:
                servidor.detener()
            if motor == "mongodb":
                raise
            log.warning("No se pudo usar MongoDB (%s); se usa el motor en memoria.", e)
    import mongomock

    return mongomock.MongoClient(), "motor en memoria (API de MongoDB)", None


# --- Carga y consultas ----------------------------------------------------------

def leer_documentos(rutas: Rutas) -> list[dict]:
    with open(rutas.curated / "estaciones.jsonl", encoding="utf-8") as f:
        return [json.loads(linea) for linea in f if linea.strip()]


def cargar(db, documentos: list[dict], kpis: dict) -> dict:
    from pymongo import ASCENDING, DESCENDING

    col = db["estaciones"]
    # Upsert por _id: volver a cargar no duplica documentos (cientos de estaciones).
    insertados = reemplazados = 0
    for d in documentos:
        r = col.replace_one({"_id": d["_id"]}, d, upsert=True)
        insertados += r.upserted_id is not None
        reemplazados += r.matched_count
    ids = [d["_id"] for d in documentos]
    eliminados = col.delete_many({"_id": {"$nin": ids}}).deleted_count
    col.create_index([("desbalance.recurrente", ASCENDING), ("actividad.total", DESCENDING)])
    col.create_index([("perfil_horario.hora", ASCENDING)])
    try:
        col.create_index([("ubicacion", "2dsphere")])
    except Exception:  # noqa: BLE001 - el motor en memoria no tiene índices geoespaciales
        pass
    db["indicadores"].replace_one({"_id": "ultima_ejecucion"},
                                  {"_id": "ultima_ejecucion", **kpis}, upsert=True)
    # Recuperación: el conteo y un documento leído deben coincidir con lo cargado.
    muestra = col.find_one({"_id": documentos[0]["_id"]}) if documentos else None
    return {
        "documentos_cargados": len(documentos),
        "insertados": insertados,
        "reemplazados": reemplazados,
        "eliminados_obsoletos": eliminados,
        "documentos_en_coleccion": col.count_documents({}),
        "recuperacion_ok": col.count_documents({}) == len(documentos)
        and (muestra is None or muestra == documentos[0]),
    }


def c1_redistribucion(col, limite: int = 10) -> list[dict]:
    cursor = (col.find({"desbalance.recurrente": True, "desbalance.idb_promedio": {"$gt": 0}},
                       {"nombre": 1, "actividad.total": 1, "desbalance.idb_promedio": 1,
                        "desbalance.dias_desbalance": 1, "desbalance.dias_evaluados": 1})
              .sort("actividad.total", -1).limit(limite))
    return [{"estacion_id": d["_id"], "nombre": d.get("nombre"),
             "actividad": d["actividad"]["total"], "idb_promedio": d["desbalance"]["idb_promedio"],
             "dias_desbalance": d["desbalance"]["dias_desbalance"],
             "dias_evaluados": d["desbalance"]["dias_evaluados"]} for d in cursor]


def c2_hora(col, hora: int, limite: int = 10) -> list[dict]:
    cursor = col.find({"perfil_horario": {"$elemMatch": {"hora": hora, "retiros": {"$gt": 0}}}},
                      {"nombre": 1, "perfil_horario": {"$elemMatch": {"hora": hora}}})
    filas = [{"estacion_id": d["_id"], "nombre": d.get("nombre"),
              "retiros": d["perfil_horario"][0]["retiros"],
              "arribos": d["perfil_horario"][0]["arribos"]} for d in cursor]
    return sorted(filas, key=lambda f: -f["retiros"])[:limite]


def c3_clasificacion(col, umbral: float) -> list[dict]:
    etiquetas = {-1: "acumula", -umbral: "equilibrio", umbral: "pierde"}
    pipeline = [
        {"$match": {"desbalance.idb_promedio": {"$ne": None}}},
        {"$bucket": {"groupBy": "$desbalance.idb_promedio",
                     "boundaries": [-1, -umbral, umbral, 1.000001], "default": "sin_dato",
                     "output": {"estaciones": {"$sum": 1},
                                "recurrentes": {"$sum": {"$cond": ["$desbalance.recurrente", 1, 0]}},
                                "actividad": {"$sum": "$actividad.total"}}}},
    ]
    return [{"grupo": etiquetas.get(g["_id"], g["_id"]), "estaciones": g["estaciones"],
             "recurrentes": g["recurrentes"], "actividad": g["actividad"]}
            for g in col.aggregate(pipeline)]


def retiros_por_hora(col) -> dict[int, int]:
    pipeline = [{"$unwind": "$perfil_horario"},
                {"$group": {"_id": "$perfil_horario.hora", "retiros": {"$sum": "$perfil_horario.retiros"}}},
                {"$sort": {"_id": 1}}]
    return {int(g["_id"]): int(g["retiros"]) for g in col.aggregate(pipeline)}


def ejecutar(cfg: dict) -> dict:
    rutas = Rutas.desde(cfg)
    n = cfg.get("nosql", {})
    kpis = leer_json(rutas.reportes / "kpis.json")
    documentos = leer_documentos(rutas)
    cliente, motor, servidor = conectar(cfg, rutas)
    try:
        db = cliente[n.get("base", "ecobici")]
        carga = cargar(db, documentos, kpis)
        col = db["estaciones"]
        hora = int(n.get("hora_consulta", 8))
        por_hora = retiros_por_hora(col)
        resultado = {
            "motor": motor,
            "carga": carga,
            "C1_redistribucion": c1_redistribucion(col, int(n.get("limite", 10))),
            "C2_retiros_hora": {"hora": hora, "estaciones": c2_hora(col, hora, int(n.get("limite", 10)))},
            "C3_clasificacion_idb": c3_clasificacion(col, float(cfg["desbalance"]["umbral_idb"])),
            "verificacion": {
                "retiros_por_hora": por_hora,
                "reproduce_total_viajes": sum(por_hora.values()) == kpis["detalle"]["viajes_validos"],
            },
        }
    finally:
        cliente.close()
        if servidor:
            servidor.detener()
    escribir_json(rutas.reportes / "consultas_nosql.json", resultado)
    log.info("%s: %d documentos; C1=%d estaciones; C3=%s", motor, carga["documentos_en_coleccion"],
             len(resultado["C1_redistribucion"]),
             {g["grupo"]: g["estaciones"] for g in resultado["C3_clasificacion_idb"]})
    return resultado
