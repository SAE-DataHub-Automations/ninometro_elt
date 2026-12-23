# -*- coding: utf-8 -*-
"""
Ingesta DIARIA de precios y volumenes del portal SISAP (MIDAGRI), mercados mayoristas de Lima.

Se guarda a nivel DIA y VARIEDAD, que es el grano mas fino que publica el portal. Las semanas
se arman despues, de lunes a domingo, en el momento de calcular. Razones:
  - "la semana del 12 al 18" es lo que la gente entiende; el corte del portal (miercoles a
    martes) es arbitrario y confunde en un informe.
  - Permite medir en t/DIA en vez de t/semana: una semana con feriado tiene menos dias de
    reporte y como total parece una caida de abastecimiento cuando no lo es.
  - Permite aplicar una regla de cobertura (excluir lo que
    tenga menos de 75% de dias reportados), que con datos semanales no se puede.
  - El desplazamiento interanual de 364 dias cae exacto en el mismo dia de la semana.

Uso:
    python -I sisap_ingesta.py prueba                 # tajada chica, no escribe
    python -I sisap_ingesta.py backfill 2015 2026     # corrida larga inicial
    python -I sisap_ingesta.py semanal                # trae los dias que falten (parquet)
    python -I sisap_ingesta.py semanal --sql          # ... y los carga al DataHub
    python -I sisap_ingesta.py semanal --sql --parquet  # ambos destinos

Reglas que no se rompen:
  - Agregar SIEMPRE todas las variedades; nunca leer solo la primera columna.
  - '...' es dato faltante, nunca cero.
  - El mensaje de timeout del portal llega con HTTP 200: detectarlo como error.
  - Toda ausencia tiene que quedar listada en la salida, nunca asumida.
"""
import sys, os, re, time, random, datetime as dt
import requests
from bs4 import BeautifulSoup
import pandas as pd

BASE = 'http://sistemas.midagri.gob.pe/sisap/portal2/mayorista/'
FILTRAR = BASE + 'resumenes/filtrar'
TIMEOUT_TXT = re.compile(r'excedido el tiempo', re.I)
AQUI = os.path.dirname(os.path.abspath(__file__))

def _carpeta(*nombres):
    """Primera carpeta hermana que exista. Las copias del proyecto usan
    nombres distintos; resolverlo aqui deja un solo codigo para las dos."""
    for n in nombres:
        r = os.path.join(AQUI, '..', n)
        if os.path.isdir(r):
            return r
    return os.path.join(AQUI, '..', nombres[-1])



SALIDA = os.environ.get('SISAP_PARQUET',
                        os.path.join(_carpeta('05. Análisis y resultados', 'Data'),
                                     'sisap_diario.parquet'))

MERCADOS = {
    '15011501': 'Gran Mercado Mayorista de Lima',
    '15011502': 'Mercado Mayorista Nro 2 - Frutas',
    '15013405': 'Mercado Cooperativa de Platanos',
    '15013704': 'Mercado de Productores Santa Anita',
    '15010106': 'Mercado Mayorista de Aves Vivas',
    '15011506': 'Mercado Mayorista de Cereales, Legumbres y Oleaginosas',
}

PRODUCTOS = [
    ('0403', 'Choclo',              '15011501'),
    ('0228', 'Tomate',              '15011501'),
    ('0101', 'Camote',              '15011501'),
    ('0104', 'Papa',                '15011501'),
    ('0212', 'Cebolla',             '15011501'),
    ('0301', 'Arveja grano verde',  '15011501'),
    ('0202', 'Aji fresco',          '15011501'),
    ('0203', 'Aji seco',            '15011501'),
    ('0102', 'Olluco',              '15011501'),
    ('0231', 'Zapallo',             '15011501'),
    ('0105', 'Yuca',                '15011501'),
    ('0230', 'Zanahoria',           '15011501'),
    ('0204', 'Ajo',                 '15011501'),
    ('0209', 'Beterraga',           '15011501'),
    ('0220', 'Lechuga',             '15011501'),
    ('0611', 'Limon',               '15011501'),
    ('0622', 'Naranja',             '15011502'),
    ('0614', 'Mandarina',           '15011502'),
    ('0617', 'Manzana',             '15011502'),
    ('0627', 'Papaya',              '15011502'),
    ('0637', 'Uva',                 '15011502'),
    ('0626', 'Palta',               '15011502'),
    ('0615', 'Mango',               '15011502'),
    ('0628', 'Pina',                '15011502'),
    ('0629', 'Platano',             '15013405'),
    ('1301', 'Pollo',               '15010106'),
    ('1105', 'Huevos',              '15013704'),
    ('0401', 'Arroz',               '15013704'),
    ('1010', 'Fideos',              '15013704'),
    ('1011', 'Harina',              '15013704'),
    ('1005', 'Azucar comercial',    '15013704'),
    ('1001', 'Aceite',              '15013704'),
    ('1104', 'Leche',               '15013704'),
    ('0501', 'Frijol grano seco',   '15013704'),
    ('0502', 'Garbanzo grano seco', '15013704'),
    ('0504', 'Lenteja grano seco',  '15013704'),
    ('0506', 'Pallar grano seco',   '15013704'),
    # Mercado de cereales, legumbres y oleaginosas. Solo publica estos dos, sin volumen
    # y dos dias por semana (nunca falta una semana desde mar-2024).
    ('1018', 'Aceituna botija',     '15011506'),
]

RE_FECHA = re.compile(r'^(\d{2})/(\d{2})/(\d{4})$')


class PortalError(RuntimeError):
    pass


def abrir_sesion():
    s = requests.Session()
    s.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; SAE-ingesta/2.0)'})
    r = s.get(BASE, timeout=60)
    r.raise_for_status()
    # El portal sirve los atributos SIN comillas: <input type=hidden name=postID value=abc123>
    m = re.search(r"""name=['"]?postID['"]?\s+value=['"]?([0-9a-zA-Z]+)""", r.text) or \
        re.search(r"""value=['"]?([0-9a-zA-Z]+)['"]?\s+name=['"]?postID""", r.text)
    if not m:
        raise PortalError('no se encontro postID en la pagina del portal')
    return s, m.group(1)


def num(x):
    """'...', '-', '' y s/d son faltantes, NO ceros."""
    if x is None:
        return None
    t = str(x).strip().replace(',', '')
    if t in ('', '...', '-', 's/d', 'S/D'):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def consultar(sesion, postID, mercado, producto, desde, hasta, reintentos=3):
    datos = [('__ajax_carga_final', 'consulta'), ('periodicidad', 'intervalo'),
             ('desde', desde.strftime('%d/%m/%Y')), ('hasta', hasta.strftime('%d/%m/%Y')),
             ('mercado', mercado), ('productos[]', producto),
             ('variables[]', 'volumen'), ('variables[]', 'precio_prom'),
             ('postID', postID), ('ajax', 'true')]
    ultimo = None
    for intento in range(reintentos):
        try:
            r = sesion.post(FILTRAR, data=datos, timeout=180,
                            headers={'X-Requested-With': 'XMLHttpRequest'})
            if r.status_code != 200:
                ultimo = 'HTTP %s' % r.status_code
            elif TIMEOUT_TXT.search(r.text):
                ultimo = 'timeout del portal (HTTP 200)'
            else:
                return r.text
        except requests.RequestException as e:
            ultimo = str(e)
        time.sleep(2 ** intento + random.random())
    raise PortalError('fallo tras %d intentos: %s' % (reintentos, ultimo))


def parsear(html, mercado, cod, nombre):
    sopa = BeautifulSoup(html, 'html.parser')
    enc = [[td.get_text(strip=True) for td in tr.find_all('td')]
           for tr in sopa.find_all('tr', class_='encabezado')]
    if len(enc) < 2:
        return []
    variedades = enc[0][1:]
    filas = []
    for tr in sopa.find_all('tr', class_='contenido'):
        c = [td.get_text(strip=True) for td in tr.find_all('td')]
        if not c:
            continue
        m = RE_FECHA.match(c[0])
        if not m:
            continue
        fecha = dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        v = c[1:]
        for i, var in enumerate(variedades):
            vol = num(v[2 * i]) if 2 * i < len(v) else None
            pre = num(v[2 * i + 1]) if 2 * i + 1 < len(v) else None
            if vol is None and pre is None:
                continue
            filas.append(dict(fecha=fecha, mercado_cod=mercado,
                              mercado=MERCADOS.get(mercado, mercado),
                              producto_cod=cod, producto=nombre, variedad=var.strip(),
                              volumen_t=vol, precio_prom=pre))
    return filas


def traer(sesion, postID, desde, hasta, productos=PRODUCTOS, trozo_anios=3, pausa=0.7, log=print):
    """Trae por trozos de `trozo_anios` para no gatillar el timeout del portal."""
    todo, fallos = [], []
    for k, (cod, nom, mk) in enumerate(productos, 1):
        n = 0
        a = desde
        while a <= hasta:
            b = min(dt.date(a.year + trozo_anios - 1, 12, 31), hasta)
            try:
                f = parsear(consultar(sesion, postID, mk, cod, a, b), mk, cod, nom)
                todo.extend(f); n += len(f)
            except PortalError as e:
                fallos.append((cod, nom, str(a), str(b), str(e)))
                log('  [%2d/%2d] %-22s %s a %s  FALLO: %s' % (k, len(productos), nom, a, b, e))
            time.sleep(pausa + random.random() * 0.4)
            a = dt.date(b.year + 1, 1, 1)
        log('  [%2d/%2d] %-22s %6d filas' % (k, len(productos), nom, n))
    return pd.DataFrame(todo), fallos


def validar(df, log=print):
    avisos = []
    if df.empty:
        return ['el resultado esta vacio']
    dup = df.duplicated(subset=['fecha', 'mercado_cod', 'producto_cod', 'variedad'])
    if dup.any():
        avisos.append('%d filas duplicadas por (fecha, mercado, producto, variedad)' % dup.sum())
    f = pd.to_datetime(df.fecha)
    for (nom,), g in df.groupby(['producto']):
        gf = pd.to_datetime(g.fecha)
        for anio, ga in gf.groupby(gf.dt.year):
            dias = ga.dt.date.nunique()
            esperado = 366 if anio % 4 == 0 else 365
            if anio == dt.date.today().year:
                esperado = dt.date.today().timetuple().tm_yday
            if dias < esperado * 0.75:
                avisos.append('%s %d: solo %d de %d dias (%.0f%%)'
                              % (nom, anio, dias, esperado, dias / esperado * 100))
    sin_vol = df.groupby('producto').volumen_t.apply(lambda s: s.notna().sum() == 0)
    for p in sin_vol[sin_vol].index:
        avisos.append('%s: el portal no reporta volumen, solo precio' % p)
    return avisos


def guardar(df, ruta=SALIDA, log=print):
    ruta = os.path.abspath(ruta)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    if os.path.exists(ruta):
        bk = ruta.replace('.parquet', '_%s.parquet' % dt.date.today().isoformat())
        if not os.path.exists(bk):
            pd.read_parquet(ruta).to_parquet(bk, index=False)
            log('respaldo -> %s' % bk)
    tmp = ruta + '.tmp'
    df.to_parquet(tmp, index=False)
    os.replace(tmp, ruta)
    leido = pd.read_parquet(ruta)
    log('guardado -> %s  (%d filas, releidas %d)' % (ruta, len(df), len(leido)))
    return leido


def a_sql(df, desde, hasta, log=print):
    """Manda el tramo bajado a sisap_mayorista_diario, borrando y recargando la ventana.

    Las columnas y su orden son los que ya tiene la tabla. `fecha_descarga` deja
    constancia de cuando se bajo, que es lo unico que no viene del portal.
    """
    import sisap_db as DB
    if df is None or df.empty:
        log('no vino nada del portal: no se toca la base')
        return 0
    envio = df.copy()
    envio['fecha'] = pd.to_datetime(envio.fecha).dt.date
    envio['fecha_descarga'] = dt.date.today()
    cols = ['fecha', 'mercado_cod', 'mercado', 'producto_cod', 'producto', 'variedad',
            'precio_prom', 'volumen_t', 'fecha_descarga']
    return DB.guardar(envio[cols], DB.DIARIO, DB.LLAVE_DIARIO,
                      ('fecha >= :desde AND fecha <= :hasta',
                       {'desde': desde, 'hasta': hasta}), log=log)


def main():
    modo = sys.argv[1] if len(sys.argv) > 1 else 'prueba'
    banderas = [a for a in sys.argv[2:] if a.startswith('--')]
    a_base = '--sql' in banderas
    # con --sql el parquet solo se escribe si se pide; sin --sql, siempre (como hasta hoy)
    a_parquet = ('--parquet' in banderas) or not a_base
    sesion, postID = abrir_sesion()
    print('sesion abierta, postID=%s' % postID)
    hoy = dt.date.today()

    if modo == 'prueba':
        prods = [p for p in PRODUCTOS if p[0] in ('0228', '0403', '0212', '0622', '1301')]
        df, fallos = traer(sesion, postID, dt.date(2015, 1, 1), dt.date(2015, 12, 31), prods)
        df2, _ = traer(sesion, postID, dt.date(hoy.year, 1, 1), hoy, prods)
        df = pd.concat([df, df2], ignore_index=True)
        print('\nfilas: %d | productos: %d | variedades: %d' % (len(df), df.producto.nunique(),
                                                                df.variedad.nunique()))
        f = pd.to_datetime(df.fecha)
        print(df.assign(anio=f.dt.year).groupby(['producto', 'anio']).agg(
            dias=('fecha', 'nunique'), var=('variedad', 'nunique'),
            vol=('volumen_t', lambda s: s.notna().sum()),
            pre=('precio_prom', lambda s: s.notna().sum())).to_string())
        for a in validar(df):
            print('AVISO:', a)
        if fallos:
            print('FALLOS:', fallos)
        print('\n(prueba: no se escribio nada)')
        return

    if modo == 'backfill':
        ini = int(sys.argv[2]) if len(sys.argv) > 2 else 2015
        fin = int(sys.argv[3]) if len(sys.argv) > 3 else hoy.year
        print('backfill diario %d-%d, %d productos' % (ini, fin, len(PRODUCTOS)))
        t0 = time.time()
        df, fallos = traer(sesion, postID, dt.date(ini, 1, 1), min(dt.date(fin, 12, 31), hoy))
        print('\nterminado en %.1f min' % ((time.time() - t0) / 60))
        for a in validar(df):
            print('AVISO:', a)
        if fallos:
            print('FALLOS (%d):' % len(fallos))
            for f in fallos:
                print('  ', f)
        guardar(df)
        return

    if modo == 'semanal':
        print('destino: %s%s' % ('base' if a_base else '', ' parquet' if a_parquet else ''))

        # Desde cuando pedir. Con --sql manda la tabla; si no, el parquet.
        if a_base:
            import sisap_db as DB
            ult = DB.ultima_fecha()
            if ult is None:
                desde = dt.date(2015, 1, 1)
                print('la tabla esta vacia: carga completa desde %s' % desde)
            else:
                desde = ult - dt.timedelta(days=14)
                print('ultimo dia en la tabla: %s | trayendo desde %s' % (ult, desde))
        else:
            if not os.path.exists(SALIDA):
                print('no existe %s: corre primero el backfill' % SALIDA)
                return
            ult = pd.to_datetime(pd.read_parquet(SALIDA).fecha).max().date()
            desde = ult - dt.timedelta(days=14)
            print('ultimo dia en el parquet: %s | trayendo desde %s' % (ult, desde))

        df, fallos = traer(sesion, postID, desde, hoy)
        if fallos:
            print('FALLOS:', fallos)
        if df is None or df.empty:
            # el portal fallando devuelve vacio: no hay que borrar ninguna ventana
            print('el portal no devolvio nada; no se escribe en ningun destino')
            return

        if a_base:
            a_sql(df, desde, hoy)

        if a_parquet:
            if not os.path.exists(SALIDA):
                print('no existe %s: no se escribe el parquet' % SALIDA)
            else:
                hist = pd.read_parquet(SALIDA)
                nuevo = pd.concat([hist, df], ignore_index=True).drop_duplicates(
                    subset=['fecha', 'mercado_cod', 'producto_cod', 'variedad'], keep='last')
                agregados = pd.to_datetime(nuevo.fecha).dt.date.nunique() - \
                    pd.to_datetime(hist.fecha).dt.date.nunique()
                print('dias nuevos: %d | ultimo dia ahora: %s'
                      % (agregados, pd.to_datetime(nuevo.fecha).max().date()))
                for a in validar(nuevo):
                    print('AVISO:', a)
                guardar(nuevo)
        return

    print('modo no reconocido: %s' % modo)


if __name__ == '__main__':
    main()
