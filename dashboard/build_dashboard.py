"""Genera output/index.html (página estática, datos incrustados) leyendo el SQL de datasae.

  python -m dashboard.build_dashboard

Origen: copia de rain-monitor/dashboard/build_dashboard.py (versión del 2026-12-04, monitor-sae-fen). Cambios:
- Los datos salen del SQL (clima_lluvia_historico_diario + clima_lluvia_diario de la temporada), armados en memoria
  con ninometro.estado, igual que el ETL; ya no hace falta la base rain_monitor.duckdb.
- Series, coordenadas y reglas de cálculo se comparten con el ETL (config.yml y ninometro/calculo.py).
- "Hoy" es la fecha de Lima (en Vercel el reloj está en UTC).

Lo corre Vercel en cada despliegue: la variable de entorno DATABASE_URL apunta a datasae (de preferencia un
usuario de solo lectura). El ETL de la laptop dispara el despliegue al terminar (deploy hook).
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from ninometro import calculo as N
from ninometro import config, estado, reportes
from ninometro.db import get_engine

ROOT = Path(__file__).resolve().parents[1]
# 2026-12-04 (decisión de la usuaria): la vista "Monitoreo de medios" sale del sitio; los posts siguen en
# reportes_diarios/. Con False no se muestra la pestaña ni se incrustan los posts en la página.
MOSTRAR_MONITOREO = False


def build(today: date | None = None) -> Path:
    today = today or config.hoy()
    con = estado.armar(get_engine(), today, [])  # histórico + temporada en curso, desde el SQL
    N.reiniciar()
    blocks = [dict(b) for b in config.SERIES]
    for b in blocks:
        if b["network"] == "aeropuerto" and b.get("hist_source") == "noaa_ghcnd":
            w = b["cur_id"]
            b["own_normal_parts"] = [("noaa_ghcnd", w, 1981, 2000), ("ogimet_synop", w, 2001, 2025)]
            b["own_normal_label"] = "del mismo aeropuerto: NOAA GHCN-Daily 1991-2000 + partes SYNOP (Ogimet) 2001-2020"
    for b in blocks:
        sid = b.pop("normal_id", None)
        if not sid:
            continue
        name, lat, lon = con.execute("select station_name, latitude, longitude from stations "
                                     "where source='senamhi_historico' and station_id=?", [sid]).fetchone()
        d = round(N.km(config.AIRPORT_XY[b["cur_id"]], (lat, lon)), 1)
        far = d > config.MAX_NORMAL_KM
        b.update(normal_source="senamhi_historico", normal_id=sid, normal_far=far,
                 normal_label=f"SENAMHI {name.title()} ({sid}), a {f'{d:.1f}'.replace('.', ',')} km del aeropuerto · otra fuente y otra estación")
        if far:
            # decisión del usuario 2026-10-28: se usa igual, marcada con asterisco
            b["note"] = (b.get("note", "") + f" ** Normal de {name.title()}, a {d:.0f} km del aeropuerto (más de "
                         f"{config.MAX_NORMAL_KM} km): podría no representar el clima de {b['name']}; normal y múltiplo, referenciales.").strip()
    data = {"generated": datetime.now(config.LIMA).strftime("%Y-%m-%dT%H:%M"), "today": today.isoformat(),
            "months": N.MONTH_LBL, "min_complete": N.MIN_COMPLETE,
            "normal_period": "1991-2020", "blocks": [N.tidy(N.block(con, b, today)) for b in blocks],
            "reportes": reportes.load(ROOT / "reportes_diarios") if MOSTRAR_MONITOREO else []}
    con.close()
    html = (ROOT / "dashboard" / "templates" / "ninometro.html").read_text(encoding="utf-8")
    if not MOSTRAR_MONITOREO:
        html = html.replace('<button data-net="reporte" aria-pressed="false">Monitoreo de medios</button>', "")
    out = ROOT / "output" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False, default=str)), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build())
