"""LLENA: la historia de las 6 tablas de datos. Se corre UNA VEZ, antes de generar_monitor.py.

  1. Revisa que la cuenta pueda leer, agregar y borrar, y que esté la historia del SISAP. Si falta algo, no carga nada.
  2. Carga la historia de cada tabla que todavía no la tenga. Si una falla, las demás siguen.
  3. Muestra cuántas filas y qué fechas quedaron en cada tabla.

Si se corta o falla una tabla, se vuelve a correr igual: solo carga las que falten.

Uso:  python monitor_el_nino/primera_carga.py                             las que falten
      python monitor_el_nino/primera_carga.py --revisar                   solo muestra cómo están; no carga nada
      python monitor_el_nino/primera_carga.py vias_emergencias_diario     rehace la historia de esa tabla, aunque ya la tenga
"""
from __future__ import annotations

import datetime as dt
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "actualizacion"))
from comun import LOG, TABLAS_HISTORIA, _engine, carpeta_historia_sisap, tablas_sin_historia  # noqa: E402


def cargar(tabla: str) -> int:
    """Historia de una tabla, con el script que se llama como ella."""
    modulo = __import__(tabla)
    args = {"vias_emergencias_diario": [dt.date(2023, 1, 1)],
            "camas_dengue_diresa_diario": [(dt.date.today() - dt.date(2023, 9, 1)).days],   # el tablero empieza en set-2023
            "pescado_mayorista_diario": [24],   # meses
            "sisap_mayorista_diario": ["inicial"],
            "sisap_procedencia_mes": ["inicial"],
            "dengue_sala_cdc_semanal": []}[tabla]   # cada corte ya trae todos los años
    return modulo.main(*args)


def sin_permiso(tablas: list[str]) -> list[str]:
    """Tablas en las que la cuenta no puede leer, agregar o borrar."""
    from sqlalchemy import text
    with _engine().connect() as con:
        return [t for t in tablas if not con.execute(text(
            "SELECT has_table_privilege(:t, 'SELECT') AND has_table_privilege(:t, 'INSERT') "
            "AND has_table_privilege(:t, 'DELETE')"), {"t": t}).scalar()]


def resumen() -> None:
    from sqlalchemy import text
    faltan = tablas_sin_historia()
    print(f"\n{'Tabla':30s}{'Filas':>9s}  {'Desde':12s}{'Hasta':12s}Historia")
    with _engine().connect() as con:
        for t, (col, _) in TABLAS_HISTORIA.items():
            n, a, b = con.execute(text(f'SELECT count(*), min({col}), max({col}) FROM "{t}"')).one()
            print(f"{t:30s}{n:>9d}  {str(a or '-'):12s}{str(b or '-'):12s}{'FALTA' if t in faltan else 'ok'}")


def main(pedidas: list[str], revisar: bool = False) -> int:
    if revisar:
        resumen()
        return 0
    tablas = pedidas or tablas_sin_historia()
    if not tablas:
        print("Las 6 tablas ya tienen su historia; no hay nada que cargar.")
        resumen()
        return 0
    if malas := sin_permiso(tablas):
        sys.exit("No se cargó nada: la cuenta no puede leer, agregar y borrar en " + ", ".join(malas)
                 + ".\nVer el paso 2 de monitor_el_nino/README.md.")
    if any(t.startswith("sisap_") for t in tablas):
        carpeta_historia_sisap()   # se detiene aquí si no está, antes de cargar nada
    fallas = []
    for i, t in enumerate(tablas, 1):
        LOG.info("== %d de %d: %s", i, len(tablas), t)
        try:
            if not cargar(t):
                raise RuntimeError("la fuente no devolvió ninguna fila")
        except Exception as e:
            LOG.error("%s falló:\n%s", t, traceback.format_exc())
            fallas.append(f"{t}: {type(e).__name__}: {(str(e).splitlines() or [''])[0][:200]}")
    resumen()
    if fallas:
        print("\nFALTA: no se cargaron estas tablas. Vuelve a correr el mismo comando; solo carga las que faltan.\n  - "
              + "\n  - ".join(fallas), file=sys.stderr)
        return 1
    print("\nListo. Sigue el paso 4 de monitor_el_nino/README.md.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    nombres = [x for x in sys.argv[1:] if not x.startswith("--")]
    if otros := [x for x in sys.argv[1:] if x not in TABLAS_HISTORIA and x != "--revisar"]:
        sys.exit(f"No existe {otros}. Opciones: --revisar, {', '.join(TABLAS_HISTORIA)}")
    sys.exit(main(nombres, "--revisar" in sys.argv))
