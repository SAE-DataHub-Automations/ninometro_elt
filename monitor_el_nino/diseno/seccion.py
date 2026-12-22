"""NO LLENA NADA: pone la sección del Monitor (monitor.html y su mapa) dentro de la página del dashboard.

Lo usan vista_previa.py (con las cifras incluidas) y, en el repositorio, dashboard/pagina.py (sin cifras: la página las pide
a /api/monitor). Solo biblioteca estándar, porque es el paso de armado de Vercel.
"""
from __future__ import annotations

import json
from pathlib import Path

AQUI = Path(__file__).resolve().parent
LUGAR = '</section>\n<section id="reporte"'   # fin de "Resumen", justo después de "Veces la normal"


def js(o) -> str:
    return json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def insertar(pagina: str, M: dict | None = None) -> str:
    t = (AQUI / "monitor.html").read_text(encoding="utf-8")
    mapa = json.loads((AQUI / "mapa_departamentos.json").read_text(encoding="utf-8"))
    for marca, o in (("/*__MAPA__*/null", mapa), ("/*__MONITOR__*/null", M)):
        if t.count(marca) != 1:
            raise SystemExit(f"monitor.html cambió: no se encontró {marca}")
        if o is not None:
            t = t.replace(marca, js(o))
    if pagina.count(LUGAR) != 1:
        raise SystemExit("La página cambió: no se encontró el final de Resumen")
    return pagina.replace(LUGAR, t + "\n" + LUGAR)
