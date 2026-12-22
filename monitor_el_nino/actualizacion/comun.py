"""Utilidades comunes de la actualización del SAE | Monitor El Niño.

Variables de entorno:
  DATAHUB_DB_URL   cadena SQLAlchemy de la base (p. ej. postgresql+psycopg2://usuario:clave@host:5432/datasae)
  MONITOR_FEN_DRY  si vale 1, no escribe en la base: deja un CSV por tabla en ./salida/
  SISAP_SCRIPTS    carpeta Scripts\\ del Monitor SISAP (lo usan los dos scripts del SISAP)
Permiso: la cuenta debe poder BORRAR filas en las 6 tablas (guardar() borra la ventana y la recarga).
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
import sys
import uuid
from pathlib import Path

import pandas as pd
import requests
from epiweeks import Week

AQUI = Path(__file__).resolve().parent


def _env_del_repositorio() -> None:
    """En el repositorio, la conexión está en su .env como DATABASE_URL; aquí se usa si no hay otra configurada."""
    env = AQUI.parents[1] / ".env"
    if os.environ.get("DATAHUB_DB_URL") or os.environ.get("DATASAE_URL") or not env.exists():
        return
    from dotenv import dotenv_values
    if url := dotenv_values(env).get("DATABASE_URL"):
        os.environ["DATAHUB_DB_URL"] = url


_env_del_repositorio()
SALIDA = AQUI / "salida"
LOG = logging.getLogger("monitor_fen")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SAE-MonitorFEN/1.0"}


# ---------------------------------------------------------------- semanas epidemiológicas
def semana_epi(fecha: dt.date) -> tuple[int, int]:
    """(año, semana) epidemiológica del Minsa (domingo a sábado; regla MMWR)."""
    w = Week.fromdate(fecha)
    return w.year, w.week


def rango_semana(anio: int, semana: int) -> tuple[dt.date, dt.date]:
    w = Week(anio, semana)
    return w.startdate(), w.enddate()


def ultima_semana_cerrada(hoy: dt.date | None = None) -> tuple[int, int]:
    """Última SE terminada (el sábado anterior o igual a ayer)."""
    hoy = hoy or dt.date.today()
    w = Week.fromdate(hoy)
    return (w - 1).year, (w - 1).week


# ---------------------------------------------------------------- escritura
def _engine():
    from sqlalchemy import create_engine
    url = os.environ.get("DATAHUB_DB_URL") or os.environ.get("DATASAE_URL")  # DATASAE_URL = la del Niñómetro
    if not url:
        raise RuntimeError("Falta la variable de entorno DATAHUB_DB_URL o DATASAE_URL (o usa MONITOR_FEN_DRY=1)")
    return create_engine(url, pool_pre_ping=True)


def guardar(df: pd.DataFrame, tabla: str, llave: list[str], borrar: tuple[str, dict]) -> int:
    """Borra y recarga la ventana revisada, en una sola transacción.

    Las tablas del DataHub tienen un id automático y NO tienen llave única (no se puede usar ON CONFLICT).
    Por eso cada script dice qué ventana bajó (`borrar` = (condición SQL con parámetros :nombre, parámetros)),
    se borran esas filas y se insertan las nuevas. `llave` solo sirve para quitar duplicados antes de insertar.
    Si la descarga viene vacía no se borra nada. En modo prueba (MONITOR_FEN_DRY=1) escribe salida/<tabla>.csv.
    """
    if df.empty:
        LOG.warning("%s: nada que guardar (no se borra nada)", tabla)
        return 0
    df = df.drop_duplicates(subset=llave, keep="last")
    where, params = borrar
    if os.environ.get("MONITOR_FEN_DRY") == "1":
        SALIDA.mkdir(exist_ok=True)
        ruta = SALIDA / f"{tabla}.csv"
        n_borr = 0
        if ruta.exists():   # igual que en la base: se borra la ventana bajada y se conserva el resto de la historia
            import re, duckdb
            viejo = pd.read_csv(ruta, low_memory=False)
            con = duckdb.connect()
            con.register("viejo", viejo)
            cond = re.sub(r":(\w+)", r"$\1", where)
            import datetime as _dt   # en el CSV las fechas son texto aaaa-mm-dd: se comparan como texto
            p_csv = {k: (v.isoformat()[:10] if isinstance(v, (_dt.date, _dt.datetime)) else v) for k, v in params.items()}
            quedan = con.execute(f"SELECT * FROM viejo WHERE NOT coalesce(({cond}), false)", p_csv).df()
            n_borr = len(viejo) - len(quedan)
            df = pd.concat([quedan, df], ignore_index=True)
        df.to_csv(ruta, index=False, encoding="utf-8")
        LOG.info("%s: modo CSV, %d filas borradas de la ventana; %d filas en total -> %s", tabla, n_borr, len(df), ruta)
        return len(df)
    from sqlalchemy import text
    eng = _engine()
    with eng.begin() as con:
        n_borr = con.execute(text(f'DELETE FROM "{tabla}" WHERE {where}'), params).rowcount
        df.to_sql(tabla, con, index=False, if_exists="append", method="multi", chunksize=1000)
    LOG.info("%s: %d filas borradas y %d insertadas", tabla, n_borr, len(df))
    return len(df)


# ---------------------------------------------------------------- historia (primera carga)
# tabla -> (columna de tiempo, primera fecha más reciente que se acepta; None = basta con que tenga filas).
# Los cálculos comparan con hace un año y los gráficos de vías empiezan en 2023: con solo los días recientes saldrían mal.
_HACE_UN_ANIO = dt.timedelta(days=400)
TABLAS_HISTORIA = {
    "vias_emergencias_diario": ("fecha_inicio", dt.date(2023, 1, 31)),
    "camas_dengue_diresa_diario": ("fecha", _HACE_UN_ANIO),
    "pescado_mayorista_diario": ("fecha", _HACE_UN_ANIO),
    "sisap_mayorista_diario": ("fecha", _HACE_UN_ANIO),
    "sisap_procedencia_mes": ("anio * 100 + mes", None),
    "dengue_sala_cdc_semanal": ("fecha_corte", None),
}


def tablas_sin_historia() -> list[str]:
    """Tablas vacías o que solo tienen los días recientes: les falta la primera carga (primera_carga.py)."""
    from sqlalchemy import text
    faltan = []
    with _engine().connect() as con:
        for tabla, (col, limite) in TABLAS_HISTORIA.items():
            primera = con.execute(text(f'SELECT min({col}) FROM "{tabla}"')).scalar()
            if isinstance(limite, dt.timedelta):
                limite = dt.date.today() - limite
            if primera is None or (limite and primera > limite):
                faltan.append(tabla)
    return faltan


# ---------------------------------------------------------------- Power BI público (publish to web)
class PowerBIPublico:
    """Cliente mínimo para informes de Power BI publicados en la web (app.powerbi.com/view?r=...).

    Pide el modelo con modelsAndExploration y consulta con querydata (el mismo mecanismo que usa el visor).
    """

    def __init__(self, url_view: str, cluster: str = "https://wabi-south-central-us-api.analysis.windows.net"):
        r = url_view.split("r=")[1].split("&")[0]
        r += "=" * (-len(r) % 4)
        self.key = json.loads(base64.b64decode(r))["k"]
        self.base = cluster.rstrip("/") + "/public/reports/"
        self.s = requests.Session()
        self.s.headers.update({**UA, "X-PowerBI-ResourceKey": self.key})
        m = self.s.get(self.base + self.key + "/modelsAndExploration?preferReadOnlySession=true", timeout=60)
        m.raise_for_status()
        mod = m.json()["models"][0]
        self.model_id, self.dataset_id = mod["id"], mod["dbName"]

    @staticmethod
    def col(src, prop, name=None):
        return {"Column": {"Expression": {"SourceRef": {"Source": src}}, "Property": prop}, "Name": name or f"{src}.{prop}"}

    @staticmethod
    def med(src, prop, name=None):
        return {"Measure": {"Expression": {"SourceRef": {"Source": src}}, "Property": prop}, "Name": name or f"{src}.{prop}"}

    @staticmethod
    def en(src, prop, valores):
        lit = lambda v: {"Literal": {"Value": v}}
        return {"Condition": {"In": {"Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": src}}, "Property": prop}}],
                                      "Values": [[lit(v)] for v in valores]}}}

    @staticmethod
    def entre_fechas(src, prop, desde: dt.date, hasta: dt.date):
        c = {"Column": {"Expression": {"SourceRef": {"Source": src}}, "Property": prop}}
        lit = lambda d: {"Literal": {"Value": f"datetime'{d.isoformat()}T00:00:00'"}}
        return {"Condition": {"And": {"Left": {"Comparison": {"ComparisonKind": 2, "Left": c, "Right": lit(desde)}},
                                       "Right": {"Comparison": {"ComparisonKind": 4, "Left": c, "Right": lit(hasta)}}}}}
    # ComparisonKind: 2 = mayor o igual, 4 = menor o igual (con 3, "menor que", se perdía el último día; 12-dic-2026)

    def consultar(self, desde_entidades: dict, select: list, where: list, maximo: int = 30000) -> pd.DataFrame:
        body = {"version": "1.0.0", "queries": [{"Query": {"Commands": [{"SemanticQueryDataShapeCommand": {
            "Query": {"Version": 2, "From": [{"Name": k, "Entity": v, "Type": 0} for k, v in desde_entidades.items()],
                      "Select": select, "Where": where},
            "Binding": {"Primary": {"Groupings": [{"Projections": list(range(len(select)))}]},
                        "DataReduction": {"DataVolume": 4, "Primary": {"Window": {"Count": maximo}}}, "Version": 1}}}]},
            "ApplicationContext": {"DatasetId": self.dataset_id}}], "cancelQueries": [], "modelId": self.model_id}
        h = {"Content-Type": "application/json;charset=UTF-8", "ActivityId": str(uuid.uuid4()), "RequestId": str(uuid.uuid4())}
        r = self.s.post(self.base + "querydata?synchronous=true", data=json.dumps(body), headers=h, timeout=180)
        r.raise_for_status()
        filas, completo = parse_dsr(r.json())
        if not completo:
            # se detiene antes de guardar(): si no, se borraría la ventana y quedaría a medias
            raise RuntimeError("Power BI devolvió un resultado incompleto; no se guardó nada (sube 'maximo' o parte la consulta)")
        return pd.DataFrame(filas)


def parse_dsr(resp: dict) -> tuple[list[dict], bool]:
    """Decodifica el formato DSR de querydata (filas comprimidas con R = repetidos y Ø = nulos)."""
    data = resp["results"][0]["result"]["data"]
    sel = [s for s in data["descriptor"]["Select"] if s]
    ds = data["dsr"]["DS"][0]
    dicts = ds.get("ValueDicts", {})
    out = []

    def walk(arr):
        schema, prev = None, []
        for row in arr:
            if "S" in row:
                schema, prev = row["S"], []
            if not schema:
                continue
            n = len(schema)
            vals = [None] * n
            R, N, C = row.get("R", 0), row.get("Ø", 0), row.get("C", [])
            ci = 0
            for k in range(n):
                if R & (1 << k):
                    vals[k] = prev[k]
                elif N & (1 << k):
                    vals[k] = None
                else:
                    v = C[ci]; ci += 1
                    dn = schema[k].get("DN")
                    if dn and isinstance(v, int) and dn in dicts:
                        v = dicts[dn][v]
                    vals[k] = v
            prev = vals
            o = {}
            for k in range(n):
                s = next((x for x in sel if x["Value"] == schema[k]["N"]), None)
                o[s["Name"] if s else schema[k]["N"]] = vals[k]
            out.append(o)

    for ph in ds.get("PH", []):
        for v in ph.values():
            if isinstance(v, list):
                walk(v)
    return out, bool(ds.get("IC", True))


def ms_a_fecha(v):
    """Power BI devuelve fechas como milisegundos desde 1970."""
    if isinstance(v, (int, float)) and v > 1e11:
        return dt.datetime.utcfromtimestamp(v / 1000).date()
    return v


# ---- Monitor SISAP: sus scripts bajan del portal; los usan sisap_mayorista_diario.py y sisap_procedencia_mes.py
POR_DEFECTO = (Path.home() / "OneDrive - apoyoconsultoria.com" / "File Server - Estudios Económicos"
               / "01. Bases de datos" / "Agropecuario" / "08. Crisis alimentaria"
               / "Abastecimiento" / "Monitor SISAP" / "Scripts")


def scripts_sisap() -> Path:
    """La variable SISAP_SCRIPTS; si no, la carpeta sisap\\ del repositorio; si no, la de la carpeta compartida."""
    copia = AQUI.parent / "sisap"
    ruta = Path(os.environ.get("SISAP_SCRIPTS") or (copia if copia.exists() else POR_DEFECTO))
    if not (ruta / "sisap_ingesta.py").exists():
        raise RuntimeError(
            f"No encuentro la ingesta del Monitor SISAP en {ruta}. "
            f"Pon la carpeta correcta en la variable SISAP_SCRIPTS.")
    if str(ruta) not in sys.path:
        sys.path.insert(0, str(ruta))
    return ruta


def carpeta_historia_sisap() -> Path:
    """Carpeta con los dos parquet del Monitor SISAP: la Data\\ vecina a sus scripts o, si no, la de la carpeta compartida."""
    scripts_sisap()
    import sisap_db as DB
    for carpeta in (Path(DB.carpeta_datos()), POR_DEFECTO.parent / "Data"):
        if all((carpeta / f).exists() for f in ("sisap_diario.parquet", "sisap_procedencia.parquet")):
            return carpeta
    raise RuntimeError(f"No encuentro la historia del SISAP (sisap_diario.parquet y sisap_procedencia.parquet) en {POR_DEFECTO.parent / 'Data'}. "
                       "Sincroniza esa carpeta o pon en la variable SISAP_SCRIPTS la ruta de Monitor SISAP\\Scripts.")


def carga_inicial_sisap(tabla: str) -> int:
    """Primera carga de UNA tabla desde el parquet del Monitor SISAP (su función sube las dos; aquí se deja pasar solo la pedida)."""
    carpeta = carpeta_historia_sisap()
    import sisap_db as DB
    guardar_db = DB.guardar
    DB.guardar = lambda df, t, *a, **k: guardar_db(df, t, *a, **k) if t == tabla else 0
    try:
        total = DB.cargar_desde_parquet(str(carpeta), log=LOG.info)
    finally:
        DB.guardar = guardar_db
    if not total.get(tabla):
        raise RuntimeError(f"{tabla}: no se encontró el parquet del Monitor SISAP")
    return total[tabla]
