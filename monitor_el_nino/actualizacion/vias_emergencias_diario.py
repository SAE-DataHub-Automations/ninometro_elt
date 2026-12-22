"""LLENA: vias_emergencias_diario (una fila por emergencia vial).

Vías: una fila por emergencia en la red vial nacional, desde el Excel de "Gestión de reportes" del visor de Provías.

Fuente: Provías Nacional, Visor de Emergencias Viales. Excel por GET directo, sin sesión:
  https://wsgcv.proviasnac.gob.pe/emergenciavial/EmergenciaVial/ReportToPdfDeExcel?fechaInicio=dd/mm/aaaa
      &fechaFin=dd/mm/aaaa&idDepartamento=&idTipoEmergencia=&idTipoAdministracion=1_2_3_4_5_6_7
      &incluirFen=0|1&incluirFenPreven=0|1
  Trae las emergencias que EMPEZARON en el rango (fecha de inicio), con fecha de FIN (vacía si sigue activa),
  departamento/provincia/distrito, ruta, tipo de infraestructura y de emergencia, transitabilidad inicial y actual,
  longitud afectada, coordenadas y tipo de administración. CODIGO = IdEmergenciaVial de los endpoints JSON.
Por qué el Excel y no el JSON (emergenciaAlDiaFechaTipoEmergencia): el JSON corta el último día del rango a las
  00:00 y deja fuera las emergencias de ese día registradas más tarde (SE48-2026: 38 en el JSON, 40 en el Excel;
  las dos que faltan, 24882 y 24883 de Piura, empezaron el 5-dic y el JSON no las cuenta en ninguna semana).

Marcas (el Excel no las trae; salen de bajarlo con tres combinaciones de filtros, todas las administraciones):
  fen            daño atribuido al FEN: aparece con incluirFen=1 y no con incluirFen=0 (sin prevención en ambos).
  prevencion_fen obra preventiva FEN: aparece solo con incluirFenPreven=1.
  disturbio      tipos 50, 59, 62 y 22 (disturbios sociales, terceros, vandalismo).
  nueva_reporte  definición del reporte: NOT prevencion_fen AND NOT disturbio (con daño FEN incluido).
Activa = fecha_fin vacía (ya no se usa vias_emergencias_activas).

Tabla: vias_emergencias_diario (sin llave única: se borran y recargan las emergencias con fecha_inicio en la ventana).
Uso:  python vias_emergencias_diario.py [desde aaaa-mm-dd] [hasta aaaa-mm-dd]
      sin argumentos: últimos 120 días hasta hoy (para recoger fechas de fin y revisiones de Provías).
      primera carga: python vias_emergencias_diario.py 2023-01-01
Debe correr en una PC con salida a internet en Perú.
"""
from __future__ import annotations

import datetime as dt
import io
import re
import sys
import unicodedata

import pandas as pd
import requests

from comun import LOG, UA, guardar

BASE = "https://wsgcv.proviasnac.gob.pe/emergenciavial/EmergenciaVial/"
ADMIN = "1_2_3_4_5_6_7"   # todas las administraciones (concesionadas incluidas)
TIPOS_DISTURBIO = {50, 59, 62, 22}
DIAS_POR_DEFECTO = 120
DEPTOS = ["AMAZONAS", "ANCASH", "APURIMAC", "AREQUIPA", "AYACUCHO", "CAJAMARCA", "CALLAO", "CUSCO", "HUANCAVELICA",
          "HUANUCO", "ICA", "JUNIN", "LA LIBERTAD", "LAMBAYEQUE", "LIMA", "LORETO", "MADRE DE DIOS", "MOQUEGUA",
          "PASCO", "PIURA", "PUNO", "SAN MARTIN", "TACNA", "TUMBES", "UCAYALI"]
COLS = {"CODIGO": "id_emergencia", "INICIO": "fecha_inicio", "FIN": "fecha_fin", "DEPARTAMENTO": "departamento",
        "PROVINCIA": "provincia", "DISTRITO": "distrito", "RUTA": "ruta", "TIPO DE INFRAESTRUCTURA": "tipo_infraestructura",
        "TIPO EMERGENCIA": "tipo_emergencia", "TRANSITABILIDAD INICIAL": "transitabilidad_inicial",
        "TRANSITABILIDAD ACTUAL": "transitabilidad_actual", "TIPO ADM.": "tipo_admin",
        "LONGITUD METROS": "longitud_afectada_m", "LATITUD": "latitud", "LONGITUD": "longitud"}


def _clave(t) -> str:
    """Solo letras ASCII. El servidor manda las tildes y eñes como U+FFFD: se quitan de ambos lados al comparar."""
    t = unicodedata.normalize("NFKD", str(t).upper())
    return re.sub(r"[^A-Z]", "", "".join(ch for ch in t if ord(ch) < 128))


DEPTO_POR_CLAVE = {_clave(d): d for d in DEPTOS}
ADMIN_POR_CLAVE = {_clave(a): a for a in ["CNS", "ADM. DIRECTA", "CONCESIÓN", "SIN TIPO", "CONVENIO", "REHABILITACIÓN / OBRA"]}


def _s():
    s = requests.Session()
    s.headers.update({**UA, "Referer": BASE.replace("EmergenciaVial/", "")})
    return s


def tipos_disturbio(s) -> set[str]:
    r = s.get(BASE + "GetTipoEmergenciaPorRangoFecha", params={"fechaIni": "", "fechaFin": ""}, timeout=90)
    r.raise_for_status()
    cat = {int(t["value"]): t["text"] for t in r.json()["data"]}
    if not TIPOS_DISTURBIO <= set(cat):
        raise RuntimeError("El catálogo de tipos de emergencia cambió: revisar TIPOS_DISTURBIO")
    return {_clave(cat[i]) for i in TIPOS_DISTURBIO}


def excel(s, desde: dt.date, hasta: dt.date, fen: int, prev: int) -> pd.DataFrame:
    p = {"fechaInicio": desde.strftime("%d/%m/%Y"), "fechaFin": hasta.strftime("%d/%m/%Y"), "idDepartamento": "",
         "idTipoEmergencia": "", "idTipoAdministracion": ADMIN, "incluirFen": fen, "incluirFenPreven": prev}
    r = s.get(BASE + "ReportToPdfDeExcel", params=p, timeout=300)
    r.raise_for_status()
    raw = pd.read_excel(io.BytesIO(r.content), header=None)
    fila = raw.index[raw.iloc[:, 1].astype(str).str.strip().eq("CODIGO")]
    if len(fila) == 0:
        raise RuntimeError("El Excel de Provías cambió de formato (no se encontró la fila de títulos CODIGO)")
    df = raw.iloc[fila[0] + 1:].copy()
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in raw.iloc[fila[0]]]
    return df[pd.to_numeric(df["CODIGO"], errors="coerce").notna()]


def ventana(s, desde: dt.date, hasta: dt.date, disturbio: set[str]) -> pd.DataFrame:
    base = excel(s, desde, hasta, 1, 1)                                  # todo: con daño FEN y con prevención
    ids_rep = set(excel(s, desde, hasta, 1, 0)["CODIGO"].astype(int))   # sin prevención
    ids_sin_fen = set(excel(s, desde, hasta, 0, 0)["CODIGO"].astype(int))
    faltan = ids_rep - set(base["CODIGO"].astype(int))
    if faltan:
        raise RuntimeError(f"{desde}–{hasta}: {len(faltan)} emergencias sin prevención no salen en el Excel completo")
    df = base[[c for c in COLS if c in base.columns]].rename(columns=COLS)
    df["id_emergencia"] = df["id_emergencia"].astype(int)
    for c in ("fecha_inicio", "fecha_fin"):
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.date
        df[c] = df[c].where(df[c].notna(), None)
    for c in ("latitud", "longitud", "longitud_afectada_m"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["departamento"] = [DEPTO_POR_CLAVE.get(_clave(d), d) for d in df["departamento"]]
    df["tipo_admin"] = [ADMIN_POR_CLAVE.get(_clave(a), a) for a in df["tipo_admin"]]
    hoy = dt.date.today()
    df["duracion_dias"] = [((f or hoy) - i).days if i else None for i, f in zip(df.fecha_inicio, df.fecha_fin)]
    df["prevencion_fen"] = ~df.id_emergencia.isin(ids_rep)
    df["fen"] = df.id_emergencia.isin(ids_rep) & ~df.id_emergencia.isin(ids_sin_fen)
    df["disturbio"] = [_clave(t) in disturbio for t in df["tipo_emergencia"]]
    df["nueva_reporte"] = ~df.prevencion_fen & ~df.disturbio
    fuera = ~df.fecha_inicio.between(desde, hasta)
    if fuera.any():   # el reporte es por fecha de inicio; por si el visor agrega activas de antes
        LOG.info("%s–%s: %d emergencias con inicio fuera del rango, se descartan", desde, hasta, int(fuera.sum()))
        df = df[~fuera]
    df["fecha_descarga"] = hoy
    return df


def main(desde: dt.date | None = None, hasta: dt.date | None = None) -> int:
    hasta = hasta or dt.date.today()
    desde = desde or hasta - dt.timedelta(days=DIAS_POR_DEFECTO)
    s = _s()
    disturbio = tipos_disturbio(s)
    trozos, d0 = [], desde
    while d0 <= hasta:   # un mes por consulta
        d1 = min((d0.replace(day=1) + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1), hasta)
        t = ventana(s, d0, d1, disturbio)
        LOG.info("%s–%s: %d emergencias, %d del reporte (sin prevención ni disturbios)", d0, d1, len(t),
                 int(t.nueva_reporte.sum()))
        trozos.append(t)
        d0 = d1 + dt.timedelta(days=1)
    df = pd.concat(trozos, ignore_index=True)
    orden = ["id_emergencia", "fecha_inicio", "fecha_fin", "duracion_dias", "departamento", "provincia", "distrito",
             "ruta", "tipo_infraestructura", "tipo_emergencia", "transitabilidad_inicial", "transitabilidad_actual",
             "tipo_admin", "longitud_afectada_m", "fen", "prevencion_fen", "disturbio", "nueva_reporte",
             "latitud", "longitud", "fecha_descarga"]
    return guardar(df[orden], "vias_emergencias_diario", ["id_emergencia"],
                   ("fecha_inicio BETWEEN :desde AND :hasta", {"desde": desde, "hasta": hasta}))


if __name__ == "__main__":
    main(*[dt.date.fromisoformat(x) for x in sys.argv[1:3]])
