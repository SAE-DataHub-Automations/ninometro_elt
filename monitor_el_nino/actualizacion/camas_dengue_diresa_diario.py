"""LLENA: camas_dengue_diresa_diario (una fila por día y DIRESA).

Camas: UCI, hospitalización y emergencia por DIRESA (total operativas, ocupadas por todas las causas y ocupadas por dengue).

Fuente: Minsa-DGOS, Tablero de Camas Dengue (Power BI publicado en la web).
Se consulta el modelo directamente.
Filtros del tablero: Institución = MINSA y GOBIERNO REGIONAL; OPENLINE.TIENE_REGISTROS_HISTORICOS = 'SI'.
  uci_total                       = UCI_OPE
  uci_ocupadas                    = UCI_OCU + TOTAL_UCI (ocupación por TODAS las causas, dengue incluido). Entre el 12 y el
                                    21-dic-2026 el Minsa sacó las camas con dengue de UCI_OCU; antes ya venían incluidas.
                                    Control: debe coincidir con el % del tablero (PORCENTAJE_UCI_OCUP); si no, no se guarda.
  uci_ocupadas_dengue             = TOTAL_UCI (camas UCI con pacientes con dengue)
  hosp_*: HOSP_OPE, HOSP_OCUP, TOTAL_HOSPITALIZACION   emer_*: EMER_OPE, EMER_OCUP, TOTAL_EMERGENCIA
Control: 4-dic-2026, Perú UCI 994 / 1 190 = 83,5%.
Turno: el modelo tiene OPENLINE.AM_PM, pero las medidas dan el mismo valor en AM y PM (probado el 12-dic con el
  4-dic: 994 y 994). El tablero publica un valor por día, así que turno se guarda vacío.
El tablero publica a media mañana: un día está incompleto si sus camas operativas caen > 3% frente a los
días previos. Se guardan todos los días; el reporte toma el último completo.

Tabla: camas_dengue_diresa_diario (sin llave única: se borran y recargan las fechas de la ventana).
Uso:  python camas_dengue_diresa_diario.py [dias_atras]   (por defecto 21; en la primera carga usar 1200)
"""
from __future__ import annotations

import datetime as dt
import sys

import pandas as pd

from comun import LOG, PowerBIPublico, guardar, ms_a_fecha

URL = ("https://app.powerbi.com/view?r=eyJrIjoiODhjODhjN2ItMTFlYy00M2VjLWE2ZDAtNjAzODc1MzMwMmE1IiwidCI6Ijc5MDVjMWZj"
       "LTkzM2MtNDUyYS04YjgzLWIyZTU2NDU1ZDE2YSIsImMiOjR9")
MEDIDAS = {"UCI_OPE": "uci_total", "UCI_OCU": "uci_ocupadas", "TOTAL_UCI": "uci_ocupadas_dengue",
           "HOSP_OPE": "hosp_total", "HOSP_OCUP": "hosp_ocupadas", "TOTAL_HOSPITALIZACION": "hosp_ocupadas_dengue",
           "EMER_OPE": "emer_total", "EMER_OCUP": "emer_ocupadas", "TOTAL_EMERGENCIA": "emer_ocupadas_dengue"}
PCT_UCI = "PORCENTAJE_UCI_OCUP"   # % de ocupación UCI que muestra el tablero (todas las causas); solo para el control


def uci_todas_las_causas(df: pd.DataFrame) -> pd.DataFrame:
    """Suma el dengue a las UCI ocupadas y lo contrasta, fila por fila, con el % que publica el tablero."""
    num = lambda c: pd.to_numeric(df[c], errors="coerce").fillna(0)
    ocupadas, esperado = num("uci_ocupadas") + num("uci_ocupadas_dengue"), num("uci_pct_tablero") * num("uci_total")
    mal = (num("uci_total") > 0) & ((ocupadas - esperado).abs() > 0.5)
    if mal.any():
        raise RuntimeError(f"Camas UCI: en {int(mal.sum())} filas, ocupadas + dengue no coincide con el % del tablero. "
                           "El Minsa pudo cambiar otra vez la medida UCI_OCU; no se guardó nada.\n"
                           + df.loc[mal, ["fecha", "diresa", "uci_total", "uci_ocupadas", "uci_ocupadas_dengue",
                                          "uci_pct_tablero"]].head(5).to_string(index=False))
    con_dato = df["uci_ocupadas"].notna() | df["uci_ocupadas_dengue"].notna()
    return df.assign(uci_ocupadas=ocupadas.where(con_dato)).drop(columns="uci_pct_tablero")


def main(dias: int = 21) -> int:
    pbi = PowerBIPublico(URL)
    hasta = dt.date.today()
    desde = hasta - dt.timedelta(days=dias)
    sel = [pbi.col("c", "Date", "fecha"), pbi.col("r", "DISA", "diresa")] + [pbi.med("m", k, v) for k, v in MEDIDAS.items()]
    sel.append(pbi.med("m", PCT_UCI, "uci_pct_tablero"))
    filtros = [pbi.en("r", "Institución", ["'MINSA'", "'GOBIERNO REGIONAL'"]),
               pbi.en("o", "TIENE_REGISTROS_HISTORICOS", ["'SI'"])]
    ent = {"m": "MEDIDAS", "r": "RENIPRESS", "c": "Calendario", "o": "OPENLINE"}
    trozos, d0, paso = [], desde, 60   # días por consulta, para no pasar el límite de filas
    while d0 <= hasta:
        d1 = min(d0 + dt.timedelta(days=paso - 1), hasta)
        trozos.append(pbi.consultar(ent, sel, filtros + [pbi.entre_fechas("c", "Date", d0, d1)], maximo=30000))
        d0 = d1 + dt.timedelta(days=1)
    df = pd.concat(trozos, ignore_index=True)
    if df.empty:
        LOG.warning("Tablero de camas: sin datos")
        return 0
    df["fecha"] = df["fecha"].map(ms_a_fecha)
    df = uci_todas_las_causas(df)
    df["turno"] = None
    for c in MEDIDAS.values():
        df[c] = pd.to_numeric(df[c] if c in df else None, errors="coerce").round().astype("Int64")
    df["fecha_descarga"] = dt.date.today()
    cols = ["fecha", "turno", "diresa"] + list(MEDIDAS.values()) + ["fecha_descarga"]
    return guardar(df[cols], "camas_dengue_diresa_diario", ["fecha", "diresa"],
                   ("fecha BETWEEN :desde AND :hasta", {"desde": desde, "hasta": hasta}))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 21)
