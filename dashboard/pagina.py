"""Genera output/index.html para Vercel: la plantilla del tablero, pero pidiendo los datos a /api/datos.

  python3 dashboard/pagina.py

Solo biblioteca estándar (es el paso de build de Vercel). La página no lleva datos: al abrirse los pide a la
función api/datos.py, que lee las tablas calculadas en datasae. dashboard/build_dashboard.py sigue sirviendo para
armar una versión con los datos incrustados (pruebas locales).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dashboard.ajustes import MOSTRAR_MONITOREO  # noqa: E402
from monitor_el_nino.diseno.seccion import insertar  # noqa: E402

INICIO = "const D = /*__DATA__*/null;"
FIN = 'render("resumen");\n</script>'
CARGA = ('(async () => {\n'
         'document.getElementById("sub").textContent = "Cargando datos…";\n'
         'const r = await fetch("/api/datos");\n'
         'if (!r.ok) throw new Error("HTTP " + r.status);\n'
         'const D = await r.json();\n')
CIERRE = ('render("resumen");\n'
          '})().catch(e => { document.getElementById("sub").textContent = '
          '"No se pudieron cargar los datos. Intente de nuevo en unos minutos."; console.error(e); });\n</script>')


def generar() -> Path:
    html = (ROOT / "dashboard" / "templates" / "ninometro.html").read_text(encoding="utf-8")
    if html.count(INICIO) != 1 or html.count(FIN) != 1:
        raise SystemExit("La plantilla cambió: no se encontró dónde insertar la carga de datos")
    html = html.replace(INICIO, CARGA).replace(FIN, CIERRE)
    if not MOSTRAR_MONITOREO:
        html = html.replace('<button data-net="reporte" aria-pressed="false">Monitoreo de medios</button>', "")
    html = insertar(html)  # "Otros indicadores", debajo de "Veces la normal"; pide sus cifras a /api/monitor
    out = ROOT / "output" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


if __name__ == "__main__":
    print(generar())
