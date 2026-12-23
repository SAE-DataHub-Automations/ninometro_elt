"""LLENA: data\\semana_actual.json (vía generar_monitor.py). No escribe en la base.

Cálculos de la semana del SAE | Monitor El Niño en un solo script (12-dic-2026).

Lee las 6 tablas del DataHub (o, si no hay acceso a la base, los CSV de actualizacion\\salida\\ que dejan las descargas
en modo prueba), y deja un archivo de datos con todo lo que necesita la página:
  data\\semana_<fin>.json

Periodos:
  - Semana corrida en todo salvo dengue: los 7 días que terminan en el último dato de cada serie, frente a los 7 días
    previos y a los mismos 7 días de hace 364 días (mismos días de la semana). Cada bloque lleva "del dd al dd de mes".
  - Dengue por semana epidemiológica: la penúltima publicada en la sala (la última se sigue completando).
  - Camas UCI: último día completo (las camas operativas del país no caen más de 3% frente a la mediana de los 7 días previos).
Modo de control: --se <anio> <semana> usa la semana epidemiológica y la MISMA SE del año anterior.

Uso:  python calcular_semana.py [aaaa-mm-dd]            corte (por defecto hoy): ningún dato posterior entra
      python calcular_semana.py --se 2026 48 [corte]     modo de control
Las lluvias no se calculan aquí: ya están en la parte de arriba del dashboard.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

import pandas as pd
from epiweeks import Week

AQUI = Path(__file__).resolve().parent
DATA = AQUI.parent / "data"
DATA.mkdir(exist_ok=True)
SALIDA = AQUI / "salida"
sys.path.insert(0, str(AQUI))
import comun  # noqa: E402,F401  (toma la conexión del .env del repositorio, si existe)
import precios_platos as ps  # noqa: E402  (recetas, variedades SISAP y tabla de productos)

MESES = ["ene.", "feb.", "mar.", "abr.", "may.", "jun.", "jul.", "ago.", "set.", "oct.", "nov.", "dic."]
REGIONES = ["Tumbes", "Piura", "Lambayeque", "La Libertad", "Áncash", "Lima"]
DENGUE_DEP = {"Tumbes": "TUMBES", "Piura": "PIURA", "Lambayeque": "LAMBAYEQUE", "La Libertad": "LA LIBERTAD",
              "Áncash": "ANCASH", "Lima": "LIMA"}
UCI_DIRESA = {"Tumbes": ["TUMBES"], "Piura": ["PIURA"], "Lambayeque": ["LAMBAYEQUE"], "La Libertad": ["LA LIBERTAD"],
              "Áncash": ["ANCASH"], "Lima": ["LIMA", "LIMA CENTRO", "LIMA ESTE", "LIMA NORTE", "LIMA SUR"]}  # sin Callao
ANIO_NINO = 2023   # año de referencia de los gráficos (Niño costero); no cambia con el calendario
COND = {"NORMAL": "01", "RESTRINGIDO": "02", "INTERRUMPIDO": "03"}


# ------------------------------------------------------------------ lectura
def leer(tabla: str, fechas: list[str] = (), desde: dt.date | None = None) -> pd.DataFrame:
    """De la base; del CSV de salida\\ solo si se pide con MONITOR_FEN_CSV=1.

    Si la base no responde o la tabla está vacía, se detiene: antes usaba el CSV sin avisar y podía publicar datos viejos.
    desde: solo filas con fecha >= desde (SISAP tiene unas 470 mil filas y se usa poco más de un año).
    """
    if os.environ.get("MONITOR_FEN_CSV") == "1":
        FUENTE_DATOS[tabla] = "CSV salida"
        return _fechas(pd.read_csv(SALIDA / f"{tabla}.csv", low_memory=False), fechas)
    url = os.environ.get("DATAHUB_DB_URL") or os.environ.get("DATASAE_URL")
    if not url:
        raise RuntimeError("Falta la variable de entorno DATAHUB_DB_URL (para usar los CSV de salida\\: MONITOR_FEN_CSV=1)")
    from sqlalchemy import create_engine, text
    q, par = f'SELECT * FROM "{tabla}"', {}
    if desde:
        q, par = q + " WHERE fecha >= :desde", {"desde": desde}
    eng = create_engine(url)
    try:
        with eng.connect() as con:
            df = pd.read_sql(text(q), con, params=par)
    finally:
        eng.dispose()
    if df.empty:
        raise RuntimeError(f"{tabla}: vacía en la base; falta la primera carga")
    FUENTE_DATOS[tabla] = "DataHub"
    return _fechas(df.drop(columns=["id"], errors="ignore"), fechas)


def _fechas(df, cols):
    for c in cols:
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.date
    return df


FUENTE_DATOS: dict[str, str] = {}


# ------------------------------------------------------------------ periodos
def periodo_txt(a: dt.date, b: dt.date) -> str:
    """'del 29 de nov. al 5 de dic.' (Estilo AC: mes abreviado)."""
    if a.month == b.month:
        return f"del {a.day} al {b.day} de {MESES[b.month - 1]}"
    return f"del {a.day} de {MESES[a.month - 1]} al {b.day} de {MESES[b.month - 1]}"


def ventanas(fin: dt.date, se: tuple[int, int] | None = None) -> dict:
    """actual / anterior / anio_anterior como (desde, hasta)."""
    if se:
        w = Week(*se)
        a = (w.startdate(), w.enddate())
        p = ((w - 1).startdate(), (w - 1).enddate())
        y = Week(se[0] - 1, min(se[1], 52))
        return {"actual": a, "anterior": p, "anio_anterior": (y.startdate(), y.enddate())}
    a = (fin - dt.timedelta(days=6), fin)
    return {"actual": a, "anterior": (a[0] - dt.timedelta(days=7), a[1] - dt.timedelta(days=7)),
            "anio_anterior": (a[0] - dt.timedelta(days=364), a[1] - dt.timedelta(days=364))}


def con_texto(v: dict) -> dict:
    return {k: {"desde": str(a), "hasta": str(b), "texto": periodo_txt(a, b)} for k, (a, b) in v.items()}


def pct(a, b):
    return None if a is None or b in (None, 0) else 100 * (a / b - 1)   # sin redondear: se redondea al mostrar


# ------------------------------------------------------------------ bloques
def vias(corte: dt.date, se) -> dict:
    d = leer("vias_emergencias_diario", ["fecha_inicio", "fecha_fin", "fecha_descarga"])
    d = d[d["nueva_reporte"].astype(str).str.lower().isin(["true", "1"])]
    fin = min(corte - dt.timedelta(days=1), d.fecha_inicio.max())   # el día del corte aún se está registrando
    v = ventanas(fin, se)
    cuenta = lambda a, b: int(d.fecha_inicio.between(a, b).sum())
    n = {k: cuenta(*ab) for k, ab in v.items()}
    a, b = v["actual"]
    act = d[d.fecha_inicio.between(a, b)]
    # serie para el gráfico: bloques de 7 días que terminan el mismo día de la semana que la semana actual
    n_bloques = lambda y, h: max(0, ((h - dt.date(y, 1, 1)).days + 1) // 7)   # bloques completos del año y hasta h

    def serie(y):
        """Bloques de 7 días del año y, alineados para que la semana actual caiga en la misma posición en todos los años."""
        igual = dt.date(y, b.month, min(b.day, 28) if b.month == 2 else b.day)
        ancla = b - dt.timedelta(days=7 * round((b - igual).days / 7))
        tope = b if y == b.year else dt.date(y + 1, 1, 3)   # el último bloque puede cerrar en los primeros días del año siguiente
        k = n_bloques(y, ancla)
        fines = [ancla + dt.timedelta(days=7 * i) for i in range(1 - k, 54)]
        fines = [h for h in fines if h <= tope and h - dt.timedelta(days=6) >= dt.date(y, 1, 1)]
        corre = k - n_bloques(b.year, b)
        fines = fines[corre:] if corre > 0 else [None] * -corre + fines
        return [{"hasta": str(h) if h else None, "n": cuenta(h - dt.timedelta(days=6), h) if h else None} for h in fines]
    if se:  # modo de control: por semana epidemiológica
        def serie_se(anio):
            return [cuenta(*(lambda w: (w.startdate(), w.enddate()))(Week(anio, s))) for s in range(1, 53)
                    if Week(anio, s).enddate() <= b or anio < b.year]
        series = {str(y): serie_se(y) for y in (ANIO_NINO, b.year - 1, b.year)}
    else:
        series = {str(y): serie(y) for y in (b.year, b.year - 1, ANIO_NINO)}
    pts = [[int(r.id_emergencia), float(r.latitud), float(r.longitud), COND.get(str(r.transitabilidad_actual).upper(), "04")]
           for r in act.itertuples() if pd.notna(r.latitud)]
    return {"periodo": con_texto(v), "n": n, "var_sem": pct(n["actual"], n["anterior"]),
            "var_anual": pct(n["actual"], n["anio_anterior"]), "series": series,
            "series_nota": "bloques de 7 días que terminan el mismo día de la semana que la semana actual" if not se else "semanas epidemiológicas",
            "por_condicion": {COND.get(k, k): int(x) for k, x in act.transitabilidad_actual.str.upper().value_counts().items()},
            "por_departamento": act.departamento.value_counts().to_dict(), "puntos": pts,
            "descarga": str(d.fecha_descarga.max()),
            "condicion_al": str(act.fecha_descarga.max()) if len(act) else None}


def dengue(corte: dt.date) -> dict:
    g = leer("dengue_sala_cdc_semanal", ["fecha_corte"])
    g = g[g.fecha_corte <= corte]
    fc = g.fecha_corte.max()
    todo, g = g, g[g.fecha_corte == fc]
    if not (g.anio == ANIO_NINO).any():                      # cuando la sala deje de mostrar 2023: del último corte que lo traía
        ref = todo[todo.anio == ANIO_NINO]
        g = pd.concat([g, ref[ref.fecha_corte == ref.fecha_corte.max()]])
    t = g.groupby(["departamento", "anio", "semana"]).casos.sum()
    ultimo = int(g.anio.max())
    publicada = int(g[g.anio == ultimo].semana.max())
    w = Week(ultimo, publicada) - 1                          # la última se sigue completando; en enero cae en el año anterior
    anio, se = w.year, min(w.week, 52)
    for y in (ANIO_NINO, anio - 1, anio):
        if ("NACIONAL", y, 1) not in t.index:
            raise RuntimeError(f"Dengue: el corte {fc} no trae el año {y}")
    # Los otros años se comparan por fechas, no por número de semana: la semana (domingo a sábado) más cercana a los
    # mismos días. El 2025 tuvo 53 semanas y con el mismo número quedaba 6 días antes.
    def semanas(y):
        """Las 52 semanas del gráfico: las del año en curso, corridas un número entero de semanas hacia el año y."""
        ini = w.startdate()
        igual = dt.date(y, ini.month, min(ini.day, 28) if ini.month == 2 else ini.day)
        atras = dt.timedelta(days=7 * round((ini - igual).days / 7))
        return [Week.fromdate(Week(anio, s).startdate() - atras) for s in range(1, 53)]

    anios = (ANIO_NINO, anio - 1, anio)
    eje = {y: semanas(y) for y in anios}

    def serie_de(dep):
        def valor(x, y, s):
            if y == anio and s > se:
                return None
            k = (dep, x.year, x.week)
            return int(t[k]) if k in t.index else (0 if ("NACIONAL", x.year, x.week) in t.index else None)
        return {str(y): [valor(x, y, s) for s, x in enumerate(eje[y], 1)] for y in anios}

    serie = serie_de("NACIONAL")
    por_region = {r: serie_de(dep) for r, dep in DENGUE_DEP.items()}   # para elegir la región en el dashboard
    reg = {r: {str(y): x[str(y)][se - 1] for y in (anio, anio - 1)} for r, x in {**por_region, "Perú": serie}.items()}
    wa = eje[anio - 1][se - 1]
    return {"corte": str(fc), "semana_publicada": publicada, "anio": anio, "semana": se,
            "periodo": {"desde": str(w.startdate()), "hasta": str(w.enddate()), "texto": periodo_txt(w.startdate(), w.enddate())},
            "periodo_anio_anterior": periodo_txt(wa.startdate(), wa.enddate()), "serie_nacional": serie, "series_region": por_region,
            "fechas_series": {str(y): [str(x.enddate()) for x in eje[y]] for y in anios},
            "regiones": reg}


def uci(corte: dt.date) -> dict:
    c = leer("camas_dengue_diresa_diario", ["fecha"])
    c = c[c.fecha <= corte]
    nac = c.groupby("fecha")[["uci_total", "uci_ocupadas", "uci_ocupadas_dengue"]].sum().sort_index()
    med = nac.uci_total.rolling(7).median().shift(1)
    completos = nac.index[nac.uci_total >= 0.97 * med]
    dia = max(completos)
    d = c[c.fecha == dia]
    reg = {}
    for r, ds in UCI_DIRESA.items():
        x = d[d.diresa.isin(ds)]
        reg[r] = None if x.uci_total.sum() == 0 else {"pct": round(100 * x.uci_ocupadas.sum() / x.uci_total.sum(), 1),
                                                       "ocupadas": int(x.uci_ocupadas.sum()), "total": int(x.uci_total.sum()),
                                                       "ocupadas_dengue": int(x.uci_ocupadas_dengue.sum())}
    reg["Perú"] = {"pct": round(100 * nac.loc[dia, "uci_ocupadas"] / nac.loc[dia, "uci_total"], 1),
                   "ocupadas": int(nac.loc[dia, "uci_ocupadas"]), "total": int(nac.loc[dia, "uci_total"]),
                   "ocupadas_dengue": int(nac.loc[dia, "uci_ocupadas_dengue"])}
    return {"fecha": str(dia), "fecha_txt": f"{dia.day} de {MESES[dia.month - 1]}", "regiones": reg,
            "dias_descartados": [str(x) for x in nac.index if x > dia],
            "nota": "Ocupación de camas UCI por todas las causas, no solo dengue (Minsa y gobiernos regionales)."}


def precios(corte: dt.date, se) -> dict:
    s = leer("sisap_mayorista_diario", ["fecha"], desde=corte - dt.timedelta(days=420))
    p = leer("pescado_mayorista_diario", ["fecha"])
    p = p[p.mercado.isin(ps.LIMA_PESCADO)]
    fin = min(corte, s.fecha.max())
    v = ventanas(fin, se)
    P, faltan, arrastre = {}, [], []
    for n, (prod, var) in ps.SISAP.items():
        x = s[(s.producto == prod) & (s.variedad == var)]
        P[n] = {k: ps.ponderado(x[x.fecha.between(a, b)], "precio_prom", "volumen_t") for k, (a, b) in v.items()}
        for k, (a, b) in v.items():   # respaldo: portal SISAP (el parquet perdió el azúcar 2018-set 2026)
            if P[n][k] is None and n in ps.PORTAL:
                try:
                    P[n][k] = ps.ponderado(ps.portal(n, a, b), "precio_prom", "volumen_t")
                except Exception as e:
                    print(f"  {n} {a}..{b}: tampoco respondió el portal SISAP ({type(e).__name__})")
            if P[n][k] is None:   # sin transacciones en la semana: último precio de los 28 días previos (se avisa)
                prev = x[x.fecha.between(a - dt.timedelta(days=28), a - dt.timedelta(days=1))]
                if len(prev.dropna(subset=["precio_prom"])):
                    u = prev.dropna(subset=["precio_prom"]).fecha.max()
                    P[n][k] = ps.ponderado(prev[prev.fecha == u], "precio_prom", "volumen_t")
                    arrastre.append(f"{n} ({k}): precio del {u}")
    for n, esp in ps.PRODUCE.items():
        x = p[p.especie == esp]
        P[n] = {k: ps.ponderado(x[x.fecha.between(a, b)], "precio_kg", "volumen_t") for k, (a, b) in v.items()}
    faltan = sorted(f"{n} ({k})" for n in P for k in v if P[n][k] is None)
    platos = {}
    for nombre, receta in ps.RECETAS.items():
        c = {k: (None if any(P[i][k] is None for i in receta) else sum(q * P[i][k] for i, q in receta.items())) for k in v}
        ok = c["actual"] is not None and c["anio_anterior"] is not None
        platos[nombre] = {"costo": c["actual"], "var_sem": pct(c["actual"], c["anterior"]),
                          "var_anual": pct(c["actual"], c["anio_anterior"]), "postre": nombre in ps.POSTRES,
                          # aporte de cada insumo a la variación frente al año anterior (puntos porcentuales)
                          "contr": {i: 100 * q * (P[i]["actual"] - P[i]["anio_anterior"]) / c["anio_anterior"]
                                    for i, q in receta.items()} if ok else {}}
    tabla = [{"producto": ps.ETIQUETA.get(n, n), "precio": P[n]["actual"], "var_sem": pct(P[n]["actual"], P[n]["anterior"]),
              "var_anual": pct(P[n]["actual"], P[n]["anio_anterior"])} for n in ps.TABLA]
    return {"periodo": con_texto(v), "precios": P, "platos": platos, "tabla_productos": tabla, "sin_precio": faltan, "precio_arrastrado": arrastre,
            "sisap_hasta": str(s.fecha.max()), "pescado_hasta": str(p.fecha.max())}


def main(corte: dt.date, se: tuple[int, int] | None = None) -> Path:
    out = {"corte": str(corte), "modo": f"SE{se[1]:02d}-{se[0]}" if se else "semana corrida",
           "generado": dt.datetime.now().isoformat(timespec="minutes")}
    out["vias"] = vias(corte if not se else Week(*se).enddate() + dt.timedelta(days=1), se)
    out["dengue"] = dengue(corte)
    out["uci"] = uci(corte)
    out["precios"] = precios(corte if not se else Week(*se).enddate(), se)
    out["fuente_datos"] = FUENTE_DATOS
    fin = out["vias"]["periodo"]["actual"]["hasta"]
    ruta = DATA / (f"semana_{out['modo'].replace(' ', '_')}_{corte}.json" if se else f"semana_{corte}.json")
    ruta.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("ok", ruta)
    return ruta


if __name__ == "__main__":
    a = sys.argv[1:]
    se = None
    if a and a[0] == "--se":
        se, a = (int(a[1]), int(a[2])), a[3:]
    corte = dt.date.fromisoformat(a[0]) if a else dt.date.today()
    main(corte, se)
