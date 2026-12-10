"""ETL Niñómetro → datasae.

  python main.py              corrida diaria: descarga, recalcula y actualiza las 5 tablas clima_lluvia_* (modo scheduler)
  python main.py --ensayo     igual, pero deshace la escritura al final (el SQL no cambia)
  python main.py --completo   (con o sin --ensayo) revisa también las temporadas 1982-83 y 1997-98
  python main.py --preview    descarga y recalcula; escribe CSV en salida/ sin escribir en el SQL
  python main.py estado       filas y último periodo de cada tabla en datasae
  python main.py descarga     solo prueba las descargas (no lee ni escribe el SQL)

Sale con código 1 si algo falla, para que el scheduler pueda alertar.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from ninometro import config
from ninometro.logger import get_logger

log = get_logger("ninometro.main")


def descargar(hoy) -> tuple[list[dict], list[str]]:
    """Monitor SENAMHI + Ogimet, solo para las estaciones actuales de las series. Una fuente caída no detiene la otra."""
    from ninometro.fuentes import ogimet_synop, senamhi_monitor
    monitor = {s["cur_id"] for s in config.SERIES if s["cur_source"] == senamhi_monitor.SOURCE}
    ogimet = sorted({s["cur_id"] for s in config.SERIES if s["cur_source"] == ogimet_synop.SOURCE})
    fuentes = [("senamhi_monitor", lambda: senamhi_monitor.descargar(hoy, monitor)),
               ("ogimet_synop", lambda: ogimet_synop.descargar(hoy, ogimet, config.OGIMET_DIAS))]
    filas, errores = [], []
    with ThreadPoolExecutor(max_workers=len(fuentes)) as ex:  # servidores distintos: se descargan a la vez
        futuros = [(nombre, ex.submit(fn)) for nombre, fn in fuentes]
        for nombre, fut in futuros:  # se recogen en orden fijo: mismo resultado que en serie
            try:
                r = fut.result()
                log.info("descarga %s: %d filas", nombre, len(r))
                filas += r
            except Exception:
                log.exception("fuente %s falló", nombre)
                errores.append(nombre)
    for r in filas:
        v = r.get("precipitation_mm")
        if v is not None and (v < 0 or v > 400):
            log.warning("valor fuera de rango %s %s %s: %s", r["source"], r["station_id"], r["date"], v)
    return filas, errores


def corrida(modo: str, completo: bool = False) -> int:
    from ninometro import carga, estado, export
    from ninometro.db import get_engine
    from ninometro.error_manager import send_email, send_email_success
    avisar = modo == "diaria"  # solo la corrida del scheduler avisa por correo (no ensayo ni preview)
    hoy = config.hoy()
    log.info("=== INICIO %s | hoy (Lima) %s | temporada desde %s ===", modo, hoy, config.inicio_temporada(hoy))
    try:
        engine = get_engine()
        filas, errores = descargar(hoy)
        con = estado.armar(engine, hoy, filas)
        tablas = export.build(con, hoy)
        con.close()
        for k, v in tablas.items():
            log.info("export %s: %d filas", k, len(v))
        if modo == "preview":
            out = config.ROOT / "salida"
            out.mkdir(exist_ok=True)
            for k, v in tablas.items():
                v.to_csv(out / f"{k}.csv", index=False, encoding="utf-8-sig")
            log.info("CSV escritos en %s (el SQL no se tocó)", out)
        else:
            carga.cargar(engine, tablas, hoy, ensayo=(modo == "ensayo"), completo=completo)
    except Exception as e:
        log.exception("=== FIN ERROR | no se guardó nada en el SQL ===")
        if avisar:
            send_email(e)
        return 1
    if errores:
        log.warning("=== FIN con avisos | SQL actualizado con lo disponible; fallaron: %s ===", ", ".join(errores))
        if avisar:
            send_email(f"fallaron las fuentes {', '.join(errores)}; el SQL se actualizó con lo disponible")
        return 1
    log.info("=== FIN OK ===")
    if avisar:
        send_email_success()
    return 0


def estado_sql() -> int:
    from sqlalchemy import text
    from ninometro.db import get_engine
    with get_engine().connect() as cx:
        for t in config.KEYS:
            fecha = "max(periodo)" if t not in ("clima_lluvia_estaciones", "clima_lluvia_ninometro_estaciones") else \
                ("max(ultimo_dato)" if t == "clima_lluvia_ninometro_estaciones" else "null")
            n, mx = cx.execute(text(f"select count(*), {fecha} from {t}")).one()
            print(f"{t:38s} {n:>7} filas   último: {mx or '-'}")
    return 0


def solo_descarga() -> int:
    filas, errores = descargar(config.hoy())
    ultimos = {}
    for r in filas:
        k = (r["source"], r["station_id"])
        if r["precipitation_mm"] is not None and r["date"] > ultimos.get(k, r["date"].replace(year=1900)):
            ultimos[k] = r["date"]
    for (src, sid), d in sorted(ultimos.items()):
        print(f"{src:16s} {sid:10s} último dato {d}")
    return 1 if errores else 0


def main() -> int:
    args = sys.argv[1:]
    completo = "--completo" in args  # revisa también 1982-83 y 1997-98 (una sola vez, tras agregar una columna)
    args = [a for a in args if a != "--completo"]
    if not args:
        return corrida("diaria", completo)
    if args[0] in ("--ensayo", "--preview"):
        return corrida(args[0][2:], completo)
    if args[0] == "estado":
        return estado_sql()
    if args[0] == "descarga":
        return solo_descarga()
    print(__doc__)
    return 1


if __name__ == "__main__":
    # cualquier error no previsto también queda en el log (con pythonw no hay consola donde verlo)
    sys.excepthook = lambda t, v, tb: log.critical("error no controlado", exc_info=(t, v, tb))
    sys.exit(main())
