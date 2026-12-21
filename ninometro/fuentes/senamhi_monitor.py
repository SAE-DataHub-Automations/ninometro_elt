"""Monitor meteorológico de precipitación de SENAMHI (capas WFS en IDESEP).

- Las capas son rodantes: `prec_{n}_all_points`, n = 1..15 (1 = día más reciente). Fuera de esa ventana el dato
  desaparece: por eso se acumula día a día (en la tabla diaria de datasae).
- La fecha de cada n solo figura en el HTML del visor (`data-corrltv="n">AAAA-MM-DD`).
- `prec_{n}_all_points` no trae código; `prec_{n}_ac07d_all_points` (acumulado 7 días) sí, y se enlazan por coordenadas.
  Se baja un solo acumulado (el más reciente) para los 15 días; el de cada día solo si falta alguna estación pedida.
- Una estación que no reporta un día NO aparece en la capa de ese día: ausencia = faltante, nunca cero.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from ..http import fetch
from ..logger import get_logger

log = get_logger("ninometro.senamhi_monitor")

VIEWER = "https://www.senamhi.gob.pe/mapas/mapa-monitoreo-meteo/monitoreo-precipitacion.php"
WFS = ("https://idesep.senamhi.gob.pe/geoserver/monitoreo_meteorologico/ows?service=WFS&version=1.0.0"
       "&request=GetFeature&outputFormat=application/json&typeName=monitoreo_meteorologico:")
SOURCE = "senamhi_monitor"


def coord_key(lon: float, lat: float) -> str:
    return f"{lon:.4f},{lat:.4f}"


def window_dates(hoy: date) -> dict[int, date]:
    """Mapa n -> fecha de observación según el visor."""
    html = fetch(VIEWER, raw_subdir="senamhi_monitor/viewer", raw_name=f"viewer_{hoy:%Y%m%d}.html").content
    pairs = re.findall(rb'data-corrltv="(\d+)">(\d{4}-\d{2}-\d{2})<', html)
    if not pairs:
        raise RuntimeError("No se encontró el mapa n->fecha en el visor (¿cambió el HTML?)")
    return {int(n): date.fromisoformat(d.decode()) for n, d in pairs}


def fetch_layer(n: int, obs_date: date, acc7: bool = False) -> tuple[list[dict], str, str]:
    layer = f"prec_{n}_ac07d_all_points" if acc7 else f"prec_{n}_all_points"
    kind = "ac07d" if acc7 else "daily"
    f = fetch(WFS + layer, raw_subdir=f"senamhi_monitor/{kind}", raw_name=f"{obs_date:%Y%m%d}_{layer}.json")
    return json.loads(f.content)["features"], f.downloaded_at, WFS + layer


def codes_from_ac07d(features: list[dict]) -> dict[str, str]:
    return {coord_key(*x["geometry"]["coordinates"][:2]): x["properties"]["codigo"] for x in features}


def parse_daily(features: list[dict], obs_date: date, downloaded_at: str, url: str, codes: dict[str, str]) -> list[dict]:
    rows = []
    for x in features:
        p = x["properties"]
        lon, lat = x["geometry"]["coordinates"][:2]
        k = coord_key(lon, lat)
        rows.append({"source": SOURCE, "station_id": codes.get(k, f"xy:{k}"), "date": obs_date,
                     "precipitation_mm": p.get("prec"), "quality_flag": "preliminar",
                     "downloaded_at": downloaded_at, "source_url": url})
    return rows


PARALELO = 2  # días del monitor que se piden a la vez; pocos, para no cargar a SENAMHI


def _codigos_base(dias: list[tuple[int, date]]) -> dict[str, str]:
    """Coordenada -> código, desde el acumulado de 7 días más reciente que responda ({} si ninguno respondió).

    La relación coordenada-código no cambia de un día a otro: basta una capa para los 15 días (antes se bajaba una
    por día, 15 pedidos más).
    """
    for n, d in dias[:3]:
        try:
            ac7, _, _ = fetch_layer(n, d, acc7=True)
            return codes_from_ac07d(ac7)
        except (RuntimeError, ValueError, KeyError) as e:  # ValueError: respuesta vacía o no JSON (17/18-dic-2026)
            log.warning("acumulado 7 días de la capa %s no disponible: %s", n, e)
    return {}


def _dia(n: int, d: date, estaciones: set[str], base: dict[str, str]) -> list[dict]:
    try:
        feats, ts, url = fetch_layer(n, d)
        codes = base
        if not estaciones <= set(base.values()):
            # alguna estación pedida no está en la capa base (p. ej. no reportó en 7 días): método original, con
            # el acumulado de 7 días de ese mismo día
            ac7, _, _ = fetch_layer(n, d, acc7=True)
            codes = {**base, **codes_from_ac07d(ac7)}
    except (RuntimeError, ValueError, KeyError) as e:  # capa caída o respuesta vacía: solo se pierde ese día
        log.error("capa %s (%s) no disponible: %s", n, d, e)
        return []
    return [r for r in parse_daily(feats, d, ts, url, codes) if r["station_id"] in estaciones]


def descargar(hoy: date, estaciones: set[str]) -> list[dict]:
    """Los 15 días del monitor, solo para las estaciones pedidas. Se piden de a PARALELO días a la vez."""
    dias = sorted(window_dates(hoy).items())
    base = _codigos_base(dias)
    with ThreadPoolExecutor(max_workers=PARALELO) as ex:
        partes = list(ex.map(lambda nd: _dia(nd[0], nd[1], estaciones, base), dias))  # map conserva el orden
    return [r for p in partes for r in p]
