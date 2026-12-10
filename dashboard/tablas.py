"""Arma el JSON del tablero copiando valores de las tablas ya calculadas por el ETL (sin recalcular nada).

Solo biblioteca estándar: lo usa la función de Vercel (api/datos.py). Devuelve exactamente la misma estructura que
dashboard/build_dashboard.py (que recalcula desde el histórico); scripts/verificar_tablero.py compara ambas.

Tablas que lee (las escribe el ETL de la laptop):
- clima_lluvia_ninometro_estaciones: ficha de cada serie (orden = id), nota final, etiqueta de la normal, red.
- clima_lluvia_ninometro_mes: celdas de 1982-83, 1997-98 y la temporada en curso, normal y múltiplo.
- clima_lluvia_normal_diario: normal acumulada día a día de la temporada en curso.
- clima_lluvia_diario: lluvia diaria de las 3 temporadas (mm con control de calidad, excluido_qc, a_revisar).
- clima_lluvia_historico_diario: solo los días con flag D de NOAA (marca_calidad), para contarlos en el tooltip.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta

from ninometro.reglas import (FUENTE_NORMAL_PROPIA, MIN_COMPLETE, MONTH_LBL, MONTHS, NORMAL_MISMA_ESTACION,
                              NORMAL_PERIOD, SIN_FUENTE_HIST, TEMPORADA_ACTUAL, TEMPORADAS_HIST)


def _f(v):
    """Decimal/int de Postgres -> float de Python (None se mantiene)."""
    return None if v is None else float(v)


def _i(v):
    return None if v is None else int(v)


def _d(v) -> date:
    return v if isinstance(v, date) and not isinstance(v, datetime) else date.fromisoformat(str(v)[:10])


def _etiqueta(y0: int) -> str:
    return f"{y0}-{str(y0 + 1)[2:]}"


def dia_de_corte(mes: list[dict], hoy: date) -> date:
    """Fecha con la que calculó el ETL: el mes en curso tiene hasta_dia (p. ej. un sábado se ve el corte del viernes)."""
    cur = _etiqueta(TEMPORADA_ACTUAL)
    parciales = [(_d(r["periodo"]), r["hasta_dia"]) for r in mes if r["campania"] == cur and r.get("hasta_dia")]
    if not parciales:
        return hoy
    p, d = max(parciales)
    return date(p.year, p.month, int(d))


def armar(est: list[dict], mes: list[dict], normal_diario: list[dict], diario: list[dict], marcas_d: list[dict],
          today: date | None = None, generated: datetime | None = None, reportes: list | None = None) -> dict:
    today = today or dia_de_corte(mes, date.today())
    mes_por = defaultdict(dict)  # (serie, campaña) -> {periodo: fila}
    for r in mes:
        mes_por[(r["estacion_ninometro"], r["campania"])][_d(r["periodo"])] = r
    nd_por = defaultdict(dict)
    for r in normal_diario:
        nd_por[r["estacion_ninometro"]][_d(r["periodo"])] = _f(r["normal_acum_mm"])
    flag_d = {(r["fuente"], r["estacion_id"], _d(r["periodo"])) for r in marcas_d}  # días NOAA con flag D
    dia_por = defaultdict(dict)  # (serie, rol) -> {fecha: fila}
    for r in diario:
        dia_por[(r["estacion_ninometro"], r["rol"])][_d(r["periodo"])] = r

    def celdas(serie: str, y0: int, rol: str, hay: bool, actual: bool) -> list:
        if not hay:
            return [None] * 11
        filas, dias = mes_por[(serie, _etiqueta(y0))], dia_por[(serie, rol)]
        out = []
        for m in MONTHS:
            y = y0 if m >= 9 else y0 + 1
            if date(y, m, 1) > today:
                out.append(None)  # mes futuro: NA, nunca cero
                continue
            r = filas[date(y, m, 1)]
            nd = r["hasta_dia"] or calendar.monthrange(y, m)[1]
            ds = [dias[date(y, m, k)] for k in range(1, int(nd) + 1) if date(y, m, k) in dias]
            con_dato = [x for x in ds if x["mm"] is not None]
            out.append({"mm": _f(r["mm"]), "days": _i(r["dias_con_dato"]), "expected": _i(r["dias_ventana"]),
                        "complete": _f(r["cobertura_pct"]),
                        "dflag_days": sum((x["fuente"], x["estacion_id"], _d(x["periodo"])) in flag_d for x in con_dato),
                        "qc_excluded": sum(bool(x["excluido_qc"]) for x in ds),
                        "qc_review": sum(bool(x["a_revisar"]) for x in con_dato),
                        "partial_to": _i(r["hasta_dia"])})
        return out

    blocks = []
    for e in est:
        serie, hay_hist, hay_normal = e["estacion_ninometro"], e["hist_fuente"] is not None, e["normal_fuente"] is not None
        cur_lbl = _etiqueta(TEMPORADA_ACTUAL)
        rows = []
        for y0 in TEMPORADAS_HIST:
            filas = mes_por[(serie, _etiqueta(y0))]
            src = next(iter(filas.values()))["fuente"] if filas else SIN_FUENTE_HIST
            rows.append({"label": _etiqueta(y0), "cells": celdas(serie, y0, "historico", hay_hist, False), "source": src})
        cur_cells = celdas(serie, TEMPORADA_ACTUAL, "actual", True, True)
        cur_filas = mes_por[(serie, cur_lbl)]
        rows.append({"label": cur_lbl, "cells": cur_cells, "source": next(iter(cur_filas.values()))["fuente"], "current": True})
        norms, mults = [], []
        for m, c in zip(MONTHS, cur_cells):
            r = cur_filas[date(TEMPORADA_ACTUAL if m >= 9 else TEMPORADA_ACTUAL + 1, m, 1)]
            if not hay_normal:
                norms.append({"mm": None, "years": 0})
            else:
                norms.append({"few_years": bool(r["pocos_anios"]), "mm": _f(r["normal_mes_mm"]), "years": _i(r["anios_normal"]),
                              "window_to": None, "first": _i(r["anio_normal_desde"]), "last": _i(r["anio_normal_hasta"])})
            if r["multiplo"] is not None:
                mults.append({"x": _f(r["multiplo"]), "normal_same": _f(r["normal_ventana_mm"]), "years": _i(r["anios_normal"]),
                              "few_years": bool(r["pocos_anios"]), "window_to": c.get("partial_to")})
            elif c is None:
                mults.append(None)  # mes futuro
            else:
                mults.append({"x": None, "reason": r["motivo_sin_multiplo"]})
        # serie diaria de la temporada: [fecha, mm, acumulado del mes, normal acumulada, futuro, 1997-98 acumulado]
        got = {k: _f(v["mm"]) for k, v in dia_por[(serie, "actual")].items()}
        h97 = {k: _f(v["mm"]) for k, v in dia_por[(serie, "historico")].items()}
        f97 = mes_por[(serie, _etiqueta(1997))]
        ok97 = {}

        def c97(d0: date):
            y = 1997 if d0.month >= 9 else 1998
            if (y, d0.month) not in ok97:
                fila = f97.get(date(y, d0.month, 1))
                ok97[(y, d0.month)] = hay_hist and fila is not None and fila["cobertura_pct"] is not None \
                    and float(fila["cobertura_pct"]) >= MIN_COMPLETE
            if not ok97[(y, d0.month)]:
                return None
            try:
                d1 = date(y, d0.month, d0.day)
            except ValueError:
                return None
            return round(sum(h97.get(date(y, d0.month, i)) or 0.0 for i in range(1, d1.day + 1)), 1)

        nds = nd_por[serie]
        daily, acc, d = [], 0.0, date(TEMPORADA_ACTUAL, 9, 1)
        while d <= today:
            acc = 0.0 if d.day == 1 else acc
            v = got.get(d)
            acc += v or 0.0
            daily.append([d.isoformat(), v, round(acc, 1), nds.get(d) if hay_normal else None, 0, c97(d)])
            d += timedelta(days=1)
        while d.month == today.month:  # resto del mes en curso: solo la normal acumulada
            daily.append([d.isoformat(), None, None, nds.get(d) if hay_normal else None, 1, c97(d)])
            d += timedelta(days=1)
        etiqueta = e["normal_descripcion"]
        blocks.append({"last_data": str(e["ultimo_dato"])[:10] if e["ultimo_dato"] is not None else None,
                       "station": serie, "country": e["pais"], "network": e["red"],
                       "rows": rows, "daily": daily, "normal": norms, "multiple": mults, "note": e["nota"] or "",
                       "normal_label": None if etiqueta == NORMAL_MISMA_ESTACION else etiqueta,
                       "normal_far": bool(e["normal_lejana"]), "normal_own": e["normal_fuente"] == FUENTE_NORMAL_PROPIA})
    generated = generated or datetime.now()
    return {"generated": generated.strftime("%Y-%m-%dT%H:%M"), "today": today.isoformat(), "months": MONTH_LBL,
            "min_complete": MIN_COMPLETE, "normal_period": f"{NORMAL_PERIOD[0]}-{NORMAL_PERIOD[1]}",
            "blocks": blocks, "reportes": reportes or []}
