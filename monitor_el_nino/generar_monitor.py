"""Corre todo el Monitor El Niño; es lo único que se programa.

  1. actualizacion\\actualizar_todo.py (con --descargar): baja las fuentes y llena las tablas del DataHub.
  2. actualizacion\\calcular_semana.py: calcula la semana -> data\\semana_actual.json
  3. actualizacion\\monitor_el_nino_resultados_diario.py: guarda las cifras del día en la tabla que lee el dashboard.
  4. diseno\\vista_previa.py: solo con --vista-previa o en modo CSV; página de prueba en 05. Borradores\\.

Avisos: si una descarga falla o una fuente está atrasada (MAX_ATRASO), las cifras se guardan igual y el programa termina con código 1
y la lista de problemas. Si la base no responde o falla el armado, se detiene y el dashboard sigue mostrando el último día bueno.

Antes de la primera corrida hay que cargar la historia (primera_carga.py); con --descargar, si falta, se detiene y lo dice.

Uso:  python generar_monitor.py [aaaa-mm-dd] [--descargar] [--vista-previa]
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
DATA = AQUI / "data"
sys.path[:0] = [str(AQUI / "actualizacion"), str(AQUI / "diseno")]

# días que puede tener el último dato de cada fuente antes de avisar (publican con distinto rezago)
MAX_ATRASO = {"vías (Provías), última descarga": 1, "camas UCI (Minsa)": 5,
              "precios (SISAP)": 3, "pescado (PRODUCE)": 5, "dengue (sala CDC), corte": 21}


def atrasos(S: dict, corte: dt.date) -> list[str]:
    """Fuentes cuyo último dato es más viejo de lo normal, aunque la descarga no haya dado error."""
    ult = {"vías (Provías), última descarga": S["vias"]["descarga"],
           "camas UCI (Minsa)": S["uci"]["fecha"], "precios (SISAP)": S["precios"]["sisap_hasta"],
           "pescado (PRODUCE)": S["precios"]["pescado_hasta"], "dengue (sala CDC), corte": S["dengue"]["corte"]}
    out = []
    for k, f in ult.items():
        n = (corte - dt.date.fromisoformat(f)).days
        if n > MAX_ATRASO[k]:
            out.append(f"{k}: último dato del {f}, hace {n} días (lo normal es hasta {MAX_ATRASO[k]})")
    return out


PROBLEMAS: list[str] = []   # descargas que fallaron y fuentes atrasadas; con alguno, el programa termina con código 1


def exigir_historia() -> None:
    """Sin la historia, las descargas dejarían solo los días recientes y las comparaciones saldrían mal."""
    if "1" in (os.environ.get("MONITOR_FEN_CSV"), os.environ.get("MONITOR_FEN_DRY")):
        return
    from comun import tablas_sin_historia
    if faltan := tablas_sin_historia():
        sys.exit("No se descargó nada: falta la historia de " + ", ".join(faltan)
                 + ".\nCorre primero: python monitor_el_nino/primera_carga.py")


def main(corte: dt.date, descargar=False, vista=False) -> None:
    if descargar:
        import actualizar_todo
        exigir_historia()
        PROBLEMAS.extend(f"descarga de {x}" for x in actualizar_todo.correr())
    import calcular_semana
    import monitor_el_nino_resultados_diario
    ruta = calcular_semana.main(corte, None)
    PROBLEMAS.extend(atrasos(json.loads(ruta.read_text(encoding="utf-8")), corte))
    ruta = ruta.replace(DATA / "semana_actual.json")   # nombre fijo: corre a diario y no debe acumular archivos
    monitor_el_nino_resultados_diario.main(ruta, corte, PROBLEMAS)
    if vista or os.environ.get("MONITOR_FEN_CSV") == "1":
        import vista_previa
        vista_previa.main()


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    main(dt.date.fromisoformat(a[0]) if a else dt.date.today(), "--descargar" in sys.argv, "--vista-previa" in sys.argv)
    if PROBLEMAS:   # las cifras salen con lo que hay (cada cuadro dice su fecha), pero la tarea programada debe avisar
        print("\nATENCIÓN: el Monitor se generó, pero hay fuentes con problemas:\n  - " + "\n  - ".join(PROBLEMAS), file=sys.stderr)
        sys.exit(1)
