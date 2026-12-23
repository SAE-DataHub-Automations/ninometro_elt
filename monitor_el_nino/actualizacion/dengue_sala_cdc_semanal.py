"""LLENA: dengue_sala_cdc_semanal (una fila por corte, semana, departamento y tipo de diagnóstico).

Dengue: casos semanales por tipo de diagnóstico, nacional y por departamento.

Fuente: CDC-Minsa, Sala situacional de enfermedades metaxénicas (app Shiny, sin API):
https://app7.dge.gob.pe/maps2/shiny_metaxenicas_web/
Se abre con un navegador sin ventana (Playwright) y se leen los datos de los gráficos ECharts.
  - ten-fig02a-echart: casos semanales por tipo de diagnóstico (CONFIRMADO, PROBABLE), 2021 en adelante.
  - Filtro de departamento: selectize "ten-fdepa-filter" + botón "ten-run". El subtítulo del gráfico dice qué
    departamento muestra ("DENGUE - PIURA"): solo se lee cuando coincide con el pedido. Si no, se detiene sin guardar.
Se guarda cada corte por separado (la sala revisa las semanas recientes: la última publicada sube ~45%
la semana siguiente). El reporte usa la PENÚLTIMA semana publicada.

Tabla: dengue_sala_cdc_semanal (sin llave única: se borra y recarga el corte bajado). Total país = departamento 'NACIONAL'.
No confundir con dengue_departamental_semana (datos abiertos).
Debe correr en una PC con salida a internet en Perú (los .gob.pe no responden desde la nube).
Uso:  python dengue_sala_cdc_semanal.py [--solo-nacional]
"""
from __future__ import annotations

import datetime as dt
import re
import sys

import pandas as pd
from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright

from comun import LOG, guardar

URL = "https://app7.dge.gob.pe/maps2/shiny_metaxenicas_web/"

JS_LEER = """() => {
  const g = id => echarts.getInstanceByDom(document.getElementById(id)).getOption();
  const o = g('ten-fig02a-echart');
  const filas = [];
  o.series.forEach(s => s.data.forEach(d => filas.push([s.name, String(d.value[0]), Number(d.value[1])])));
  return {filas: filas};
}"""

# el gráfico ya muestra el departamento pedido
JS_ES_DEPARTAMENTO = """dep => { try {
  const o = echarts.getInstanceByDom(document.getElementById('ten-fig02a-echart')).getOption();
  return (o.title || []).some(t => String(t.subtext || '').trim().toUpperCase() === 'DENGUE - ' + dep.trim().toUpperCase());
} catch(e) { return false; } }"""
INTENTOS = 3   # veces que se pide cada departamento antes de rendirse

JS_LISTO = """() => { try { const el = document.getElementById('ten-fig02a-echart');
  const i = el && window.echarts && echarts.getInstanceByDom(el); return !!(i && i.getOption().series.length); } catch(e) { return false; } }"""


def _fecha_corte(texto: str) -> tuple[dt.date | None, str]:
    m = re.search(r"Fecha de corte:\s*\*?\s*(\d{2})-(\d{2})-(\d{4})\s*\(SE\s*(\d+)\)", texto)
    if not m:
        return None, ""
    d, mth, y, se = m.groups()
    return dt.date(int(y), int(mth), int(d)), se


def revisar_suma(df: pd.DataFrame) -> None:
    """Los departamentos deben sumar el total nacional (el 22-dic-2026, exacto). Si no, alguno se leyó mal y no se guarda."""
    es_nac = df["departamento"].eq("NACIONAL")
    nac, dep = int(df.loc[es_nac, "casos"].sum()), int(df.loc[~es_nac, "casos"].sum())
    if abs(nac - dep) > 0.01 * nac:
        raise RuntimeError(f"Dengue: los departamentos suman {dep} casos y el total nacional es {nac}; no se guardó nada")


def main(solo_nacional: bool = False) -> int:
    hoy = dt.date.today()
    filas = []
    with sync_playwright() as p:
        try:   # Chromium de Playwright; si no está instalado, el Chrome de la PC
            nav = p.chromium.launch(headless=True)
        except Exception:
            nav = p.chromium.launch(headless=True, channel="chrome")
        pag = nav.new_page()
        pag.goto(URL, wait_until="domcontentloaded", timeout=120_000)
        pag.wait_for_function(JS_LISTO, timeout=120_000)
        pag.wait_for_timeout(3000)
        corte, se_corte = _fecha_corte(pag.inner_text("body"))
        if not corte:
            raise RuntimeError("No se encontró la 'Fecha de corte' en la sala")
        LOG.info("Sala de dengue: corte %s (SE %s)", corte, se_corte)

        def tomar(dep: str):
            r = pag.evaluate(JS_LEER)
            for tipo, sem, val in r["filas"]:
                a, w = sem.split("-")
                filas.append({"fecha_corte": corte, "departamento": dep, "anio": int(a), "semana": int(w),
                              "tipo_dx": tipo, "casos": int(val), "fecha_descarga": hoy})

        def elegir(dep: str):
            """Pide el departamento y espera a que el gráfico sea el suyo; si no llega, se detiene (no se guarda nada)."""
            for i in range(1, INTENTOS + 1):
                pag.evaluate("d => document.getElementById('ten-fdepa-filter').selectize.setValue(d)", dep)
                pag.wait_for_timeout(800)
                pag.click("#ten-run")
                try:
                    pag.wait_for_function(JS_ES_DEPARTAMENTO, arg=dep, timeout=45_000)
                    return
                except PlaywrightTimeout:
                    LOG.warning("%s: el gráfico no cambió en 45 s (intento %d de %d)", dep, i, INTENTOS)
            raise RuntimeError(f"Dengue: el gráfico no mostró {dep} tras {INTENTOS} intentos; no se guardó nada")

        tomar("NACIONAL")
        if not solo_nacional:
            deps = pag.evaluate("() => Object.keys(document.getElementById('ten-fdepa-filter').selectize.options)")
            deps = [d for d in deps if d and not d.isdigit() and d.upper() not in ("NACIONAL", "PERU", "PERÚ")]
            for dep in deps:
                elegir(dep)
                tomar(dep)
                LOG.info("  %s listo", dep)
        nav.close()
    df = pd.DataFrame(filas)
    if not solo_nacional:
        revisar_suma(df)
    cols = ["fecha_corte", "anio", "semana", "departamento", "tipo_dx", "casos", "fecha_descarga"]
    # Se guarda cada corte; si se vuelve a correr el mismo corte, se reemplaza solo lo que se bajó
    # (con --solo-nacional no se borran los departamentos de una corrida completa anterior).
    deps = sorted(df["departamento"].unique())
    return guardar(df[cols], "dengue_sala_cdc_semanal", ["fecha_corte", "anio", "semana", "departamento", "tipo_dx"],
                   ("fecha_corte = :corte AND departamento = ANY(:deps)", {"corte": corte, "deps": deps}))


if __name__ == "__main__":
    main(solo_nacional="--solo-nacional" in sys.argv)
