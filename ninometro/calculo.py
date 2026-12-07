"""Reglas de cálculo del Niñómetro (copia de rain-monitor/src/transforms/ninometro.py + km y tidy del tablero).

Las reglas son las mismas del tablero. Lo único que cambia es la velocidad: window() usa un índice por mes (_index)
y las series se leen una sola vez por cálculo (load con caché). Si cambian las reglas en el tablero, hay que
trasladarlas aquí a mano.

Matriz: campañas Sep-Jul × mes, con cobertura, normal y múltiplo.

Reglas: un mes solo se muestra como comparable si tiene >= MIN_COMPLETE % de días; el mes en curso
se compara contra la normal de la MISMA ventana (días 1..d), calculada día a día, no prorrateada.
GHCN marca con flag 'D' (falló control de duplicados) muchos días, casi todos con 0 mm: se cuentan
como dato pero se informa cuántos hay, porque un 0 con flag D podría ser un parte faltante.
"""
from __future__ import annotations

import calendar
from datetime import date

import numpy as np
import pandas as pd

MIN_COMPLETE = 80.0  # bajado de 90 a 80 el 2026-12-03 (decisión de la usuaria; Talara oct-nov 2026)
NORMAL_PERIOD = (1991, 2020)
MIN_NORMAL_YEARS = 20
MIN_NORMAL_YEARS_FEN = 18  # sin años FEN algunos meses no llegan a 20; se acepta 18 y se marca (decisión 2026-10-29)
FEN_YEARS = {1992, 1998, 2017}  # años con Niño costero que se excluyen de la normal (decisión del usuario 2026-10-29)
NORMAL_MIN_COMPLETE = 80.0  # para la normal basta 80 % de días por mes (decisión 2026-10-28, ver registro)
MONTHS = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7]
MONTH_LBL = ["Sep", "Oct", "Nov", "Dic", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul"]
# Exclusiones manuales declaradas (todas las fuentes de la estación). Quedan como faltante, no como cero.
MANUAL_EXCLUDE = {
    ("84452", date(2010, 10, 20)): "Chiclayo 60 mm: sube la normal de oct de ~1,2 a 4,2 mm; mismo parte en Ogimet y "
                                   "NOAA, no verificable. Excluido por decisión del usuario 2026-10-28",
}


_LOADS: dict = {}


def reiniciar() -> None:
    """Vacía los cachés (series leídas, índices y años de la normal). Se llama al empezar cada cálculo."""
    _LOADS.clear()
    _IDX.clear()
    _NYEARS.clear()


def load(con, source: str, station_id: str) -> pd.DataFrame:
    """Serie con control de calidad; se lee una sola vez por cálculo (caché). No modificar el DataFrame devuelto."""
    key = (id(con), source, station_id)
    hit = _LOADS.get(key)
    if hit is None or hit[0] is not con:
        hit = _LOADS[key] = (con, _load(con, source, station_id))
    return hit[1]


def _load(con, source: str, station_id: str) -> pd.DataFrame:
    df = con.execute("select date, precipitation_mm, quality_flag, source_url from precipitation_daily "
                     "where source=? and station_id=? order by date", [source, station_id]).df()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    qf = df["quality_flag"].fillna("")
    df["dflag"] = qf.str.contains(";D", regex=False)
    if source == "noaa_ghcnd":
        # Control propio (2026-10-28): GSOD parece leer códigos SYNOP 9xx como mm (991 -> 99,1 mm).
        # Se excluyen: flag de calidad 'O' (outlier) y valores de 90,0 a 99,9 mm. Quedan como faltantes.
        qflag = qf.str.split(";").str[1].fillna("").str.split(",").str[1].fillna("")
        bad = (qflag == "O") | df["precipitation_mm"].between(90.0, 99.95)
        # Estaciones áridas (mediana anual < 10 mm: Trujillo, Chimbote, Lima, Pisco): un día > 50 mm se
        # excluye (p. ej. Lima 271 mm el 29-ene-1995). En el norte NO se excluye: días de 100+ mm son
        # reales en episodios FEN; solo se cuentan como "a revisar".
        v = df["precipitation_mm"].where(~bad)
        yrs = pd.to_datetime(df["date"]).dt.year
        tot = v.groupby(yrs).agg(["count", "sum"])
        med = tot[tot["count"] >= 292]["sum"].median()
        if pd.notna(med) and med < 10:
            bad = bad | (v > 50)
            df["qc_review"] = False
        else:
            df["qc_review"] = v > max(3 * med, 50) if pd.notna(med) else False
        df["qc_excluded"] = bad
        df.loc[bad, "precipitation_mm"] = None
    else:
        df["qc_excluded"] = False
        df["qc_review"] = False
    manual = df["date"].map(lambda d: (station_id, d) in MANUAL_EXCLUDE)
    df.loc[manual, "precipitation_mm"] = None
    df["qc_excluded"] = df["qc_excluded"] | manual
    return df.drop_duplicates("date")


def load_merged(con, parts: list[tuple[str, str, int, int]]) -> pd.DataFrame:
    """Une tramos de distintas fuentes de la MISMA estación, sin solaparlos: [(source, id, año_ini, año_fin)]."""
    key = (id(con), "merged", tuple(map(tuple, parts)))
    hit = _LOADS.get(key)
    if hit is None or hit[0] is not con:
        hit = _LOADS[key] = (con, _load_merged(con, parts))
    return hit[1]


def _load_merged(con, parts: list[tuple[str, str, int, int]]) -> pd.DataFrame:
    dfs = []
    for src, sid, y0, y1 in parts:
        d = load(con, src, sid)
        yrs = pd.to_datetime(d["date"]).dt.year
        dfs.append(d[(yrs >= y0) & (yrs <= y1)])
    return pd.concat(dfs).drop_duplicates("date").sort_values("date").fillna({"qc_excluded": False, "qc_review": False})


_IDX: dict = {}


def _index(df: pd.DataFrame) -> dict:
    """Índice de la serie por (año, mes), armado una sola vez por serie (optimización de ninometro-etl).

    Antes, window() filtraba la serie completa en cada llamada (~5 ms, ~100 000 llamadas por corrida). Ahora guarda,
    por mes y en orden de fecha, los días con dato y sus valores; window() solo corta un prefijo. El resultado es el
    mismo: se suman los mismos valores, en el mismo orden y con la misma función de numpy.
    """
    hit = _IDX.get(id(df))
    if hit is not None and hit[0] is df:
        return hit[1]
    dates = df["date"].tolist()
    mm = pd.to_numeric(df["precipitation_mm"], errors="coerce").to_numpy(dtype=float)
    ok = ~np.isnan(mm)
    zeros = np.zeros(len(df), dtype=bool)
    dfl = df["dflag"].to_numpy(dtype=bool)
    qex = df["qc_excluded"].to_numpy(dtype=bool) if "qc_excluded" in df else zeros
    qrev = df["qc_review"].to_numpy(dtype=bool) if "qc_review" in df else zeros
    day = np.array([d.day for d in dates], dtype=int)
    grupos: dict = {}
    for i, d in enumerate(dates):
        grupos.setdefault((d.year, d.month), []).append(i)
    idx = {}
    for k, ii in grupos.items():
        ii = np.asarray(ii)
        vi = ii[ok[ii]]
        idx[k] = (day[ii], qex[ii], day[vi], mm[vi], dfl[vi], qrev[vi])
    _IDX[id(df)] = (df, idx)
    return idx


def window(df: pd.DataFrame, y: int, m: int, last_day: int | None = None) -> dict:
    nd = last_day or calendar.monthrange(y, m)[1]
    date(y, m, nd)  # misma validación que el original (día inexistente -> ValueError)
    g = _index(df).get((y, m))
    if g is None:
        return {"mm": None, "days": 0, "expected": nd, "complete": 0.0, "dflag_days": 0, "qc_excluded": 0, "qc_review": 0}
    all_days, qex, ok_days, vals, dfl, qrev = g
    ka = int(np.searchsorted(all_days, nd, side="right"))  # filas del 1 al nd (con o sin dato)
    k = int(np.searchsorted(ok_days, nd, side="right"))  # filas con dato del 1 al nd
    return {"mm": round(float(vals[:k].sum()), 1) if k else None, "days": k,
            "expected": nd, "complete": round(100 * k / nd, 1), "dflag_days": int(dfl[:k].sum()),
            "qc_excluded": int(qex[:ka].sum()), "qc_review": int(qrev[:k].sum())}


def campaign(df: pd.DataFrame, y0: int, today: date) -> list[dict | None]:
    out = []
    for m in MONTHS:
        y = y0 if m >= 9 else y0 + 1
        if date(y, m, 1) > today:
            out.append(None)  # mes futuro: NA, nunca cero
            continue
        partial = (y, m) == (today.year, today.month)
        last = min(today.day, calendar.monthrange(y, m)[1]) if partial else None
        w = window(df, y, m, last)
        w["partial_to"] = last
        out.append(w)
    return out


_NYEARS: dict = {}


def normal(df: pd.DataFrame, m: int, last_day: int | None = None) -> dict:
    # Los años de la normal se eligen una vez por mes (cobertura del mes completo) y valen para toda ventana
    # 1..d: así la normal acumulada solo sube y su último día coincide con la del mes (decisión 2026-10-28).
    key = (id(df), m)
    if key not in _NYEARS:
        _NYEARS[key] = (df, [y for y in range(NORMAL_PERIOD[0], NORMAL_PERIOD[1] + 1)
                             if y not in FEN_YEARS and window(df, y, m)["complete"] >= NORMAL_MIN_COMPLETE])
    yrs = _NYEARS[key][1]
    vals = [window(df, y, m, last_day)["mm"] or 0.0 for y in yrs]
    ok = len(vals) >= MIN_NORMAL_YEARS_FEN
    return {"few_years": ok and len(vals) < MIN_NORMAL_YEARS, "mm": round(sum(vals) / len(vals), 2 if last_day else 1) if ok else None, "years": len(vals), "window_to": last_day,
            "first": min(yrs) if yrs else None, "last": max(yrs) if yrs else None}


def block(con, cfg: dict, today: date) -> dict:
    hist = load(con, cfg["hist_source"], cfg["hist_id"]) if cfg.get("hist_source") else None
    # La normal puede venir de otra estación/red (declarado en cfg, nunca automático)
    ndf = load(con, cfg["normal_source"], cfg["normal_id"]) if cfg.get("normal_source") else hist
    normal_label, normal_far = cfg.get("normal_label"), cfg.get("normal_far", False)
    if cfg.get("own_normal_parts"):
        own = load_merged(con, cfg["own_normal_parts"])
        if all(normal(own, m)["mm"] is not None for m in MONTHS):
            # la normal de la propia estación tiene prioridad sobre la SENAMHI cercana
            ndf, normal_label, normal_far = own, cfg["own_normal_label"], False
    cur = load(con, cfg["cur_source"], cfg["cur_id"])
    rows = []
    for y0 in (1982, 1997):
        rows.append({"label": f"{y0}-{str(y0 + 1)[2:]}", "cells": campaign(hist, y0, today) if hist is not None else [None] * 11,
                     "source": cfg.get("hist_label", "sin fuente histórica")})
    cur_cells = campaign(cur, 2026, today)
    rows.append({"label": "2026-27", "cells": cur_cells, "source": cfg["cur_label"], "current": True})
    norms, mults = [], []
    for m, c in zip(MONTHS, cur_cells):
        n = normal(ndf, m) if ndf is not None else {"mm": None, "years": 0}
        if c and c.get("partial_to"):
            n_same = normal(ndf, m, c["partial_to"]) if ndf is not None else {"mm": None, "years": 0}
        else:
            n_same = n
        norms.append(n)
        if c and c["mm"] is not None and c["complete"] >= MIN_COMPLETE and n_same["mm"]:
            mults.append({"x": round(c["mm"] / n_same["mm"], 1), "normal_same": n_same["mm"], "years": n_same["years"], "few_years": n_same.get("few_years", False),
                          "window_to": c.get("partial_to")})
        elif c is None:
            mults.append(None)  # mes futuro
        elif n_same["mm"] is None:
            mults.append({"x": None, "reason": "Sin múltiplo: no hay normal para este mes."})
        elif c["mm"] is None or c["complete"] < MIN_COMPLETE:
            mults.append({"x": None, "reason": f"Sin múltiplo: el 2026 tiene {c['days']} de {c['expected']} días "
                          f"({c['complete']:.0f}%, se exige {MIN_COMPLETE:.0f}%). La normal sí existe."})
        else:
            mults.append({"x": None, "reason": "Sin múltiplo: la normal es 0 mm."})
    note = cfg.get("note", "")
    for i, (m, c, x) in enumerate(zip(MONTHS, cur_cells, mults)):
        if c and x and x["x"] is None and "La normal sí existe" in x["reason"] and c["mm"] is not None:
            y = 2026 if m >= 9 else 2027
            got = set(cur.dropna(subset=["precipitation_mm"])["date"])
            miss = [d for d in range(1, c["expected"] + 1) if date(y, m, d) not in got]
            dias = ", ".join(map(str, miss[:-1])) + f" y {miss[-1]}" if len(miss) > 1 else str(miss[0])
            falta = (f"falta el parte del día {dias}" if len(miss) == 1 else f"falta el parte de los días {dias}") if len(miss) <= 6 else f"faltan {len(miss)} de {c['expected']} días"
            note = (note + f" {MONTH_LBL[i]} sin múltiplo: {falta} del 2026 "
                    f"({c['complete']:.0f}% de cobertura; se exige {MIN_COMPLETE:.0f}%). La normal sí existe.").strip()
    # serie diaria de la temporada: [fecha, mm (None = sin parte), acumulado del mes, normal acumulada del mes]
    # 1997-98 día a día (mismo día y mes, año 1997 sep-dic / 1998 ene-jul), acumulado del mes; None si el mes no llega al 80%
    h97, ok97 = {}, {}
    if hist is not None:
        h97 = {r: (None if v != v else float(v)) for r, v in zip(hist["date"], hist["precipitation_mm"])}
    def c97(d0, _acc={}):
        y = 1997 if d0.month >= 9 else 1998
        k = (y, d0.month)
        if k not in ok97:
            ok97[k] = hist is not None and window(hist, y, d0.month)["complete"] >= MIN_COMPLETE
        if not ok97[k]:
            return None
        try:
            d1 = date(y, d0.month, d0.day)
        except ValueError:
            return None
        return round(sum(h97.get(date(y, d0.month, i)) or 0.0 for i in range(1, d1.day + 1)), 1)
    daily, got, acc, d = [], dict(zip(cur["date"], cur["precipitation_mm"])), 0.0, date(2026, 9, 1)
    while d <= today:
        acc = 0.0 if d.day == 1 else acc
        v = got.get(d)
        v = None if v is None or v != v else float(v)
        acc += v or 0.0
        nm = normal(ndf, d.month, d.day)["mm"] if ndf is not None else None
        daily.append([d.isoformat(), v, round(acc, 1), nm, 0, c97(d)])
        d += pd.Timedelta(days=1)
    # resto del mes en curso: solo la normal acumulada (vista "Mes en curso")
    while d.month == today.month:
        daily.append([d.isoformat(), None, None, normal(ndf, d.month, d.day)["mm"] if ndf is not None else None, 1, c97(d)])
        d += pd.Timedelta(days=1)
    has = cur.dropna(subset=["precipitation_mm"])
    has = has[(has.date >= date(2026, 9, 1)) & (has.date <= today)]  # solo la temporada en curso
    last = has["date"].max() if len(has) else None
    return {"last_data": str(last) if last is not None else None, "station": cfg["name"], "country": cfg.get("country", "Perú"), "network": cfg["network"],
            "rows": rows, "daily": daily, "normal": norms, "multiple": mults, "note": note,
            "normal_label": normal_label, "normal_far": normal_far, "normal_own": ndf is not hist and normal_label == cfg.get("own_normal_label")}


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distancia en km (haversine)."""
    import math
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    return 2 * 6371 * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


def tidy(blk: dict) -> dict:
    """Si terminó usando la normal propia, la advertencia de distancia ya no aplica."""
    if not blk.get("normal_far") and "** Normal de" in blk.get("note", ""):
        blk["note"] = blk["note"].split("** Normal de")[0].strip()
    if blk.get("normal_own") and blk.get("note", "").startswith("Sin normal"):
        blk["note"] = ""
    return blk
