"""Paso 8. Indicadores K1–K3 y gráficas G1–G3.

Versiones interactivas con Plotly (un tablero HTML) y estáticas con Matplotlib
(PNG para el artículo). Lee los resultados pequeños de curated/ con pandas.
"""
from __future__ import annotations

import html

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import plotly.io as pio  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from .comun import Rutas, leer_json, registro  # noqa: E402

log = registro("visualizacion")

DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
TIPOS = {"laborable": "Días laborables", "fin_de_semana": "Fines de semana"}
# Colores: secuencial de un solo tono (azul) y divergente azul–gris–naranja,
# distinguible con daltonismo. Laborable = azul, fin de semana = naranja.
SECUENCIAL = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
DIVERGENTE = [[0.0, "#1b64be"], [0.5, "#efefef"], [1.0, "#e0601a"]]
SERIE = {"laborable": "#257de0", "fin_de_semana": "#f47230"}
TINTA, TINTA_2, REJILLA = "#1f1f1f", "#5c5c5c", "#e6e6e6"


def _leer(rutas: Rutas, nombre: str) -> pd.DataFrame:
    return pd.read_parquet(rutas.curated / nombre)


def _estilo(fig: go.Figure, titulo: str) -> go.Figure:
    fig.update_layout(
        title=dict(text=titulo, font=dict(size=16, color=TINTA)),
        font=dict(family="Inter, system-ui, sans-serif", color=TINTA_2, size=12),
        paper_bgcolor="white", plot_bgcolor="white", margin=dict(l=60, r=30, t=60, b=50),
        hoverlabel=dict(bgcolor="white", font_color=TINTA),
    )
    fig.update_xaxes(gridcolor=REJILLA, zeroline=False, linecolor=REJILLA)
    fig.update_yaxes(gridcolor=REJILLA, zeroline=False, linecolor=REJILLA)
    return fig


def g1(r1: pd.DataFrame) -> go.Figure:
    m = r1.pivot(index="dia_semana", columns="hora", values="promedio_viajes").sort_index()
    fig = go.Figure(go.Heatmap(
        z=m.values, x=[f"{h:02d}" for h in m.columns], y=[DIAS[d - 1] for d in m.index],
        colorscale=[[i / 4, c] for i, c in enumerate(SECUENCIAL)], xgap=2, ygap=2,
        colorbar=dict(title="Viajes/h", outlinewidth=0),
        hovertemplate="%{y} %{x}:00<br>%{z:.1f} viajes en promedio<extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(title="Hora de retiro", showgrid=False)
    return _estilo(fig, "G1. Demanda promedio por día y hora")


def g2(est: pd.DataFrame) -> go.Figure:
    tam = 6 + 22 * np.sqrt(est["actividad"] / est["actividad"].max())
    fig = go.Figure(go.Scatter(
        x=est["lon"], y=est["lat"], mode="markers",
        marker=dict(size=tam, line=dict(color="white", width=1), color=est["idb_promedio"], colorscale=DIVERGENTE, cmin=-1, cmax=1,
                    cmid=0, colorbar=dict(title="IDB", tickvals=[-1, -0.5, 0, 0.5, 1],
                                          ticktext=["−1 acumula", "−0.5", "0", "0.5", "1 pierde"])),
        customdata=np.stack([est["nombre"], est["actividad"], est["recurrente"].map({True: "sí", False: "no"})], 1),
        hovertemplate="<b>%{customdata[0]}</b><br>IDB promedio %{marker.color:.2f}"
                      "<br>Actividad %{customdata[1]:,}<br>Desbalance recurrente: %{customdata[2]}<extra></extra>",
    ))
    # Coordenadas del SIEG en un plano lon/lat con la misma escala en ambos ejes;
    # funciona sin conexión (no depende de mosaicos de un mapa base).
    fig.update_xaxes(title="Longitud", scaleanchor="y", scaleratio=1)
    fig.update_yaxes(title="Latitud")
    fig.update_layout(height=620)
    return _estilo(fig, "G2. Desbalance por cicloestación (naranja pierde bicicletas, azul acumula)")


def g3(perfil: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    for tipo, nombre in TIPOS.items():
        p = perfil[perfil["tipo_dia"] == tipo].sort_values("hora")
        fig.add_trace(go.Scatter(
            x=p["hora"], y=p["pct_viajes"], name=nombre, mode="lines+markers",
            line=dict(color=SERIE[tipo], width=2), marker=dict(size=8),
            hovertemplate=f"{nombre}<br>%{{x}}:00 · %{{y:.1f}} % de los viajes del día<extra></extra>",
        ))
        pico = p.loc[p["pct_viajes"].idxmax()]
        fig.add_annotation(x=pico["hora"], y=pico["pct_viajes"], text=f"{nombre}: pico {int(pico['hora'])}:00",
                           showarrow=False, yshift=14, font=dict(color=TINTA_2))
    fig.update_xaxes(title="Hora de retiro", dtick=2)
    fig.update_yaxes(title="% de los viajes del día", rangemode="tozero")
    fig.update_layout(hovermode="x unified", legend=dict(orientation="h", y=1.08, x=0))
    return _estilo(fig, "G3. Perfil horario normalizado por tipo de día")


def _png(r1, est, perfil, destino):
    destino.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": REJILLA, "axes.labelcolor": TINTA_2})

    m = r1.pivot(index="dia_semana", columns="hora", values="promedio_viajes").sort_index()
    fig, ax = plt.subplots(figsize=(11, 3.6))
    im = ax.imshow(m.values, aspect="auto", cmap=LinearSegmentedColormap.from_list("s", SECUENCIAL))
    ax.set_yticks(range(len(m.index)), [DIAS[d - 1] for d in m.index])
    ax.set_xticks(range(0, 24, 2), [f"{h:02d}" for h in range(0, 24, 2)])
    ax.set_xlabel("Hora de retiro")
    ax.set_title("G1. Demanda promedio por día y hora", loc="left", color=TINTA)
    fig.colorbar(im, ax=ax, label="Viajes por hora")
    fig.tight_layout(); fig.savefig(destino / "g1_demanda.png", dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 7))
    cmap = LinearSegmentedColormap.from_list("d", [c for _, c in DIVERGENTE])
    sc = ax.scatter(est["lon"], est["lat"], c=est["idb_promedio"], cmap=cmap, vmin=-1, vmax=1,
                    s=20 + 280 * est["actividad"] / est["actividad"].max(), edgecolors="white", linewidths=1)
    ax.set_xlabel("Longitud"); ax.set_ylabel("Latitud"); ax.set_aspect("equal")
    ax.set_title("G2. IDB promedio por cicloestación", loc="left", color=TINTA)
    fig.colorbar(sc, ax=ax, label="IDB (naranja pierde, azul acumula)", shrink=0.8)
    fig.tight_layout(); fig.savefig(destino / "g2_desbalance.png", dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 4))
    for tipo, nombre in TIPOS.items():
        p = perfil[perfil["tipo_dia"] == tipo].sort_values("hora")
        ax.plot(p["hora"], p["pct_viajes"], color=SERIE[tipo], lw=2, marker="o", ms=4, label=nombre)
    ax.set_xticks(range(0, 24, 2)); ax.grid(axis="y", color=REJILLA); ax.set_ylim(bottom=0)
    ax.set_xlabel("Hora de retiro"); ax.set_ylabel("% de los viajes del día")
    ax.legend(frameon=False); ax.set_title("G3. Perfil horario por tipo de día", loc="left", color=TINTA)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(); fig.savefig(destino / "g3_perfiles.png", dpi=150); plt.close(fig)


def _tabla_redistribucion(consultas: dict | None) -> str:
    """Resultado de la consulta C1 de MongoDB: estaciones prioritarias."""
    filas = (consultas or {}).get("C1_redistribucion") or []
    if not filas:
        return ""
    cuerpo = "".join(
        f"<tr><td>{html.escape(str(f['nombre'] or f['estacion_id']))}</td><td>{f['actividad']:,}</td>"
        f"<td>{f['idb_promedio']:.2f}</td><td>{f['dias_desbalance']} de {f['dias_evaluados']}</td></tr>"
        for f in filas)
    return ('<section class="fig"><h2>Estaciones prioritarias para redistribución (C1, MongoDB)</h2>'
            '<table><thead><tr><th>Estación</th><th>Actividad</th><th>IDB promedio</th>'
            f'<th>Días con desbalance</th></tr></thead><tbody>{cuerpo}</tbody></table></section>')


def _tablero(kpis: dict, figs: list[go.Figure], consultas: dict | None = None) -> str:
    k2 = kpis["K2_duracion_mediana_min"]
    k3 = kpis["K3_pct_estaciones_desbalance_recurrente"]
    det = kpis["detalle"]
    tarjetas = [
        ("K1. Viajes promedio por día", f"{kpis['K1_viajes_promedio_por_dia']:,.0f}",
         f"{det['viajes_validos']:,} viajes válidos en {det['dias_periodo']} días"),
        ("K2. Duración mediana", f"{k2['global']:.1f} min",
         f"Laborables {k2.get('laborable', float('nan')):.1f} min · "
         f"fines de semana {k2.get('fin_de_semana', float('nan')):.1f} min"),
        ("K3. Estaciones con desbalance recurrente", "—" if k3 is None else f"{k3:.1f} %",
         f"{det['estaciones_recurrentes']} de {det['estaciones_evaluadas']} estaciones evaluadas"),
    ]
    tiles = "".join(
        f'<div class="kpi"><div class="et">{html.escape(t)}</div><div class="v">{html.escape(v)}</div>'
        f'<div class="d">{html.escape(d)}</div></div>' for t, v, d in tarjetas)
    graficas = "".join(
        f'<section class="fig">{pio.to_html(f, full_html=False, include_plotlyjs=(i == 0), config={"displaylogo": False, "responsive": True})}</section>'
        for i, f in enumerate(figs))
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Tablero Ecobici</title>
<style>body{{font-family:Inter,system-ui,sans-serif;background:#f7f7f7;color:#1f1f1f;margin:0;padding:24px 16px}}
main{{max-width:1100px;margin:0 auto}}h1{{font-size:22px;margin:0 0 16px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin-bottom:16px}}
.kpi,.fig{{background:#fff;border:1px solid #e6e6e6;border-radius:8px;padding:16px}}.fig{{margin-bottom:16px}}
.et{{font-size:13px;color:#5c5c5c}}h2{{font-size:16px;margin:0 0 12px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #e6e6e6}}
td:nth-child(n+2),th:nth-child(n+2){{text-align:right}}.v{{font-size:32px;font-weight:600;margin:6px 0}}.d{{font-size:12px;color:#5c5c5c}}</style>
</head><body><main><h1>Demanda y balance del sistema Ecobici</h1><div class="kpis">{tiles}</div>{graficas}{_tabla_redistribucion(consultas)}</main></body></html>"""


def ejecutar(cfg: dict) -> dict:
    rutas = Rutas.desde(cfg)
    kpis = leer_json(rutas.reportes / "kpis.json")
    r1 = _leer(rutas, "r1_demanda_dia_hora")
    perfil = _leer(rutas, "r3_perfil_horario")
    est = (_leer(rutas, "desbalance")
           .merge(_leer(rutas, "actividad"), on="estacion_id")
           .merge(pd.read_parquet(rutas.clean_estaciones)[["estacion_id", "nombre", "lon", "lat"]],
                  on="estacion_id"))  # sólo las estaciones enlazadas al catálogo
    est = est[est["idb_promedio"].notna()]

    figs = [g1(r1), g2(est), g3(perfil)]
    rutas.figuras.mkdir(parents=True, exist_ok=True)
    for nombre, f in zip(["g1_demanda", "g2_desbalance", "g3_perfiles"], figs):
        f.write_html(rutas.figuras / f"{nombre}.html", include_plotlyjs="cdn")
    ruta_c = rutas.reportes / "consultas_nosql.json"
    consultas = leer_json(ruta_c) if ruta_c.exists() else None
    (rutas.figuras / "tablero.html").write_text(_tablero(kpis, figs, consultas), encoding="utf-8")
    _png(r1, est, perfil, rutas.figuras)
    log.info("Figuras en %s", rutas.figuras)
    return {"figuras": sorted(p.name for p in rutas.figuras.iterdir())}
