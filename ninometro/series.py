"""Series del Niñómetro listas para el cálculo, con los textos que muestra el tablero (etiqueta de la normal y nota).

Una sola versión para el ETL (export.py, que guarda esos textos en el SQL) y para dashboard/build_dashboard.py.
Copia de la preparación de rain-monitor/dashboard/build_dashboard.py (versión del 2026-12-04).
"""
from __future__ import annotations

from . import calculo as N
from . import config
from .reglas import OWN_NORMAL_LABEL


def preparar(con) -> list[dict]:
    blocks = [dict(b) for b in config.SERIES]
    for b in blocks:
        if b["network"] == "aeropuerto" and b.get("hist_source") == "noaa_ghcnd":
            w = b["cur_id"]
            b["own_normal_parts"] = [("noaa_ghcnd", w, 1981, 2000), ("ogimet_synop", w, 2001, 2025)]
            b["own_normal_label"] = OWN_NORMAL_LABEL
    for b in blocks:
        sid = b.pop("normal_id", None)
        if not sid:
            continue
        name, lat, lon = con.execute("select station_name, latitude, longitude from stations "
                                     "where source='senamhi_historico' and station_id=?", [sid]).fetchone()
        d = round(N.km(config.AIRPORT_XY[b["cur_id"]], (lat, lon)), 1)
        far = d > config.MAX_NORMAL_KM
        b.update(normal_source="senamhi_historico", normal_id=sid, normal_far=far,
                 normal_label=f"SENAMHI {name.title()} ({sid}), a {f'{d:.1f}'.replace('.', ',')} km del aeropuerto · otra fuente y otra estación")
        if far:
            # decisión del usuario 2026-10-28: se usa igual, marcada con asterisco
            b["note"] = (b.get("note", "") + f" ** Normal de {name.title()}, a {d:.0f} km del aeropuerto (más de "
                         f"{config.MAX_NORMAL_KM} km): podría no representar el clima de {b['name']}; normal y múltiplo, referenciales.").strip()
    return blocks
