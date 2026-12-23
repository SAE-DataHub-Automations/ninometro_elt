"""LLENA: sisap_mayorista_diario (una fila por día, mercado, producto y variedad: precio y volumen, Lima).

La descarga y la carga las hace la ingesta del Monitor SISAP (carpeta Scripts\\: sisap_ingesta.py, sisap_procedencia.py,
sisap_db.py), que es donde se mantienen sus reglas. Este archivo es solo el enganche.
Fuente: portal SISAP (MIDAGRI). Bloquea los rangos de AWS: solo corre desde una PC con internet de Perú.
Variables: SISAP_SCRIPTS (carpeta Scripts\\, si no es la de siempre); DATAHUB_DB_URL o DATASAE_URL; SISAP_SQL_DRY=1 no escribe en la base.

Uso:
    python sisap_mayorista_diario.py            # día a día: desde 14 días antes del último dato de la tabla
    python sisap_mayorista_diario.py inicial    # primera carga: la historia completa del parquet
"""
from __future__ import annotations

import datetime as dt
import sys

import pandas as pd

from comun import LOG, carga_inicial_sisap, scripts_sisap


def diario() -> int:
    """Baja del portal los dias que falten y recarga esa ventana en la tabla."""
    scripts_sisap()
    import sisap_db as DB
    import sisap_ingesta as ING

    ult = DB.ultima_fecha()
    hoy = dt.date.today()
    if ult is None:
        raise RuntimeError("sisap_mayorista_diario esta vacia. Corre primero: python sisap_mayorista_diario.py inicial")
    desde = ult - dt.timedelta(days=14)   # margen por si el portal completo dias atrasados
    LOG.info("SISAP diario: ultimo dia en la tabla %s; pidiendo desde %s", ult, desde)

    sesion, postID = ING.abrir_sesion()
    df, fallos = ING.traer(sesion, postID, desde, hoy, log=LOG.info)
    if fallos:   # segundo intento, solo con los productos que fallaron
        cods = {f[0] for f in fallos}
        LOG.warning("SISAP: fallaron %d producto(s); se reintenta: %s", len(cods), sorted({f[1] for f in fallos}))
        df2, fallos = ING.traer(sesion, postID, desde, hoy, [p for p in ING.PRODUCTOS if p[0] in cods], log=LOG.info)
        partes = [x for x in (df[~df.producto_cod.isin(cods)] if len(df) else df, df2) if len(x)]
        df = pd.concat(partes, ignore_index=True) if partes else df2
    if fallos:
        # la carga borra la ventana de TODOS los productos: con uno faltante se perderian sus ultimos dias
        raise RuntimeError("SISAP: no respondio para %s; no se toca la tabla" % sorted({f[1] for f in fallos}))
    if df is None or df.empty:
        # un portal caido devuelve vacio; borrar la ventana convertiria el fallo en perdida
        raise RuntimeError("SISAP: el portal no devolvio nada; no se toca la tabla")
    return ING.a_sql(df, desde, hoy, log=LOG.info)


def main(que: str = "diario") -> int:
    return carga_inicial_sisap("sisap_mayorista_diario") if que == "inicial" else diario()


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1] if len(sys.argv) > 1 else "diario") > 0 else 1)
