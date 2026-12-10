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
from ninometro import config, estado, reportes, series
from ninometro.db import get_engine

ROOT = Path(__file__).resolve().parents[1]
from dashboard.ajustes import MOSTRAR_MONITOREO  # noqa: E402


def datos(today: date | None = None) -> dict:
    """JSON del tablero recalculado desde el histórico (referencia para verificar dashboard/tablas.py)."""
    today = today or config.hoy()
    con = estado.armar(get_engine(), today, [])  # histórico + temporada en curso, desde el SQL
    N.reiniciar()
    blocks = series.preparar(con)
    data = {"generated": datetime.now(config.LIMA).strftime("%Y-%m-%dT%H:%M"), "today": today.isoformat(),
            "months": N.MONTH_LBL, "min_complete": N.MIN_COMPLETE,
            "normal_period": "1991-2020", "blocks": [N.tidy(N.block(con, b, today)) for b in blocks],
            "reportes": reportes.load(ROOT / "reportes_diarios") if MOSTRAR_MONITOREO else []}
    con.close()
    return data


def build(today: date | None = None) -> Path:
    data = datos(today)
    html = (ROOT / "dashboard" / "templates" / "ninometro.html").read_text(encoding="utf-8")
    if not MOSTRAR_MONITOREO:
        html = html.replace('<button data-net="reporte" aria-pressed="false">Monitoreo de medios</button>', "")
    out = ROOT / "output" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False, default=str)), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(build())
