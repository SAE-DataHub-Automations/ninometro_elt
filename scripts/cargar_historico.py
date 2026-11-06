"""Carga única del histórico a datasae (clima_lluvia_historico_diario) desde la base del tablero (rain_monitor.duckdb).

  python scripts/cargar_historico.py RUTA/rain_monitor.duckdb            -> agrega lo que falta
  python scripts/cargar_historico.py RUTA/rain_monitor.duckdb --ensayo   -> igual, pero deshace al final

Solo sube las estaciones que usan las series de config.yml y los días anteriores al 1-sep de la temporada en curso
(la temporada en curso vive en clima_lluvia_diario). No borra ni cambia filas existentes: solo agrega las que faltan,
así que se puede volver a correr sin duplicar (p. ej. si se agrega una serie nueva).
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pandas as pd
from psycopg2.extras import execute_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ninometro import config  # noqa: E402
from ninometro.db import get_engine  # noqa: E402
from ninometro.estado import pares_historico  # noqa: E402


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    ensayo = "--ensayo" in sys.argv
    if len(args) != 1:
        print(__doc__)
        return 1
    hasta = config.inicio_temporada(config.hoy())
    pares = pares_historico()
    src = duckdb.connect(args[0], read_only=True)
    src.execute("create temp table _p (source text, station_id text)")
    src.executemany("insert into _p values (?, ?)", pares)
    df = src.execute("select d.date, d.source, d.station_id, d.precipitation_mm, d.quality_flag "
                     "from precipitation_daily d join _p using (source, station_id) where d.date < ? order by 2, 3, 1",
                     [hasta]).df()
    src.close()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    print(f"en la base del tablero: {len(df)} filas antes del {hasta}")
    for (s, i), g in df.groupby(["source", "station_id"]):
        print(f"  {s:18s} {i:8s} {g.date.min()} a {g.date.max()}  {len(g):>6} días")
    faltan = set(pares) - set(zip(df.source, df.station_id))
    if faltan:
        print("  sin histórico en la base (normal: series actuales recientes):", sorted(faltan))

    t = config.TABLA_HISTORICO
    cx = get_engine().raw_connection()
    try:
        cur = cx.cursor()
        cur.execute(f"select fuente, estacion_id, periodo from {t}")
        ya = set(cur.fetchall())
        nuevas = [(r.date, r.source, r.station_id, None if pd.isna(r.precipitation_mm) else float(r.precipitation_mm),
                   r.quality_flag) for r in df.itertuples() if (r.source, r.station_id, r.date) not in ya]
        if nuevas:
            execute_values(cur, f"insert into {t} (periodo, fuente, estacion_id, mm_bruto, marca_calidad) values %s",
                           nuevas, page_size=5000)
        cur.execute(f"select count(*) from {t}")
        total = cur.fetchone()[0]
        cur.execute("update meta_tablas set fecha_ultima_actualizacion = current_date where nombre_tabla = %s", (t,))
        if ensayo:
            cx.rollback()
            print(f"ENSAYO: se habrían agregado {len(nuevas)} filas ({len(ya)} ya estaban); el SQL no cambió")
        else:
            cx.commit()
            print(f"{t}: {len(nuevas)} filas agregadas, {len(ya)} ya estaban; total {total}")
    except Exception:
        cx.rollback()
        raise
    finally:
        cx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
