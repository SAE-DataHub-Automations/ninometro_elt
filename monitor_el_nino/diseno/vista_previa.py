"""LLENA: 05. Borradores\\Dashboard Monitor El Niño (vista previa).html.

Vista previa del dashboard: la página publicada del Niñómetro con el Monitor debajo de "Veces la normal".

No publica nada: baja una copia de la página y sus datos, le agrega la sección y la deja en 05. Borradores\\.
Uso: python vista_previa.py [salida.html]      (usa data\\monitor.json, que deja generar_monitor.py)
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

from seccion import insertar, js

AQUI = Path(__file__).resolve().parent
DATA = AQUI.parent / "data"
SITIO = "https://monitor-sae-fen-sigma.vercel.app"
BORRADORES = AQUI.parents[1] / "05. Borradores"   # en el repositorio no existe: ahí queda en data\\
SALIDA = (BORRADORES if BORRADORES.exists() else DATA) / "Dashboard Monitor El Niño (vista previa).html"


def bajar(ruta: str) -> str:
    q = urllib.request.Request(SITIO + ruta, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(q, timeout=60).read().decode("utf-8")


def main(salida: Path = SALIDA) -> Path:
    M = json.loads((DATA / "monitor.json").read_text(encoding="utf-8"))
    t = bajar("/")
    a = 'const r = await fetch("/api/datos");\nif (!r.ok) throw new Error("HTTP " + r.status);\nconst D = await r.json();'
    if t.count(a) != 1:
        raise SystemExit("La página del Niñómetro cambió: no se encontró dónde carga sus datos")
    # nombre de la página: sin "FEN", que el público no conoce. En el repositorio se cambia en la plantilla.
    for x, y in (("<title>SAE | Monitor FEN</title>", "<title>Monitor El Niño - SAE</title>"), ("<h1>Monitor SAE-FEN</h1>", "<h1>Monitor El Niño - SAE</h1>")):
        if x not in t and y not in t:
            raise SystemExit(f"No se encontró el título de la página: {x}")
        t = t.replace(x, y)
    t = insertar(t.replace(a, "const D = " + js(json.loads(bajar("/api/datos"))) + ";"), M)
    salida.write_text(t, encoding="utf-8")
    print("listo:", salida, len(t) // 1024, "KB")
    return salida


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SALIDA)
