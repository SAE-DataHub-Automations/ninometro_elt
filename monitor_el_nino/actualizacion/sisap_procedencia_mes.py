"""LLENA: sisap_procedencia_mes (una fila por mes, mercado, producto, variedad y provincia de origen).

La descarga y la carga las hace la ingesta del Monitor SISAP (carpeta Scripts\\: sisap_ingesta.py, sisap_procedencia.py,
sisap_db.py), que es donde se mantienen sus reglas. Este archivo es solo el enganche.
Fuente: portal SISAP (MIDAGRI). Bloquea los rangos de AWS: solo corre desde una PC con internet de Perú.
Variables: SISAP_SCRIPTS (carpeta Scripts\\, si no es la de siempre); DATAHUB_DB_URL o DATASAE_URL; SISAP_SQL_DRY=1 no escribe en la base.
Se corre una vez al mes; no va en actualizar_todo.py.

Uso:
    python sisap_procedencia_mes.py             # año en curso (en enero y febrero, también el anterior)
    python sisap_procedencia_mes.py 2025        # un año
    python sisap_procedencia_mes.py inicial     # primera carga: la historia completa del parquet
"""
from __future__ import annotations

import datetime as dt
import sys

from comun import LOG, carga_inicial_sisap, scripts_sisap


def procedencia(anio: int | None = None) -> int:
    """Origen mensual. Reemplaza los anios pedidos; por defecto el corriente (en enero y febrero, tambien el anterior,
    para que diciembre quede completo)."""
    scripts_sisap()
    import sisap_procedencia as PROC
    hoy = dt.date.today()
    b = anio or hoy.year
    a = b - 1 if anio is None and hoy.month <= 2 else b
    LOG.info("SISAP procedencia: recargando %d a %d", a, b)
    df = PROC.ingesta(a, b, log=LOG.info, a_base=True, a_parquet=False)
    if df is None or not len(df):
        raise RuntimeError("SISAP procedencia: el portal no devolvio nada")
    return len(df)


def main(que: str = "") -> int:
    return carga_inicial_sisap("sisap_procedencia_mes") if que == "inicial" else procedencia(int(que) if que else None)


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1] if len(sys.argv) > 1 else "") > 0 else 1)
