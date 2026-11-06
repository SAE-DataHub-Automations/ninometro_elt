"""Arma en memoria la base de lluvia diaria que usan las reglas de cálculo. El contenedor no guarda estado entre corridas.

Se combinan tres capas; si un día aparece en varias, gana la más reciente:
1. Histórico fijo en datasae (clima_lluvia_historico_diario): SENAMHI histórico, NOAA GHCN-Daily, Ogimet 2001-2025...
2. Temporada en curso ya cargada en datasae (clima_lluvia_diario, lluvia bruta, rol "actual").
   El monitor de SENAMHI solo publica 15 días, así que lo acumulado vive en el SQL.
3. Descarga del día: monitor de SENAMHI (15 días) y Ogimet (ventana configurable).
"""
from __future__ import annotations

from datetime import date

import duckdb
import pandas as pd
from sqlalchemy import text

from . import config
from .logger import get_logger

log = get_logger("ninometro.estado")

SCHEMA = """
CREATE TABLE stations (
  source TEXT, station_id TEXT, station_name TEXT, station_type TEXT,
  department TEXT, province TEXT, district TEXT, basin TEXT,
  latitude DOUBLE, longitude DOUBLE, altitude DOUBLE,
  PRIMARY KEY (source, station_id));
CREATE TABLE precipitation_daily (
  source TEXT, station_id TEXT, date DATE, precipitation_mm DOUBLE, quality_flag TEXT, source_url TEXT,
  PRIMARY KEY (source, station_id, date));
"""


def pares_historico() -> list[tuple[str, str]]:
    """(fuente, estación) que necesita el cálculo: serie histórica, actual, normal y tramos de la normal propia."""
    out = set()
    for s in config.SERIES:
        out.add((s["cur_source"], s["cur_id"]))
        if s.get("hist_source"):
            out.add((s["hist_source"], s["hist_id"]))
        if s.get("normal_id"):
            out.add(("senamhi_historico", s["normal_id"]))
        if s["network"] == "aeropuerto" and s.get("hist_source") == "noaa_ghcnd":
            out |= {("noaa_ghcnd", s["cur_id"]), ("ogimet_synop", s["cur_id"])}
    return sorted(out)


def _upsert(con, table: str, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    cols = [c[0] for c in con.execute(f"DESCRIBE {table}").fetchall()]
    df = df.reindex(columns=cols).drop_duplicates(cols[:3] if table == "precipitation_daily" else cols[:2], keep="last")
    con.register("_tmp", df)
    con.execute(f"INSERT OR REPLACE INTO {table} SELECT {', '.join(cols)} FROM _tmp")
    con.unregister("_tmp")
    return len(df)


def _fechas_y_mm(df: pd.DataFrame) -> pd.DataFrame:
    df["precipitation_mm"] = pd.to_numeric(df["precipitation_mm"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def leer_historico(cx) -> pd.DataFrame:
    q = text(f"select fuente as source, estacion_id as station_id, periodo as date, mm_bruto as precipitation_mm, "
             f"marca_calidad as quality_flag from {config.TABLA_HISTORICO}")
    df = _fechas_y_mm(pd.read_sql(q, cx))
    pedidos = set(pares_historico())
    return df[[k in pedidos for k in zip(df.source, df.station_id)]]


def leer_temporada(cx, desde: date) -> pd.DataFrame:
    q = text("select fuente as source, estacion_id as station_id, periodo as date, mm_bruto as precipitation_mm "
             "from clima_lluvia_diario where rol = 'actual' and periodo >= :desde")
    df = _fechas_y_mm(pd.read_sql(q, cx, params={"desde": desde}))
    df["quality_flag"] = "desde_datasae"
    return df


def leer_estaciones(cx) -> pd.DataFrame:
    """Estaciones SENAMHI ya publicadas en datasae + las de la normal declaradas en config.yml (si faltan)."""
    q = text("select fuente as source, estacion_id as station_id, nombre as station_name, tipo as station_type, "
             "departamento as department, provincia as province, distrito as district, cuenca as basin, "
             "lat as latitude, lon as longitude, altitud_m as altitude from clima_lluvia_estaciones "
             "where fuente in ('senamhi_historico', 'senamhi_monitor')")
    sql = pd.read_sql(q, cx)
    cfg = pd.DataFrame([{"source": "senamhi_historico", "station_id": k, "station_name": v["nombre"], "station_type": "historico",
                         "department": v.get("departamento"), "latitude": v["lat"], "longitude": v["lon"]}
                        for k, v in config.ESTACIONES_NORMAL.items()])
    return pd.concat([sql, cfg]).drop_duplicates(["source", "station_id"], keep="first")


def armar(engine, hoy: date, frescos: list[dict]) -> duckdb.DuckDBPyConnection:
    with engine.connect() as cx:
        hist = leer_historico(cx)
        temp = leer_temporada(cx, config.inicio_temporada(hoy))
        est = leer_estaciones(cx)
    if hist.empty:
        raise RuntimeError(f"{config.TABLA_HISTORICO} está vacía: cargarla con scripts/cargar_historico.py (ver README)")
    faltan = set(pares_historico()) - set(zip(hist.source, hist.station_id)) - set(zip(temp.source, temp.station_id))
    if faltan:
        log.warning("sin histórico para: %s", sorted(faltan))
    con = duckdb.connect()
    con.execute(SCHEMA)
    _upsert(con, "stations", est)
    n = [_upsert(con, "precipitation_daily", d) for d in (hist, temp, pd.DataFrame(frescos))]
    log.info("base en memoria: %d filas de histórico, %d de la temporada en datasae, %d descargadas hoy", *n)
    return con
