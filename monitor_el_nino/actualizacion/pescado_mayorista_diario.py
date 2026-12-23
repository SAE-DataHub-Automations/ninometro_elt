"""LLENA: pescado_mayorista_diario (una fila por día, mercado y especie).

Pescado: precio promedio y volumen diario por especie y mercado mayorista pesquero.

Fuente: PRODUCE-OGEIEE, "Abastecimiento diario de recursos hidrobiológicos a los mercados mayoristas
pesqueros" (Power BI publicado en la web). Entidades del modelo: Dates (Año, Nombre mes, Dia),
Especies (Especie), Mercados (Mercado), Mayoristas (medidas "precio promedio" y "volumen tm").
Precio en S/ por kg, salvo moluscos y crustáceos por docena (excepto calamar, camarón, langosta,
langostino, palabritas y pota). El reporte usa Ventanilla + Villa María del Triunfo, ponderado por volumen.

Tabla: pescado_mayorista_diario (sin llave única: se borran y recargan los meses consultados; sin duplicados por fecha, mercado, especie)
Uso:  python pescado_mayorista_diario.py [meses_atras]   (por defecto 2; primera carga: 24)
"""
from __future__ import annotations

import datetime as dt
import sys

import pandas as pd

from comun import LOG, PowerBIPublico, guardar

URL = ("https://app.powerbi.com/view?r=eyJrIjoiNjg0MmI0Y2ItZGE3Mi00NGRjLThkYjgtOTNlY2M0MzNkMmZhIiwidCI6ImMzNGNj"
       "OGM2LTJiMjctNDA0Mi1hMGE2LWI3OWZiMmM0NDE4NyIsImMiOjR9")
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def main(meses_atras: int = 2) -> int:
    pbi = PowerBIPublico(URL)
    hoy = dt.date.today()
    ent = {"d": "Dates", "m": "Mayoristas", "e": "Especies", "k": "Mercados"}
    sel = [pbi.col("d", "Año", "anio"), pbi.col("d", "Nombre mes", "mes"), pbi.col("d", "Dia", "dia"),
           pbi.col("e", "Especie", "especie"), pbi.col("k", "Mercado", "mercado"),
           pbi.med("m", "precio promedio", "precio_kg"), pbi.med("m", "volumen tm", "volumen_t")]
    trozos = []
    y, m = hoy.year, hoy.month
    for _ in range(meses_atras + 1):  # un mes por consulta
        where = [pbi.en("d", "Año", [f"{y}L"]), pbi.en("d", "Nombre mes", [f"'{MESES[m - 1]}'"])]
        trozos.append(pbi.consultar(ent, sel, where, maximo=30000))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    df = pd.concat(trozos, ignore_index=True)
    if df.empty:
        LOG.warning("PRODUCE: sin datos")
        return 0
    df = df[df["especie"].ne("Sin actividad")]
    df["fecha"] = [dt.date(int(a), MESES.index(str(me)) + 1, int(d)) for a, me, d in zip(df.anio, df.mes, df.dia)]
    df = df.drop(columns=["anio", "mes", "dia"])
    for c in ("precio_kg", "volumen_t"):   # Power BI los manda como texto y la base no los acepta así
        df[c] = pd.to_numeric(df[c])
    df["fecha_descarga"] = hoy
    desde = dt.date(y, m, 1) + dt.timedelta(days=31)
    desde = desde.replace(day=1)   # primer día del mes más antiguo consultado
    cols = ["fecha", "mercado", "especie", "precio_kg", "volumen_t", "fecha_descarga"]
    return guardar(df[cols], "pescado_mayorista_diario", ["fecha", "mercado", "especie"],
                   ("fecha BETWEEN :desde AND :hasta", {"desde": desde, "hasta": hoy}))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2)
