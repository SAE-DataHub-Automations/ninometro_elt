"""LLENA: monitor_el_nino_resultados_diario (una fila por día de corte, con las cifras que muestra el dashboard).

No calcula: ordena lo que deja calcular_semana.py y lo guarda como JSON. La página lee solo la última fila
(diseno\\api_monitor.py). Si la fila del día ya existe, la reemplaza; no necesita permiso de borrar.
Deja también una copia en data\\monitor.json.
Con MONITOR_FEN_CSV=1 o MONITOR_FEN_DRY=1 no escribe en la base: solo la copia.

Lo llama generar_monitor.py. Uso suelto:  python monitor_el_nino_resultados_diario.py [aaaa-mm-dd]   (corte de data\\semana_actual.json)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

MESES = ["ene.", "feb.", "mar.", "abr.", "may.", "jun.", "jul.", "ago.", "set.", "oct.", "nov.", "dic."]

NOM = {"ANCASH": "Áncash", "APURIMAC": "Apurímac", "HUANUCO": "Huánuco", "JUNIN": "Junín", "SAN MARTIN": "San Martín",
       "LA LIBERTAD": "La Libertad", "MADRE DE DIOS": "Madre de Dios"}


def corto(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x.day}-{MESES[x.month - 1][:3]}"


def sin_del(t: str) -> str:
    return t[4:] if t.startswith("del ") else t


def comparar(per: dict, corrida: bool) -> dict:
    """Textos de la comparación anual. Si la semana cruza el 1 de enero no se nombra un año."""
    a, b = (int(per["actual"][k][:4]) for k in ("desde", "hasta"))
    dias = "los mismos días" if corrida else "la misma semana"
    if a != b:
        return {"largo": f"{dias} del año anterior", "vs": "Vs. año ant.", "frente": "frente al año anterior"}
    return {"largo": f"{dias} de {b - 1}", "vs": f"Vs. {b - 1}", "frente": f"frente a {b - 1}"}


def r1(x, d=1):
    return None if x is None else round(x, d)


def armar(S: dict) -> dict:
    V, G, U, P = S["vias"], S["dengue"], S["uci"], S["precios"]
    a, b = str(G["anio"]), str(G["anio"] - 1)
    anio = int(V["periodo"]["actual"]["hasta"][:4])
    tres = lambda s, y: {"actual": s[str(y)], "anterior": s[str(y - 1)], "nino": s["2023"]}
    cv, cp = comparar(V["periodo"], True), comparar(P["periodo"], True)
    return {
        "datos_al": max(V["periodo"]["actual"]["hasta"], P["periodo"]["actual"]["hasta"]),
        "dengue": {"anio": G["anio"], "semana_num": G["semana"], "semana": sin_del(G["periodo"]["texto"]),
                   "semana_anterior": sin_del(G["periodo_anio_anterior"]), "corte": corto(G["corte"]),
                   "series": {"Perú": tres(G["serie_nacional"], G["anio"]),
                              **{r: tres(s, G["anio"]) for r, s in G["series_region"].items()}},
                   "fechas": tres(G["fechas_series"], G["anio"]),
                   "uci_al": corto(U["fecha"]),
                   "regiones": [{"region": r, "actual": x[a], "anterior": x[b],
                                 "uci": U["regiones"][r]["pct"] if U["regiones"][r] else None,
                                 "uci_ocupadas": U["regiones"][r]["ocupadas"] if U["regiones"][r] else None,
                                 "uci_total": U["regiones"][r]["total"] if U["regiones"][r] else None}
                                for r, x in G["regiones"].items()]},
        "vias": {"anio": anio, "semana": sin_del(V["periodo"]["actual"]["texto"]), "comparacion": cv["largo"],
                 "n": V["n"], "series": tres(V["series"], anio), "puntos": [[x[1], x[2], x[3]] for x in V["puntos"]],
                 "condicion": V["por_condicion"], "condicion_al": corto(V["condicion_al"]) if V["condicion_al"] else "s/d",
                 "departamentos": {k: {"nombre": NOM.get(k, k.title()), "n": n} for k, n in V["por_departamento"].items()}},
        "precios": {"semana": sin_del(P["periodo"]["actual"]["texto"]), "vs": cp["vs"], "frente": cp["frente"],
                    "comparacion": cp["largo"],
                    "platos": [{"plato": k, "costo": r1(x["costo"], 6), "var_sem": r1(x["var_sem"], 6), "var_anual": r1(x["var_anual"], 6),
                                "postre": x["postre"], "contr": {i: round(v, 4) for i, v in x["contr"].items()}}
                               for k, x in P["platos"].items()],
                    "productos": [{**x, "precio": r1(x["precio"], 6), "var_sem": r1(x["var_sem"], 6), "var_anual": r1(x["var_anual"], 6)}
                                  for x in P["tabla_productos"]]},
        "generado": dt.datetime.now().isoformat(timespec="minutes"),
    }


DATA = Path(__file__).resolve().parent.parent / "data"
TABLA = "monitor_el_nino_resultados_diario"


def guardar(M: dict, corte: dt.date, problemas: list[str]) -> bool:
    """Escribe la fila del día. Devuelve False en modo prueba (no toca la base)."""
    from comun import LOG, _engine
    if "1" in (os.environ.get("MONITOR_FEN_CSV"), os.environ.get("MONITOR_FEN_DRY")):
        LOG.info("%s: modo prueba, no se escribe en la base", TABLA)
        return False
    if corte > dt.date.today():
        raise RuntimeError(f"{TABLA}: el corte {corte} es futuro; la página lo mostraría como el último")
    from sqlalchemy import text
    with _engine().begin() as con:
        # la tabla no tiene llave única: se cambia la fila del día y, si no existe, se agrega. El candado evita
        # que dos corridas a la vez la dupliquen.
        con.execute(text("SELECT pg_advisory_xact_lock(hashtext(:t))"), {"t": TABLA})
        fila = {"f": corte, "r": json.dumps(M, ensure_ascii=False, allow_nan=False), "p": "; ".join(problemas) or None,
                "h": dt.date.today()}
        if not con.execute(text(f"UPDATE {TABLA} SET resultados = :r, problemas = :p, fecha_actualizacion = :h "
                                "WHERE fecha_corte = :f"), fila).rowcount:
            con.execute(text(f"INSERT INTO {TABLA} (fecha_corte, resultados, problemas, fecha_actualizacion) "
                             "VALUES (:f, :r, :p, :h)"), fila)
    LOG.info("%s: guardado el corte %s", TABLA, corte)
    return True


def main(semana: Path, corte: dt.date, problemas: list[str] = ()) -> dict:
    M = armar(json.loads(semana.read_text(encoding="utf-8")))
    (DATA / "monitor.json").write_text(json.dumps(M, ensure_ascii=False, indent=1), encoding="utf-8")
    guardar(M, corte, problemas)
    return M


if __name__ == "__main__":
    main(DATA / "semana_actual.json", dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today())
