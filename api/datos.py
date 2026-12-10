"""Función de Vercel: GET /api/datos -> JSON del tablero, leído de las tablas que calcula el ETL en datasae.

No recalcula nada: copia valores (dashboard/tablas.py). Solo depende de psycopg2 (requirements.txt de la raíz).
Variable de entorno en Vercel: DATABASE_URL (postgresql://usuario:clave@host:5432/datasae), de preferencia de un
usuario de solo lectura sobre clima_lluvia_*. La respuesta queda en la caché de Vercel CACHE_SEGUNDOS: el SQL se
consulta como mucho una vez por ese lapso, no en cada visita.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dashboard import ajustes, tablas  # noqa: E402
from ninometro.reglas import TEMPORADA_ACTUAL  # noqa: E402

LIMA = timezone(timedelta(hours=-5))  # Perú no tiene horario de verano (evita depender de tzdata en Vercel)
DESDE = f"{TEMPORADA_ACTUAL}-09-01"
CONSULTAS = {
    "est": "select * from clima_lluvia_ninometro_estaciones order by id",
    "mes": "select estacion_ninometro, campania, periodo, mm, dias_con_dato, dias_ventana, cobertura_pct, hasta_dia, "
           "fuente, normal_mes_mm, normal_ventana_mm, anios_normal, pocos_anios, multiplo, motivo_sin_multiplo, "
           "anio_normal_desde, anio_normal_hasta from clima_lluvia_ninometro_mes",
    "nd": "select estacion_ninometro, periodo, normal_acum_mm from clima_lluvia_normal_diario where periodo >= %s",
    "dia": "select estacion_ninometro, periodo, fuente, estacion_id, rol, mm, excluido_qc, a_revisar from clima_lluvia_diario",
    # días con flag D de NOAA (marca de calidad del histórico): solo se cuentan para el tooltip de 1982-83 y 1997-98
    "d": "select fuente, estacion_id, periodo from clima_lluvia_historico_diario where marca_calidad like '%%;D%%'",
}


def _conectar():
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("falta la variable de entorno DATABASE_URL")
    url = url.replace("postgresql+psycopg2://", "postgresql://", 1)
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    try:
        return psycopg2.connect(url, connect_timeout=10)
    except psycopg2.OperationalError:  # cortes breves de red hacia RDS: un reintento
        return psycopg2.connect(url, connect_timeout=10)


def leer(conectar=_conectar) -> dict[str, list[dict]]:
    cx = conectar()
    try:
        cur = cx.cursor()
        out = {}
        for k, q in CONSULTAS.items():
            cur.execute(q, [DESDE] if k == "nd" else None)
            cols = [c[0] for c in cur.description]
            out[k] = [dict(zip(cols, r)) for r in cur.fetchall()]
        return out
    finally:
        cx.rollback()
        cx.close()


def armar_json() -> dict:
    t = leer()
    ahora = datetime.now(LIMA)
    reps = []
    if ajustes.MOSTRAR_MONITOREO:
        from ninometro import reportes
        reps = reportes.load(ROOT / "reportes_diarios")
    return tablas.armar(t["est"], t["mes"], t["nd"], t["dia"], t["d"], today=tablas.dia_de_corte(t["mes"], ahora.date()),
                        generated=ahora.replace(tzinfo=None), reportes=reps)


class handler(BaseHTTPRequestHandler):  # nombre que espera Vercel
    def do_GET(self):
        try:
            body, status = json.dumps(armar_json(), ensure_ascii=False, default=str).encode("utf-8"), 200
            cache = f"public, max-age=0, s-maxage={ajustes.CACHE_SEGUNDOS}, stale-while-revalidate=86400"
        except Exception as e:  # sin detalles de conexión en la respuesta
            sys.stderr.write(f"api/datos: {type(e).__name__}: {e}\n")
            body, status, cache = json.dumps({"error": "No se pudieron leer los datos"}).encode(), 500, "no-store"
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)
