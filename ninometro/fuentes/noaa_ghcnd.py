"""Histórico de aeropuertos CORPAC en NOAA NCEI GHCN-Daily (IDs PEM000843xx). Copia de rain-monitor.

Los valores salen de GSOD (SYNOP) y traen flags de calidad ('D' = falló control de duplicados, 'O' = outlier);
se guardan en quality_flag porque el control de calidad del cálculo los usa.
"""
from __future__ import annotations

import json
from datetime import date

from ..http import fetch

SOURCE = "noaa_ghcnd"
PREFIX = "PEM000"


def daily(wmo: str, start: date, end: date) -> list[dict]:
    url = ("https://www.ncei.noaa.gov/access/services/data/v1?dataset=daily-summaries"
           f"&stations={PREFIX}{wmo}&startDate={start}&endDate={end}&dataTypes=PRCP&format=json&units=metric"
           "&includeAttributes=true")
    f = fetch(url, raw_subdir="noaa_ghcnd", raw_name=f"{wmo}_{start:%Y%m%d}_{end:%Y%m%d}.json")
    return [{"source": SOURCE, "station_id": wmo, "date": date.fromisoformat(x["DATE"]),
             "precipitation_mm": float(x["PRCP"]) if x.get("PRCP") not in (None, "") else None,
             "quality_flag": "contraste_tercero;" + (x.get("PRCP_ATTRIBUTES") or "")} for x in json.loads(f.content)]
