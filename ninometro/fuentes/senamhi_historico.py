"""Series históricas diarias SENAMHI (portal "Descarga de datos hidrometeorológicos"). Copia de rain-monitor.

- La ficha pública `mapas/descarga-datos/descarga/?cod=<codigo>` trae un gráfico Highcharts con la serie diaria
  completa (precipitación, Tmax, Tmin). `categories` solo trae el año de cada observación: las fechas se reconstruyen
  como días consecutivos y se verifica que el año de cada día coincida con su categoría.
- Cobertura observada: hasta 2013-12-31. Faltante = 'null' o vacío; nunca se convierte en cero.
- Los códigos de esta red (p. ej. 000132) NO son los del monitor actual (#103038).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..http import fetch

STATION_URL = "https://www.senamhi.gob.pe/mapas/descarga-datos/descarga/?cod={cod}"
SOURCE = "senamhi_historico"


def parse_station_html(html: str) -> list[dict]:
    """[{date, precipitation_mm}] sin imputar faltantes."""
    cats = [c.strip("' \n\r\t") for c in re.search(r"categories:\s*\[(.*?)\]", html, re.S).group(1).split(",")]
    series = [s.split(",") for s in re.findall(r"data:\s*\[(.*?)\]", html, re.S)]
    if cats and cats[-1] == "":
        cats = cats[:-1]
    precip = series[0][:len(cats)]
    start = date(int(cats[0]) + 1, 1, 1) - timedelta(days=cats.count(cats[0]))
    out = []
    for i, y in enumerate(cats):
        d = start + timedelta(days=i)
        if str(d.year) != y:
            raise ValueError(f"Desfase de calendario en índice {i}: {d} vs categoría {y}")
        v = precip[i].strip()
        out.append({"date": d, "precipitation_mm": None if v in ("", "null") else float(v)})
    return out


def fetch_station(cod: str) -> list[dict]:
    url = STATION_URL.format(cod=cod)
    f = fetch(url, raw_subdir="senamhi_historico/estaciones", raw_name=f"{cod}.html")
    rows = parse_station_html(f.content.decode("utf-8", "replace"))
    for r in rows:
        r.update(source=SOURCE, station_id=cod, quality_flag="historico_senamhi")
    return rows
