"""Actualiza e inserta por llave en datasae, sin borrar (el rol datasae_prac no puede borrar).

- Las tablas con periodo solo se revisan desde el 1-sep de la temporada en curso; las temporadas 1982-83 y 1997-98
  no cambian. Las de referencia (estaciones) se revisan completas.
- Todo va en una sola transacción: si algo falla, no queda nada a medias.
- Las filas del SQL que ya no vienen en el export no se borran: se avisan para pedir su borrado a SAE DataHub.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
from psycopg2.extras import execute_values

from . import config
from .logger import get_logger

log = get_logger("ninometro.carga")


def _norm(v):
    """Valor comparable entre pandas y Postgres (Decimal, numpy, NaN)."""
    if v is None or (isinstance(v, float) and v != v):
        return None
    if isinstance(v, bool) or hasattr(v, "item") and isinstance(v.item(), bool):
        return bool(v)
    if isinstance(v, (int, float)) or hasattr(v, "item") or type(v).__name__ == "Decimal":
        return round(float(v), 6)
    if isinstance(v, date) or hasattr(v, "date") and callable(v.date):  # date, Timestamp o texto ISO (ultimo_dato)
        return str(v)[:10]
    return v


def cargar(engine, tablas: dict[str, pd.DataFrame], today: date, ensayo: bool = False, completo: bool = False) -> dict[str, dict]:
    """completo=True revisa también 1982-83 y 1997-98 (para cargar una columna o un texto nuevo una sola vez)."""
    desde = date(1900, 1, 1) if completo else config.inicio_temporada(today)
    resumen = {}
    cx = engine.raw_connection()
    try:
        cur = cx.cursor()
        for name, df in tablas.items():
            cur.execute("select column_name from information_schema.columns where table_name = %s", (name,))
            en_sql = {r[0] for r in cur.fetchall()}
            faltan = [c for c in df.columns if c not in en_sql]
            if faltan:  # p. ej. una columna nueva que todavía no se creó en datasae: se carga lo demás
                log.warning("%s: columnas que no existen en el SQL y no se cargan: %s", name, ", ".join(faltan))
                df = df.drop(columns=faltan)
            keys, cols = config.KEYS[name], list(df.columns)
            df = df.astype(object).where(df.notna(), None)  # tipos nativos: np.float64 rompe el INSERT
            con_periodo = "periodo" in cols
            if con_periodo:
                df = df[[p >= desde for p in df["periodo"]]]
            filtro = " where periodo >= %s" if con_periodo else ""
            args = [desde] if con_periodo else None
            cur.execute(f"select id, {', '.join(cols)} from {name}{filtro}", args)
            ki = [cols.index(k) for k in keys]
            sql = {tuple(_norm(r[1 + i]) for i in ki): (r[0], [_norm(x) for x in r[1:]]) for r in cur.fetchall()}
            nuevas, cambios, vistas = [], [], set()
            for r in df.itertuples(index=False):
                k = tuple(_norm(r[i]) for i in ki)
                vistas.add(k)
                if k not in sql:
                    nuevas.append(tuple(r))
                elif [_norm(x) for x in r] != sql[k][1]:
                    cambios.append(tuple(r) + (sql[k][0],))
            sets = ", ".join(f"{c} = %s" for c in cols)
            for r in cambios:
                cur.execute(f"update {name} set {sets} where id = %s", r)
            if nuevas:
                execute_values(cur, f"insert into {name} ({', '.join(cols)}) values %s", nuevas, page_size=2000)
            sobran = len(set(sql) - vistas)
            cur.execute(f"select count(*) from {name}{filtro}", args)
            n = cur.fetchone()[0]
            if n != len(df) + sobran:
                raise RuntimeError(f"{name}: {n} filas en SQL vs {len(df)} exportadas + {sobran} sobrantes")
            resumen[name] = {"actualizadas": len(cambios), "nuevas": len(nuevas),
                             "sin_cambio": len(df) - len(cambios) - len(nuevas), "sobrantes": sobran}
            log.info("%s: %d actualizadas, %d nuevas, %d sin cambio%s%s", name, len(cambios), len(nuevas),
                     len(df) - len(cambios) - len(nuevas), f" (desde {desde})" if con_periodo and not completo else (" (todas las temporadas)" if con_periodo else ""),
                     f"; AVISO: {sobran} filas en el SQL que ya no vienen en el export (pedir su borrado)" if sobran else "")
        cur.execute("update meta_tablas set fecha_ultima_actualizacion = current_date where nombre_tabla = any(%s)",
                    (list(tablas),))
        if ensayo:
            cx.rollback()
            log.info("ENSAYO: se deshizo la escritura, el SQL no cambió")
        else:
            cx.commit()
    except Exception:
        cx.rollback()
        raise
    finally:
        cx.close()
    return resumen
