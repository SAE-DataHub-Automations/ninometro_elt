"""Arma las 5 tablas clima_lluvia_* con las mismas reglas que el tablero (copia de rain-monitor/src/export_sql.build).

Alcance acordado con la usuaria (2026-11-02): lluvia diaria solo para las series del Niñómetro, en las temporadas
1982-83, 1997-98 y la temporada en curso.
"""
from __future__ import annotations

import calendar
from datetime import date

import pandas as pd

from . import calculo as N
from . import config


def _series(con) -> list[dict]:
    blocks = [dict(b) for b in config.SERIES]
    for b in blocks:
        if b["network"] == "aeropuerto" and b.get("hist_source") == "noaa_ghcnd":
            w = b["cur_id"]
            b["own_normal_parts"] = [("noaa_ghcnd", w, 1981, 2000), ("ogimet_synop", w, 2001, 2025)]
            b["own_normal_label"] = "del mismo aeropuerto: NOAA GHCN-Daily 1991-2000 + partes SYNOP (Ogimet) 2001-2020"
        sid = b.pop("normal_id", None)
        if sid:
            name, lat, lon = con.execute("select station_name, latitude, longitude from stations "
                                         "where source='senamhi_historico' and station_id=?", [sid]).fetchone()
            d = round(N.km(config.AIRPORT_XY[b["cur_id"]], (lat, lon)), 1)
            b.update(normal_source="senamhi_historico", normal_id=sid, normal_far=d > config.MAX_NORMAL_KM,
                     normal_label=f"SENAMHI {name.title()} ({sid}), a {d} km")
    return blocks


def _normal_df(con, b):
    hist = N.load(con, b["hist_source"], b["hist_id"]) if b.get("hist_source") else None
    ndf = N.load(con, b["normal_source"], b["normal_id"]) if b.get("normal_source") else hist
    if b.get("own_normal_parts"):
        own = N.load_merged(con, b["own_normal_parts"])
        if all(N.normal(own, m)["mm"] is not None for m in N.MONTHS):
            ndf = own
    return ndf


def build(con, today: date) -> dict[str, pd.DataFrame]:
    N.reiniciar()  # cachés limpios: cada cálculo parte de la base en memoria que recibe
    y0 = config.inicio_temporada(today).year
    seasons = config.TEMPORADAS_HIST + [(y0, y0 + 1)]
    fic, men, nd, dia = [], [], [], []
    for b in _series(con):
        blk = N.tidy(N.block(con, b, today))
        own = blk["normal_own"]
        fic.append({"estacion_ninometro": b["name"], "pais": b.get("country", "Perú"),
                    "red": "senamhi" if b["cur_source"] == "senamhi_monitor" else b["network"],  # Chimbote: fuente SENAMHI
                    "hist_fuente": b.get("hist_source"), "hist_id": b.get("hist_id"),
                    "actual_fuente": b["cur_source"], "actual_id": b["cur_id"],
                    "normal_fuente": "noaa_ghcnd+ogimet_synop" if own else b.get("normal_source") or b.get("hist_source"),
                    "normal_id": b["cur_id"] if own else b.get("normal_id") or b.get("hist_id"),
                    "normal_descripcion": blk["normal_label"] or ("de la misma estación (cálculo propio)" if b.get("hist_source") else None),
                    "normal_lejana": bool(blk["normal_far"]),
                    "nota": N.tidy({**blk, "note": b.get("note", "")})["note"] or None, "ultimo_dato": blk["last_data"]})
        for r in blk["rows"]:
            ya = int(r["label"][:4])
            for i, (m, c) in enumerate(zip(N.MONTHS, r["cells"])):
                if c is None:
                    if not r.get("current"):
                        continue
                    c = {"mm": None, "days": None, "expected": None, "complete": None}  # mes futuro: solo la normal
                row = {"estacion_ninometro": b["name"], "campania": r["label"], "periodo": date(ya if m >= 9 else ya + 1, m, 1),
                       "mm": c["mm"], "dias_con_dato": c["days"], "dias_ventana": c["expected"],
                       "cobertura_pct": c["complete"], "hasta_dia": c.get("partial_to"), "fuente": r["source"]}
                if r.get("current"):
                    n, x = blk["normal"][i], blk["multiple"][i] or {}
                    nv = N.normal(_normal_df(con, b), m, c["partial_to"])["mm"] if c.get("partial_to") and n["mm"] is not None else n["mm"]
                    row.update(normal_mes_mm=n["mm"], normal_ventana_mm=nv, anios_normal=n["years"],
                               anio_normal_desde=n.get("first"), anio_normal_hasta=n.get("last"),
                               pocos_anios=bool(n.get("few_years", False)), multiplo=x.get("x"), motivo_sin_multiplo=x.get("reason"))
                men.append(row)
        # normal diaria con las fechas de la temporada en curso (el 29-feb se omite)
        ndf = _normal_df(con, b)
        if ndf is not None:
            for m in N.MONTHS:
                yy = y0 if m >= 9 else y0 + 1
                prev = 0.0
                for d in range(1, min(calendar.monthrange(yy, m)[1], 28 if m == 2 else 31) + 1):
                    n = N.normal(ndf, m, d)
                    if n["mm"] is None:
                        break
                    nd.append({"estacion_ninometro": b["name"], "periodo": date(yy, m, d), "normal_acum_mm": n["mm"],
                               "normal_dia_mm": round(n["mm"] - prev, 2), "anios": n["years"], "pocos_anios": bool(n["few_years"])})
                    prev = n["mm"]
        # lluvia diaria de las fuentes de la serie, solo en las temporadas que muestra el tablero
        for src, sid, rol in [(b.get("hist_source"), b.get("hist_id"), "historico"), (b["cur_source"], b["cur_id"], "actual")]:
            if not src:
                continue
            raw = con.execute("select date, precipitation_mm from precipitation_daily where source=? and station_id=?", [src, sid]).df()
            raw["date"] = pd.to_datetime(raw["date"]).dt.date
            q = raw.drop_duplicates("date").merge(N.load(con, src, sid)[["date", "precipitation_mm", "qc_excluded", "qc_review"]],
                                                   on="date", suffixes=("_bruto", ""))
            for a, z in seasons:
                s = q[(q.date >= date(a, 9, 1)) & (q.date <= min(date(z, 7, 31), today))]
                for r in s.itertuples():
                    dia.append({"estacion_ninometro": b["name"], "periodo": r.date, "fuente": src, "estacion_id": sid, "rol": rol,
                                "mm_bruto": r.precipitation_mm_bruto, "mm": r.precipitation_mm,
                                "excluido_qc": bool(r.qc_excluded), "a_revisar": bool(r.qc_review)})
    keys = {(f["hist_fuente"], f["hist_id"]) for f in fic} | {(f["actual_fuente"], f["actual_id"]) for f in fic} \
        | {("senamhi_historico", f["normal_id"]) for f in fic if f["normal_fuente"] == "senamhi_historico"}
    est = con.execute("select source fuente, station_id estacion_id, station_name nombre, station_type tipo, department departamento, "
                      "province provincia, district distrito, basin cuenca, latitude lat, longitude lon, altitude altitud_m from stations").df()
    est = est[[k in keys for k in zip(est.fuente, est.estacion_id)]]
    # los aeropuertos no están en la tabla de estaciones: se agregan con el nombre de la serie y las coordenadas configuradas
    air = [{"fuente": f, "estacion_id": i, "nombre": x["estacion_ninometro"], "tipo": "aeropuerto",
            "departamento": config.AIR_DEP.get(i), "lat": config.AIRPORT_XY.get(i, (None, None))[0],
            "lon": config.AIRPORT_XY.get(i, (None, None))[1]}
           for x in fic for f, i in [(x["hist_fuente"], x["hist_id"]), (x["actual_fuente"], x["actual_id"])]
           if f in ("noaa_ghcnd", "ogimet_synop")]
    est = pd.concat([est, pd.DataFrame(air)]).drop_duplicates(["fuente", "estacion_id"])
    return {"clima_lluvia_estaciones": est.reset_index(drop=True),
            "clima_lluvia_ninometro_estaciones": pd.DataFrame(fic),
            "clima_lluvia_ninometro_mes": pd.DataFrame(men),
            "clima_lluvia_normal_diario": pd.DataFrame(nd),
            "clima_lluvia_diario": pd.DataFrame(dia).drop_duplicates(["estacion_ninometro", "periodo", "fuente", "estacion_id"])}
