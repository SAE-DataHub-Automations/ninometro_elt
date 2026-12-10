"""Verifica que el tablero dinámico (dashboard/tablas.py, lo que sirve /api/datos) sea idéntico al recalculado.

  python scripts/verificar_tablero.py                 -> tablas calculadas en memoria (no lee las tablas del SQL)
  python scripts/verificar_tablero.py --sql           -> tablas tal como están hoy en datasae
  python scripts/verificar_tablero.py --fecha 2026-12-07

Referencia: dashboard.build_dashboard (recalcula todo desde clima_lluvia_historico_diario + temporada).
Sale con 1 si hay diferencias.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard import tablas  # noqa: E402
from dashboard.build_dashboard import datos  # noqa: E402
from ninometro import config, estado, export  # noqa: E402
from ninometro.db import get_engine  # noqa: E402

COLS = {"est": "clima_lluvia_ninometro_estaciones", "mes": "clima_lluvia_ninometro_mes",
        "nd": "clima_lluvia_normal_diario", "dia": "clima_lluvia_diario"}


def _registros(df: pd.DataFrame) -> list[dict]:
    return [{k: (None if (isinstance(v, float) and v != v) or v is pd.NaT else (v.item() if hasattr(v, "item") else v))
             for k, v in r.items()} for r in df.to_dict("records")]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sql", action="store_true")
    ap.add_argument("--fecha")
    a = ap.parse_args()
    hoy = date.fromisoformat(a.fecha) if a.fecha else config.hoy()
    eng = get_engine()
    ref = datos(hoy)
    from api.datos import leer
    sql = leer(lambda: eng.raw_connection())  # la marca D siempre sale del histórico en el SQL
    if a.sql:
        t = sql
    else:
        con = estado.armar(eng, hoy, [])
        ex = export.build(con, hoy)
        con.close()
        t = {k: _registros(ex[v].reset_index(drop=True).assign(id=range(len(ex[v])))) for k, v in COLS.items()}
        t["d"] = sql["d"]
    nuevo = tablas.armar(t["est"], t["mes"], t["nd"], t["dia"], t["d"], today=hoy)
    dif = 0
    for k in ref:
        if k in ("generated", "blocks"):
            continue
        if ref[k] != nuevo[k]:
            dif += 1
            print(f"{k}: recalculado={ref[k]} | tablas={nuevo[k]}")
    if len(ref["blocks"]) != len(nuevo["blocks"]):
        print("cantidad de series distinta", len(ref["blocks"]), len(nuevo["blocks"]))
        return 1
    for a_, b_ in zip(ref["blocks"], nuevo["blocks"]):
        for k in sorted(set(a_) | set(b_)):
            if a_.get(k) != b_.get(k):
                dif += 1
                if k in ("daily", "rows", "normal", "multiple"):
                    x, y = a_.get(k), b_.get(k)
                    if k == "rows":
                        x = [c for r in x for c in r["cells"]] + [r["source"] for r in x]
                        y = [c for r in y for c in r["cells"]] + [r["source"] for r in y]
                    ds = [(i, p, q) for i, (p, q) in enumerate(zip(x, y)) if p != q]
                    print(f"{a_['station']}.{k}: {len(ds)} distintos (largos {len(x)}/{len(y)}), ej: {ds[:2]}")
                else:
                    print(f"{a_['station']}.{k}: recalculado={a_.get(k)!r} | tablas={b_.get(k)!r}")
    print(f"{len(ref['blocks'])} series, fecha {hoy}, origen {'SQL' if a.sql else 'memoria'}: "
          + ("IDÉNTICO" if not dif else f"{dif} diferencias"))
    return 1 if dif else 0


if __name__ == "__main__":
    sys.exit(main())
