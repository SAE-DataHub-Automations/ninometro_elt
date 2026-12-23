"""LLENA: las 5 tablas diarias, llamando a un script por tabla (cada script se llama como su tabla).

Corre todas las descargas del SAE | Monitor El Niño. Devuelve código 1 si alguna falla (para la alerta por correo).

Se corre una vez al día en una PC de la oficina en Perú; generar_monitor.py --descargar ya lo llama.
Cuenta como falla que un script dé error o que no traiga ninguna fila. Si uno falla, los demás siguen.
Las lluvias no se bajan aquí: ya están en la parte de arriba del dashboard, con su propia corrida. La procedencia del SISAP va aparte, una vez al mes
(sisap_procedencia_mes.py).
Uso:  python actualizar_todo.py            todas
      python actualizar_todo.py camas_dengue_diresa_diario vias_emergencias_diario   solo esas
"""
from __future__ import annotations

import sys
import traceback

from comun import LOG

import camas_dengue_diresa_diario
import dengue_sala_cdc_semanal
import pescado_mayorista_diario
import sisap_mayorista_diario
import vias_emergencias_diario

TAREAS = {"camas_dengue_diresa_diario": camas_dengue_diresa_diario.main, "pescado_mayorista_diario": pescado_mayorista_diario.main, "sisap_mayorista_diario": sisap_mayorista_diario.main,
          "vias_emergencias_diario": vias_emergencias_diario.main, "dengue_sala_cdc_semanal": dengue_sala_cdc_semanal.main}


def correr(nombres: list[str] | None = None) -> list[str]:
    """Corre las descargas pedidas (por defecto, todas) y devuelve la lista de las que fallaron, con el motivo."""
    fallas = []
    for nombre in nombres or list(TAREAS):
        try:
            LOG.info("== %s", nombre)
            if not TAREAS[nombre]():
                raise RuntimeError("la fuente no devolvió ninguna fila")
        except Exception as e:
            LOG.error("%s falló:\n%s", nombre, traceback.format_exc())
            fallas.append(f"{nombre}: {type(e).__name__}: {(str(e).splitlines() or [''])[0][:200]}")
    return fallas


def main(nombres: list[str] | None = None) -> int:
    fallas = correr(nombres)
    if fallas:
        LOG.error("Fallaron %d descargas:\n  %s", len(fallas), "\n  ".join(fallas))
        return 1
    LOG.info("Todo bien")
    return 0


if __name__ == "__main__":
    pedidos = [x for x in sys.argv[1:] if x != "todo"]
    malos = [x for x in pedidos if x not in TAREAS]
    if malos:
        sys.exit(f"No existe {malos}. Opciones: {', '.join(TAREAS)}")
    sys.exit(main(pedidos or None))
