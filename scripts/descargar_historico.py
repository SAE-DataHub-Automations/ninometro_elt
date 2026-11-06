"""Descarga el histórico desde las fuentes originales y lo agrega a datasae (clima_lluvia_historico_diario).

  python scripts/descargar_historico.py                       -> todo (SENAMHI, NOAA y Ogimet)
  python scripts/descargar_historico.py --solo senamhi        -> una fuente: senamhi | noaa | ogimet
  python scripts/descargar_historico.py --estacion 000207     -> una estación
  python scripts/descargar_historico.py --ensayo              -> descarga, pero deshace cada escritura

Qué baja (mismo método que los scripts de carga histórica de rain-monitor):
  - SENAMHI histórico: serie completa de la estación histórica y de la estación de la normal de cada serie.
  - NOAA GHCN-Daily: aeropuertos, 1981-2025 en tramos de 5 años (episodios 1982-83 y 1997-98, normal 1991-2000).
  - Ogimet: aeropuertos, año a año 2001-2025 (normal propia 2001-2020), con pausa entre pedidos.

Es reanudable: cada tramo se guarda (commit) apenas se descarga, y al volver a correr se saltan los tramos que ya
tienen datos en el SQL. Si se corta (internet, Ogimet), basta con relanzarlo. No borra ni cambia filas: solo agrega.
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

from psycopg2.extras import execute_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ninometro import config  # noqa: E402
from ninometro.db import get_engine  # noqa: E402
from ninometro.estado import pares_historico  # noqa: E402
from ninometro.fuentes import noaa_ghcnd, ogimet_synop, senamhi_historico  # noqa: E402
from ninometro.logger import get_logger  # noqa: E402

log = get_logger("ninometro.historico")
PAUSA_OGIMET = 3  # segundos entre pedidos, para que Ogimet no bloquee


def tramos(solo: str | None, estacion: str | None) -> list[tuple[str, str, date, date]]:
    """(fuente, estación, desde, hasta) a descargar, en orden: lo rápido primero."""
    pares = pares_historico()
    aeropuertos = sorted({i for s, i in pares if s == "noaa_ghcnd"})  # solo los que tienen normal propia
    out = [("senamhi_historico", i, date(1900, 1, 1), date(2099, 12, 31)) for s, i in pares if s == "senamhi_historico"]
    out += [("noaa_ghcnd", w, date(y, 1, 1), date(min(y + 4, 2025), 12, 31)) for w in aeropuertos for y in range(1981, 2026, 5)]
    out += [("ogimet_synop", w, date(y, 1, 1), date(y, 12, 31)) for w in aeropuertos for y in range(2001, 2026)]
    nombre = {"senamhi": "senamhi_historico", "noaa": "noaa_ghcnd", "ogimet": "ogimet_synop"}
    return [t for t in out if (not solo or t[0] == nombre[solo]) and (not estacion or t[1] == estacion)]


def descargar(fuente: str, est: str, d0: date, d1: date) -> list[dict]:
    if fuente == "senamhi_historico":
        return senamhi_historico.fetch_station(est)
    if fuente == "noaa_ghcnd":
        return noaa_ghcnd.daily(est, d0, d1)
    time.sleep(PAUSA_OGIMET)
    return ogimet_synop.daily_from_synop(est, d0, d1)


def main() -> int:
    ap = argparse.ArgumentParser(description="Descarga el histórico desde las fuentes a datasae")
    ap.add_argument("--solo", choices=["senamhi", "noaa", "ogimet"])
    ap.add_argument("--estacion")
    ap.add_argument("--ensayo", action="store_true")
    a = ap.parse_args()
    tabla = config.TABLA_HISTORICO
    hasta = config.inicio_temporada(config.hoy())  # la temporada en curso vive en clima_lluvia_diario
    todo = tramos(a.solo, a.estacion)
    log.info("=== INICIO descarga del histórico: %d tramos%s ===", len(todo), " (ENSAYO)" if a.ensayo else "")
    cx = get_engine().raw_connection()
    agregadas, fallidos, saltados = 0, [], 0
    try:
        cur = cx.cursor()
        for n, (fuente, est, d0, d1) in enumerate(todo, 1):
            cur.execute(f"select periodo from {tabla} where fuente = %s and estacion_id = %s and periodo between %s and %s",
                        (fuente, est, d0, d1))
            ya = {r[0] for r in cur.fetchall()}
            if ya and not a.ensayo:
                saltados += 1
                continue
            etiqueta = f"[{n}/{len(todo)}] {fuente} {est}" + ("" if fuente == "senamhi_historico" else f" {d0.year}-{d1.year}")
            try:
                filas = descargar(fuente, est, d0, d1)
            except Exception as e:  # una caída no detiene el resto; se reintenta al relanzar
                log.error("%s: falló (%s)", etiqueta, e)
                fallidos.append(etiqueta)
                continue
            vistos, nuevas = set(), []
            for r in filas:  # dentro del tramo, antes de la temporada en curso y sin repetir días
                d = r["date"]
                if d0 <= d <= d1 and d < hasta and d not in ya and d not in vistos:
                    vistos.add(d)
                    nuevas.append((d, fuente, est, r["precipitation_mm"], r["quality_flag"]))
            if nuevas:
                execute_values(cur, f"insert into {tabla} (periodo, fuente, estacion_id, mm_bruto, marca_calidad) values %s",
                               nuevas, page_size=5000)
            (cx.rollback if a.ensayo else cx.commit)()
            agregadas += len(nuevas)
            con_dato = sum(x[3] is not None for x in nuevas)
            rango = f"{min(x[0] for x in nuevas)} a {max(x[0] for x in nuevas)}" if nuevas else "sin datos"
            log.info("%s: %d días (%d con dato), %s", etiqueta, len(nuevas), con_dato, rango)
        if not a.ensayo and agregadas:
            cur.execute("update meta_tablas set fecha_ultima_actualizacion = current_date where nombre_tabla = %s", (tabla,))
            cx.commit()
        cur.execute(f"select count(*) from {tabla}")
        total = cur.fetchone()[0]
    finally:
        cx.rollback()
        cx.close()
    log.info("=== FIN: %d filas %s, %d tramos ya estaban, %d fallidos; la tabla tiene %d filas ===", agregadas,
             "se habrían agregado (ENSAYO, nada guardado)" if a.ensayo else "agregadas", saltados, len(fallidos), total)
    if fallidos:
        log.warning("relanzar el script para reintentar: %s", "; ".join(fallidos))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
