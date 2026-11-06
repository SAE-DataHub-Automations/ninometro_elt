"""Partes SYNOP de aeropuertos (CORPAC y Guayaquil) vía Ogimet. FUENTE DE CONTRASTE, no SENAMHI.

Precipitación: grupo 24 h de la sección 333 (6RRR4 o 7RRRR) del parte de 12 UTC (07:00 Lima), asignado al día de
la fecha del parte. iR=3 = sin precipitación (0); parte de 12 UTC ausente = faltante.
"""
from __future__ import annotations

import os
import time
from datetime import date, timedelta

from ..http import fetch
from ..logger import get_logger

log = get_logger("ninometro.ogimet")
SOURCE = "ogimet_synop"
_TR = {"1": 6, "2": 12, "3": 18, "4": 24, "5": 1, "6": 2, "7": 3, "8": 9, "9": 15}
MAX_24H_MM = 300.0  # por encima, se marca como sospechoso (no se usa) hasta revisarlo a mano


def _rrr(s: str) -> float:
    v = int(s)
    return 0.0 if v == 990 else (round((v - 990) / 10, 1) if v > 990 else float(v))


def _ordered(groups: list[str]) -> list[str]:
    """Grupos de 5 cifras en orden ascendente del primer dígito; corta al primer desorden.

    Un '7xxxx' después de un '8xxxx' (nubes) no es lluvia: el orden de la sección lo descarta.
    """
    out, last = [], 0
    for x in groups:
        if len(x) != 5 or not x[0].isdigit():
            continue
        d = int(x[0])
        if d < last:
            break
        out.append(x)
        last = d
    return out


def decode_precip(msg: str) -> tuple[str, list[tuple[int | None, float]], list[str]]:
    """Devuelve (iR, [(horas, mm)], grupos_sospechosos) de un mensaje SYNOP AAXX."""
    g = msg.rstrip("=").split()
    body = g[g.index("AAXX") + 3:]
    ir = body[0][0]
    s3 = body[body.index("333") + 1:] if "333" in body else []
    s1 = body[1:body.index("333")] if "333" in body else body[1:]
    for x in ("555", "444"):
        if x in s3:
            s3 = s3[:s3.index(x)]
    out, suspect = [], []
    for x in _ordered(s1[2:]) + _ordered(s3):
        if x[0] == "6" and x[1:4].isdigit():
            rrr = int(x[1:4])
            if 900 <= rrr < 990:  # 900-989 mm: código mal usado, no una medición plausible
                suspect.append(x)
            else:
                out.append((_TR.get(x[4]), _rrr(x[1:4])))
    for x in _ordered(s3):
        if x[0] == "7" and x[1:].isdigit() and x[1:] != "9999":
            mm = 0.0 if x[1:] == "9998" else int(x[1:]) / 10
            (suspect.append(x) if mm > MAX_24H_MM else out.append((24, mm)))
    return ir, out, suspect


def parse_synop_text(text: str, wmo: str, url: str, downloaded_at: str) -> list[dict]:
    rows = []
    for line in text.splitlines():
        p = line.strip().split(",", 6)
        if len(p) < 7 or p[4] != "12":
            continue
        try:
            ir, pr, sus = decode_precip(p[6])
        except (ValueError, IndexError):
            continue  # parte mal formado: queda como faltante
        v24 = [mm for h, mm in pr if h == 24 and mm <= MAX_24H_MM]
        if v24:
            val, flag = v24[0], "contraste_tercero"
        elif sus or any(h == 24 for h, _ in pr):
            val, flag = None, "contraste_tercero;sospechoso:" + "|".join(sus or [f"{mm}" for h, mm in pr if h == 24])
        else:
            val, flag = (0.0 if ir == "3" else None), "contraste_tercero"
        rows.append({"source": SOURCE, "station_id": wmo, "date": date(int(p[1]), int(p[2]), int(p[3])),
                     "precipitation_mm": val, "quality_flag": flag, "downloaded_at": downloaded_at, "source_url": url})
    return rows


def daily_from_synop(wmo: str, start: date, end: date) -> list[dict]:
    url = f"https://www.ogimet.com/cgi-bin/getsynop?block={wmo}&begin={start:%Y%m%d}0000&end={end:%Y%m%d}2359"
    f = fetch(url, raw_subdir="ogimet_synop", raw_name=f"{wmo}_{start:%Y%m%d}_{end:%Y%m%d}.txt")
    return parse_synop_text(f.content.decode("ascii", "replace"), wmo, url, f.downloaded_at)


def daily_from_block(estaciones: list[str], start: date, end: date) -> list[dict]:
    """Un solo pedido para todas las estaciones con el mismo prefijo (84 = Perú y Ecuador) y se filtran las pedidas.

    Trae lo mismo que un pedido por estación (mismo texto por estación, mismo decodificador), sin las pausas.
    """
    prefijo = os.path.commonprefix(estaciones)
    if len(prefijo) < 2:
        raise ValueError(f"estaciones sin prefijo común de bloque: {estaciones}")
    url = f"https://www.ogimet.com/cgi-bin/getsynop?block={prefijo}&begin={start:%Y%m%d}0000&end={end:%Y%m%d}2359"
    f = fetch(url, raw_subdir="ogimet_synop", raw_name=f"bloque{prefijo}_{start:%Y%m%d}_{end:%Y%m%d}.txt")
    por_est: dict[str, list[str]] = {w: [] for w in estaciones}
    for line in f.content.decode("ascii", "replace").splitlines():
        w = line.split(",", 1)[0].strip()
        if w in por_est:
            por_est[w].append(line)
    if not any(por_est.values()):
        raise ValueError("el pedido por bloque no trajo ninguna de las estaciones pedidas")
    return [r for w in estaciones for r in parse_synop_text("\n".join(por_est[w]), w, url, f.downloaded_at)]


def descargar(hoy: date, estaciones: list[str], dias: int) -> list[dict]:
    try:
        return daily_from_block(estaciones, hoy - timedelta(days=dias), hoy)
    except (RuntimeError, ValueError) as e:
        log.warning("Ogimet por bloque falló (%s); se pide estación por estación", e)
    rows = []
    for i, wmo in enumerate(estaciones):
        if i:
            time.sleep(2)  # pausa corta para no saturar Ogimet
        rows += daily_from_synop(wmo, hoy - timedelta(days=dias), hoy)
    return rows
