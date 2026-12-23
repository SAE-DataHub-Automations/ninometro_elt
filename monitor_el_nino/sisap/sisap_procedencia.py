# -*- coding: utf-8 -*-
"""
Ingesta de procedencia (volumen por provincia de origen) del portal SISAP.

El portal devuelve PROVINCIAS aunque el filtro se llame por departamento.
Para consolidar por region hay que saber a que departamento pertenece cada provincia, y eso
se le pregunta al propio portal: consultando un departamento a la vez, las provincias que
aparecen son las suyas. Ese mapa se construye una vez y se guarda.

Uso:
    python -I sisap_procedencia.py mapa                  # construye provincia -> departamento
    python -I sisap_procedencia.py ingesta 2019 2026     # volumen mensual por procedencia
"""
import sys, os, json, time, random, datetime as dt
import pandas as pd
from bs4 import BeautifulSoup
import importlib.util as iu

AQUI = os.path.dirname(os.path.abspath(__file__))

def _carpeta(*nombres):
    """Primera carpeta hermana que exista. Las copias del proyecto usan
    nombres distintos; resolverlo aqui deja un solo codigo para las dos."""
    for n in nombres:
        r = os.path.join(AQUI, '..', n)
        if os.path.isdir(r):
            return r
    return os.path.join(AQUI, '..', nombres[-1])


spec = iu.spec_from_file_location('ing', os.path.join(AQUI, 'sisap_ingesta.py'))
ing = iu.module_from_spec(spec); spec.loader.exec_module(ing)

MAPA = os.path.join(AQUI, 'provincia_departamento.json')
SALIDA = os.path.join(_carpeta('05. Análisis y resultados', 'Data'), 'sisap_procedencia.parquet')

DEPARTAMENTOS = {
    '010000': 'Amazonas', '020000': 'Áncash', '030000': 'Apurímac', '040000': 'Arequipa',
    '050000': 'Ayacucho', '060000': 'Cajamarca', '070000': 'Callao', '080000': 'Cusco',
    '090000': 'Huancavelica', '100000': 'Huánuco', '110000': 'Ica', '120000': 'Junín',
    '130000': 'La Libertad', '140000': 'Lambayeque', '150000': 'Lima', '160000': 'Loreto',
    '170000': 'Madre de Dios', '180000': 'Moquegua', '190000': 'Pasco', '200000': 'Piura',
    '210000': 'Puno', '220000': 'San Martín', '230000': 'Tacna', '240000': 'Tumbes',
    '250000': 'Ucayali', '510000': 'Procedencia desconocida',
}


def consultar(sesion, postID, mercado, productos, anios, meses, procedencias):
    datos = [('__ajax_carga_final', 'consulta'), ('periodicidad', 'mensual'),
             ('mercado', mercado), ('variables[]', 'volumen'),
             ('postID', postID), ('ajax', 'true')]
    datos += [('productos[]', p) for p in productos]
    datos += [('anios[]', str(a)) for a in anios]
    datos += [('meses[]', '%02d' % m) for m in meses]
    datos += [('procedencias[]', p) for p in procedencias]
    ultimo = None
    for intento in range(3):
        try:
            r = sesion.post(ing.FILTRAR, data=datos, timeout=120,
                            headers={'X-Requested-With': 'XMLHttpRequest'})
            if r.status_code != 200:
                ultimo = 'HTTP %s' % r.status_code
            elif ing.TIMEOUT_TXT.search(r.text):
                ultimo = 'timeout del portal'
            else:
                return r.text
        except Exception as e:
            ultimo = str(e)
        time.sleep(2 ** intento + random.random())
    raise ing.PortalError('fallo: %s' % ultimo)


def columnas(html):
    """Devuelve (variedades, subcolumnas, filas). La fila 3 trae 'Total' + provincias por variedad."""
    sopa = BeautifulSoup(html, 'html.parser')
    enc = [[td.get_text(strip=True) for td in tr.find_all('td')]
           for tr in sopa.find_all('tr', class_='encabezado')]
    if len(enc) < 3:
        return [], [], []
    filas = [[td.get_text(strip=True) for td in tr.find_all('td')]
             for tr in sopa.find_all('tr', class_='contenido')]
    return enc[0][1:], enc[2], filas


def construir_mapa(anios=None, log=print):
    """Una llamada por departamento; las provincias que aparecen son suyas.

    El rango de anios debe cubrir TODO el periodo que se va a ingestar: una provincia que
    solo mando carga en 2019 no aparece si el mapa se construye con 2024-2025, y termina
    cayendo en 'Sin clasificar'.
    """
    anios = anios or list(range(2019, dt.date.today().year + 1))
    sesion, postID = ing.abrir_sesion()
    # un set amplio de productos para que salga la mayor cantidad de provincias posible
    por_mercado = {}
    for cod, nom, mk in ing.PRODUCTOS:
        por_mercado.setdefault(mk, []).append(cod)
    mapa, choques = {}, []
    for dcod, dnom in DEPARTAMENTOS.items():
        vistas = set()
        for mk, prods in por_mercado.items():
            try:
                html = consultar(sesion, postID, mk, prods, anios, range(1, 13), [dcod])
            except ing.PortalError as e:
                log('  %s / %s: %s' % (dnom, mk, e)); continue
            _, sub, _ = columnas(html)
            vistas |= {s for s in sub if s and s != 'Total'}
            time.sleep(0.4 + random.random() * 0.3)
        for p in vistas:
            if p in mapa and mapa[p] != dnom:
                choques.append((p, mapa[p], dnom))
            else:
                mapa[p] = dnom
        log('  %-24s %2d provincias' % (dnom, len(vistas)))
    with open(MAPA, 'w', encoding='utf-8') as fh:
        json.dump(mapa, fh, ensure_ascii=False, indent=1, sort_keys=True)
    log('mapa -> %s  (%d provincias)' % (MAPA, len(mapa)))
    if choques:
        log('CHOQUES (una provincia en dos departamentos):')
        for c in choques:
            log('  %s: %s vs %s' % c)
    return mapa


def ingesta(ini, fin, log=print, a_base=False, a_parquet=True):
    if not os.path.exists(MAPA):
        log('falta el mapa: corre primero "python -I sisap_procedencia.py mapa"'); return
    mapa = json.load(open(MAPA, encoding='utf-8'))
    sesion, postID = ing.abrir_sesion()
    todas = list(DEPARTAMENTOS)
    filas, fallos, sin_mapa = [], [], set()
    traidos, vacios = set(), []          # (producto_cod, anio) con datos / sin datos
    for k, (cod, nom, mk) in enumerate(ing.PRODUCTOS, 1):
        for anio in range(ini, fin + 1):
            try:
                html = consultar(sesion, postID, mk, [cod], [anio], range(1, 13), todas)
            except ing.PortalError as e:
                fallos.append((nom, anio, str(e))); continue
            vars_, sub, fs = columnas(html)
            if not vars_:
                # puede ser que ese anio no tenga datos, o un fallo silencioso del
                # portal: se registra y NO se borra lo que ya hubiera guardado
                vacios.append((nom, anio))
                continue
            traidos.add((cod, anio))
            # la i-esima aparicion de 'Total' abre el bloque de la variedad i
            bloques, actual = [], None
            for i, s in enumerate(sub):
                if s == 'Total':
                    actual = []; bloques.append(actual)
                elif actual is not None:
                    actual.append((i, s))
            for f in fs:
                m = f[0].strip()
                # OJO: el portal usa SEP en vista mensual y SET en otras vistas. Aceptar ambos.
                MESES = {'ENE': 1, 'FEB': 2, 'MAR': 3, 'ABR': 4, 'MAY': 5, 'JUN': 6, 'JUL': 7,
                         'AGO': 8, 'SET': 9, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DIC': 12}
                mes = MESES.get(m[:3].upper())
                if mes is None:
                    continue
                try:
                    a = int(m[-4:])
                except ValueError:
                    continue
                v = f[1:]
                for bi, bloque in enumerate(bloques):
                    if bi >= len(vars_):
                        break
                    for idx, prov in bloque:
                        val = ing.num(v[idx]) if idx < len(v) else None
                        if val is None:
                            continue
                        dep = mapa.get(prov)
                        if dep is None:
                            sin_mapa.add(prov)
                        filas.append(dict(anio=a, mes=mes, mercado_cod=mk,
                                          producto_cod=cod, producto=nom,
                                          variedad=vars_[bi].strip(), provincia=prov,
                                          region=dep or 'Sin clasificar', volumen_t=val))
            time.sleep(0.5 + random.random() * 0.3)
        log('  [%2d/%2d] %-22s' % (k, len(ing.PRODUCTOS), nom))
    df = pd.DataFrame(filas)
    if df.empty:
        log('no vino ninguna fila; no se toca el parquet')
        if fallos:
            log('FALLOS (%d): %s' % (len(fallos), fallos[:5]))
        return df
    log('traido: %d filas | %d productos | %d provincias | %d regiones'
        % (len(df), df.producto.nunique(), df.provincia.nunique(), df.region.nunique()))
    if sin_mapa:
        log('provincias SIN mapear (%d): %s' % (len(sin_mapa), sorted(sin_mapa)))
    if vacios:
        log('sin datos (%d): %s' % (len(vacios), vacios[:8]))
    if fallos:
        log('FALLOS (%d): %s' % (len(fallos), fallos[:5]))

    if a_base:
        # La ventana que se declara es la de los anios pedidos: se borran y recargan
        # enteros, igual que la fusion por bloque hace en el parquet.
        import sisap_db as DB
        envio = df.copy()
        envio['fecha_descarga'] = dt.date.today()
        cols = ['anio', 'mes', 'mercado_cod', 'producto_cod', 'producto', 'variedad',
                'provincia', 'region', 'volumen_t', 'fecha_descarga']
        DB.guardar(envio[cols], DB.PROCEDENCIA, DB.LLAVE_PROC,
                   ('anio >= :ini AND anio <= :fin', {'ini': ini, 'fin': fin}), log=log)

    if not a_parquet:
        return df

    ruta = os.path.abspath(SALIDA)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)

    # Fusion por bloque: se reemplaza (producto, anio) solo donde hubo datos nuevos.
    if os.path.exists(ruta):
        hist = pd.read_parquet(ruta)
        bk = ruta.replace('.parquet', '_%s.parquet' % dt.date.today().isoformat())
        if not os.path.exists(bk):
            hist.to_parquet(bk, index=False)
            log('respaldo -> %s' % os.path.basename(bk))
        antes = len(hist)
        clave = list(zip(hist.producto_cod.astype(str), hist.anio.astype(int)))
        queda = [k not in traidos for k in clave]
        hist = hist[pd.Series(queda, index=hist.index)]
        log('bloques reemplazados: %d (producto, anio) | filas conservadas: %d de %d'
            % (len(traidos), len(hist), antes))
        df = pd.concat([hist, df], ignore_index=True)

    df = df.sort_values(['producto', 'anio', 'mes', 'provincia']).reset_index(drop=True)
    tmp = ruta + '.tmp'
    df.to_parquet(tmp, index=False)
    os.replace(tmp, ruta)
    leido = pd.read_parquet(ruta)
    log('guardado -> %s  (%d filas, releidas %d)' % (ruta, len(df), len(leido)))
    return df


if __name__ == '__main__':
    modo = sys.argv[1] if len(sys.argv) > 1 else 'mapa'
    if modo == 'mapa':
        construir_mapa()
    elif modo == 'ingesta':
        args = [a for a in sys.argv[2:] if not a.startswith('--')]
        band = [a for a in sys.argv[2:] if a.startswith('--')]
        a_base = '--sql' in band
        a_parquet = ('--parquet' in band) or not a_base
        ingesta(int(args[0]) if len(args) > 0 else 2019,
                int(args[1]) if len(args) > 1 else dt.date.today().year,
                a_base=a_base, a_parquet=a_parquet)
    else:
        print('modo no reconocido')
        print('  python sisap_procedencia.py mapa')
        print('  python sisap_procedencia.py ingesta [desde] [hasta]   '
              '# fusiona: no borra los anios que no pide')
        print('  ... --sql        carga en el DataHub en vez del parquet')
        print('  ... --sql --parquet   ambos destinos')
