"""Ver el tablero en local, igual que en Vercel: http://localhost:8765

  python scripts/servir_local.py          (Ctrl+C para detenerlo)

Genera output/index.html (dashboard/pagina.py) y sirve esa carpeta; /api/datos y /api/monitor los responde api/ leyendo
datasae con el DATABASE_URL del .env. Sin caché: cada recarga consulta el SQL (solo lectura).
"""
from __future__ import annotations

import os
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
from api.datos import handler as api  # noqa: E402
from api.monitor import handler as api_monitor  # noqa: E402
from dashboard.pagina import generar  # noqa: E402

PUERTO = int(os.getenv("PUERTO", "8765"))


class Local(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/datos"):
            return api.do_GET(self)
        if self.path.startswith("/api/monitor"):
            return api_monitor.do_GET(self)
        return super().do_GET()


if __name__ == "__main__":
    generar()
    url = f"http://localhost:{PUERTO}"
    print(f"Tablero en {url} (Ctrl+C para detener)")
    if "--sin-navegador" not in sys.argv:
        webbrowser.open(url)
    ThreadingHTTPServer(("127.0.0.1", PUERTO), partial(Local, directory=str(ROOT / "output"))).serve_forever()
