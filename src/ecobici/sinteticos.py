"""Generador de datos sintéticos con la estructura de las fuentes reales.

Produce CSV mensuales de viajes y un GeoJSON de cicloestaciones en la capa raw,
con problemas de calidad sembrados a propósito para ejercitar cada regla:
nulos, fechas inválidas, duraciones fuera de rango, duplicados, edades fuera
de rango, estaciones inexistentes, ceros a la izquierda y nombres de columna
y formatos de fecha distintos entre meses.
"""
from __future__ import annotations

import calendar
import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from .comun import Rutas

# Encabezados reales de Ecobici varían entre meses; se imitan dos variantes.
ENCABEZADO_A = [
    "Genero_Usuario", "Edad_Usuario", "Bici", "Ciclo_Estacion_Retiro",
    "Fecha_Retiro", "Hora_Retiro", "Ciclo_Estacion_Arribo", "Fecha_Arribo", "Hora_Arribo",
]
ENCABEZADO_B = [
    "Genero_usuario", "Edad_usuario", "Bici", "Ciclo_Estacion_Retiro",
    "Fecha_Retiro", "Hora_Retiro", "Ciclo_EstacionArribo", "Fecha Arribo", "Hora_Arribo",
]

# Perfiles horarios: picos de traslado entre semana, mediodía en fin de semana.
_HORAS = np.arange(24)
PERFIL_LABORABLE = (
    0.2 + 3.0 * np.exp(-((_HORAS - 8) ** 2) / 2) + 2.5 * np.exp(-((_HORAS - 18) ** 2) / 3)
    + 1.0 * np.exp(-((_HORAS - 14) ** 2) / 4)
) * (_HORAS >= 5)
PERFIL_FIN_SEMANA = (0.2 + 2.0 * np.exp(-((_HORAS - 13) ** 2) / 10)) * (_HORAS >= 6)

ESTACION_INEXISTENTE = "9999"


def _estaciones(rng: np.random.Generator, n: int) -> list[dict]:
    est = []
    for i in range(1, n + 1):
        tipo = rng.choice(["origen", "destino", "balanceada"], p=[0.25, 0.25, 0.5])
        est.append({
            "id": str(i),
            "lat": float(rng.uniform(19.36, 19.44)),
            "lon": float(rng.uniform(-99.21, -99.13)),
            "tipo": str(tipo),
        })
    return est


def _geojson(est: list[dict], rng: np.random.Generator) -> dict:
    feats = []
    for e in est:
        props = {
            "num_cicloe": e["id"].zfill(3),  # ceros a la izquierda, como en el SIEG
            "nombre": f"Cicloestación {e['id']}",
            "colonia": rng.choice(["Juárez", "Roma Norte", "Condesa", "Polanco", "Del Valle"]),
            "alcaldia": rng.choice(["Cuauhtémoc", "Miguel Hidalgo", "Benito Juárez"]),
        }
        if int(e["id"]) % 7 == 0:  # atributo presente sólo en algunos documentos
            props["capacidad"] = int(rng.integers(15, 40))
        feats.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "Point", "coordinates": [round(e["lon"], 6), round(e["lat"], 6)]},
        })
    n = len(est)
    # Documentos defectuosos para las reglas del catálogo.
    feats.append({"type": "Feature",
                  "properties": {"num_cicloe": "001", "nombre": "Duplicada"},
                  "geometry": {"type": "Point", "coordinates": [-99.15, 19.40]}})
    feats.append({"type": "Feature",
                  "properties": {"num_cicloe": str(n + 1), "nombre": "Fuera de la ciudad"},
                  "geometry": {"type": "Point", "coordinates": [-100.30, 25.67]}})
    feats.append({"type": "Feature",
                  "properties": {"num_cicloe": str(n + 2), "nombre": "Sin geometría"},
                  "geometry": None})
    return {"type": "FeatureCollection", "name": "cicloestaciones_ecobici", "features": feats}


def generar(rutas: Rutas, anio: int = 2024, meses: list[int] | None = None,
            viajes_por_dia: int = 300, n_estaciones: int = 60, semilla: int = 7) -> dict:
    """Escribe los archivos sintéticos en la capa raw y devuelve un resumen."""
    rng = np.random.default_rng(semilla)
    meses = meses or list(range(1, 13))
    est = _estaciones(rng, n_estaciones)
    ids = np.array([e["id"] for e in est])
    peso_ret_am = np.array([{"origen": 3, "destino": 0.4, "balanceada": 1}[e["tipo"]] for e in est], float)
    peso_arr_am = np.array([{"origen": 0.4, "destino": 3, "balanceada": 1}[e["tipo"]] for e in est], float)

    rutas.raw_estaciones.mkdir(parents=True, exist_ok=True)
    rutas.raw_viajes.mkdir(parents=True, exist_ok=True)
    with open(rutas.raw_estaciones / "cicloestaciones_ecobici.geojson", "w", encoding="utf-8") as f:
        json.dump(_geojson(est, rng), f, ensure_ascii=False)

    total = 0
    for mes in meses:
        encabezado = ENCABEZADO_A if mes <= 6 else ENCABEZADO_B
        fmt_fecha = "%d/%m/%Y" if mes <= 6 else "%Y-%m-%d"
        filas: list[list[str]] = []
        for dia in range(1, calendar.monthrange(anio, mes)[1] + 1):
            d = date(anio, mes, dia)
            finde = d.weekday() >= 5
            perfil = PERFIL_FIN_SEMANA if finde else PERFIL_LABORABLE
            n = int(rng.poisson(viajes_por_dia * (0.6 if finde else 1.0)))
            horas = rng.choice(24, size=n, p=perfil / perfil.sum())
            for h in horas:
                manana = 5 <= h < 12 and not finde
                tarde = 16 <= h < 22 and not finde
                if manana:
                    pr, pa = peso_ret_am, peso_arr_am
                elif tarde:
                    pr, pa = peso_arr_am, peso_ret_am
                else:
                    pr = pa = np.ones(len(est))
                r = rng.choice(ids, p=pr / pr.sum())
                a = rng.choice(ids, p=pa / pa.sum())
                ini = datetime(anio, mes, dia, int(h), int(rng.integers(60)), int(rng.integers(60)))
                dur = float(np.clip(rng.lognormal(np.log(14), 0.5), 2, 120))
                fin = ini + timedelta(minutes=dur)
                genero = rng.choice(["M", "F", "O"], p=[0.6, 0.38, 0.02])
                edad = int(rng.integers(18, 70))
                fila = [genero, str(edad), str(int(rng.integers(1000, 9999))), r,
                        ini.strftime(fmt_fecha), ini.strftime("%H:%M:%S"), a,
                        fin.strftime(fmt_fecha), fin.strftime("%H:%M:%S")]
                filas.append(_sembrar_error(fila, rng))
        # Duplicados exactos (≈0.5 %).
        dup_idx = rng.choice(len(filas), size=max(1, len(filas) // 200), replace=False)
        filas.extend([list(filas[i]) for i in dup_idx])
        rng.shuffle(filas)
        with open(rutas.raw_viajes / f"ecobici_{anio}-{mes:02d}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(encabezado)
            w.writerows(filas)
        total += len(filas)
    return {"viajes": total, "meses": meses, "estaciones": n_estaciones}


def _sembrar_error(fila: list[str], rng: np.random.Generator) -> list[str]:
    u = rng.random()
    if u < 0.01:
        fila[3] = ""                       # sin estación de retiro
    elif u < 0.015:
        fila[4] = "31/02/2024"             # fecha inválida
    elif u < 0.025:                        # duración < 1 minuto
        fila[7], fila[8] = fila[4], fila[5]
    elif u < 0.03:                         # duración > 180 minutos (5 h)
        fila[7] = fila[4]
        fila[5], fila[8] = "06" + fila[5][2:], "11" + fila[5][2:]
    elif u < 0.04:
        fila[6] = ESTACION_INEXISTENTE     # estación fuera del catálogo
    elif u < 0.06:
        fila[1] = str(rng.choice([5, 120, 0]))  # edad fuera de rango
    elif u < 0.09:
        fila[0] = ""                       # género sin dato
    elif u < 0.12:
        fila[3] = " " + fila[3].zfill(3)   # espacios y ceros a la izquierda
    return fila
