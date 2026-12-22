"""Función de Vercel: GET /api/monitor -> cifras del Monitor El Niño (última fila de monitor_el_nino_resultados_diario).

En el repositorio va como api/monitor.py. Sigue a api/datos.py: solo psycopg2, variable DATABASE_URL (cuenta de solo
lectura) y la respuesta queda una hora en la caché de Vercel. No calcula ni muestra la columna `problemas`.
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler

CACHE_SEGUNDOS = 3600
CONSULTA = "select resultados from monitor_el_nino_resultados_diario order by fecha_corte desc, id desc limit 1"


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
    except psycopg2.OperationalError:  # cortes breves de red: un reintento
        return psycopg2.connect(url, connect_timeout=10)


def leer() -> str:
    cx = _conectar()
    try:
        cur = cx.cursor()
        cur.execute(CONSULTA)
        fila = cur.fetchone()
    finally:
        cx.close()
    if not fila:
        raise RuntimeError("monitor_el_nino_resultados_diario está vacía")
    return fila[0]


class handler(BaseHTTPRequestHandler):  # nombre que espera Vercel
    def do_GET(self):
        try:
            body, status = leer().encode("utf-8"), 200
            cache = f"public, max-age=0, s-maxage={CACHE_SEGUNDOS}, stale-while-revalidate=86400"
        except Exception as e:  # sin detalles de conexión en la respuesta
            sys.stderr.write(f"api/monitor: {type(e).__name__}: {e}\n")
            body, status, cache = json.dumps({"error": "No se pudieron leer los datos"}).encode(), 500, "no-store"
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)
