"""Constantes del Niñómetro, solo con la biblioteca estándar: las usan el cálculo (ETL) y la función del tablero
en Vercel (api/datos.py), que no carga pandas. Un solo lugar para cambiarlas."""

MIN_COMPLETE = 80.0  # % de días con dato para comparar un mes; bajado de 90 a 80 el 2026-12-03 (decisión de la usuaria; Talara oct-nov 2026)
NORMAL_PERIOD = (1991, 2020)
MONTHS = [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7]
MONTH_LBL = ["Sep", "Oct", "Nov", "Dic", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul"]
TEMPORADAS_HIST = [1982, 1997]  # temporadas Niño que se comparan (año de inicio)
TEMPORADA_ACTUAL = 2026  # año de inicio de la temporada en curso (cambiar antes del 1-sep-2027)
SIN_FUENTE_HIST = "sin fuente histórica"
FUENTE_NORMAL_PROPIA = "noaa_ghcnd+ogimet_synop"  # normal_fuente cuando el aeropuerto usa su propia normal
OWN_NORMAL_LABEL = "del mismo aeropuerto: NOAA GHCN-Daily 1991-2000 + partes SYNOP (Ogimet) 2001-2020"
NORMAL_MISMA_ESTACION = "de la misma estación (cálculo propio)"  # texto del SQL cuando el tablero no muestra etiqueta
