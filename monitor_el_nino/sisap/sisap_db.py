# -*- coding: utf-8 -*-
"""Acceso a las tablas del SAE DataHub donde vive el Monitor SISAP.

    sisap_mayorista_diario   precio y volumen diarios por mercado, producto y variedad
    sisap_procedencia_mes    volumen mensual por provincia de origen

Variables de entorno:
    DATAHUB_DB_URL   cadena SQLAlchemy de la base. Tambien se acepta DATASAE_URL, que es
                     la que ya usa la actualizacion del Monitor El Niño.
    SISAP_SQL_DRY=1  no escribe en la base: deja un CSV por tabla en Salida SQL\\.
                     Tambien se acepta MONITOR_FEN_DRY=1, por costumbre de ese proyecto.

POR QUE SE BORRA Y SE RECARGA LA VENTANA
Las dos tablas tienen un id automatico y ningun indice unico sobre la llave natural, asi
que `ON CONFLICT` no es posible. Cada corrida declara que ventana bajo, se borran esas
filas y se insertan las nuevas, todo en una transaccion. Eso ademas es lo correcto para
esta fuente: si el portal deja de reportar un dia que antes reportaba, esa fila tiene que
desaparecer, no quedarse congelada.
"""
import datetime as dt
import os

import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))


def carpeta_datos():
    """Donde viven los parquet, sin depender de en que copia estemos.

    El nombre de la carpeta cambia segun la copia.
    """
    for nombre in ('05. Análisis y resultados', 'Data'):
        ruta = os.path.join(AQUI, '..', nombre)
        if os.path.isdir(ruta):
            return ruta
    return os.path.join(AQUI, '..', 'Data')      # si no existe ninguna, se creara esta


SALIDA_CSV = os.path.join(carpeta_datos(), 'Salida SQL')

DIARIO = 'sisap_mayorista_diario'
PROCEDENCIA = 'sisap_procedencia_mes'

# llave natural de cada tabla: no esta declarada en la base, pero los datos la cumplen
# (0 duplicados en 469.795 filas al 21-dic-2026) y sirve para limpiar antes de insertar
LLAVE_DIARIO = ['fecha', 'mercado_cod', 'producto_cod', 'variedad']
LLAVE_PROC = ['anio', 'mes', 'mercado_cod', 'producto_cod', 'variedad', 'provincia']


def en_seco():
    return os.environ.get('SISAP_SQL_DRY') == '1' or os.environ.get('MONITOR_FEN_DRY') == '1'


def _url():
    url = os.environ.get('DATAHUB_DB_URL') or os.environ.get('DATASAE_URL')
    if not url:
        raise RuntimeError(
            'Falta DATAHUB_DB_URL (o DATASAE_URL) con la cadena de conexion. '
            'Para probar sin base: SISAP_SQL_DRY=1')
    return url


def motor():
    from sqlalchemy import create_engine
    return create_engine(_url(), pool_pre_ping=True)


def leer(sql, params=None):
    """SELECT a DataFrame. Lanza si no hay conexion: leer sin base no tiene sentido."""
    from sqlalchemy import text
    with motor().connect() as con:
        return pd.read_sql_query(text(sql), con, params=params or {})


def hay_datos(tabla):
    """True si la tabla tiene al menos una fila. Sirve para decidir si todavia hay que
    leer del parquet durante la migracion."""
    try:
        return int(leer('SELECT count(*) AS n FROM "%s"' % tabla).n.iloc[0]) > 0
    except Exception:
        return False


def ultima_fecha(tabla=DIARIO, col='fecha'):
    """Ultimo dia cargado, para saber desde cuando pedirle al portal. None si esta vacia."""
    v = leer('SELECT max(%s) AS m FROM "%s"' % (col, tabla)).m.iloc[0]
    if v is None or pd.isna(v):
        return None
    return pd.Timestamp(v).date()


def ultimo_mes(tabla=PROCEDENCIA):
    """(anio, mes) mas reciente de la procedencia, o None si esta vacia."""
    d = leer('SELECT max(anio * 100 + mes) AS m FROM "%s"' % tabla)
    v = d.m.iloc[0]
    if v is None or pd.isna(v):
        return None
    v = int(v)
    return v // 100, v % 100


def guardar(df, tabla, llave, borrar, log=print):
    """Borra la ventana declarada e inserta `df`, en una sola transaccion.

    borrar = (condicion SQL con parametros :nombre, dict de parametros)
    Si `df` viene vacio NO se borra nada: una descarga vacia casi siempre es un fallo del
    portal, y borrar la ventana convertiria ese fallo en perdida de datos.
    """
    if df is None or df.empty:
        log('%s: no vino nada; no se borra ni se inserta' % tabla)
        return 0
    df = df.drop_duplicates(subset=llave, keep='last')
    where, params = borrar

    if en_seco():
        os.makedirs(SALIDA_CSV, exist_ok=True)
        ruta = os.path.join(SALIDA_CSV, tabla + '.csv')
        log('%s: MODO EN SECO, no se toca la base -> %s (%d filas)'
            % (tabla, os.path.abspath(ruta), len(df)))
        df.to_csv(ruta, index=False, encoding='utf-8')
        return len(df)

    from sqlalchemy import text
    with motor().begin() as con:
        n = con.execute(text('DELETE FROM "%s" WHERE %s' % (tabla, where)), params).rowcount
        df.to_sql(tabla, con, index=False, if_exists='append', method='multi', chunksize=1000)
    log('%s: %d filas borradas de la ventana, %d insertadas' % (tabla, n, len(df)))
    return len(df)


# ------------------------------------------------------------------ lectura del tablero

def diario(desde=None):
    """Las columnas que espera el resto del monitor, con los mismos nombres del parquet."""
    sql = ('SELECT fecha, mercado_cod, mercado, producto_cod, producto, variedad, '
           'volumen_t, precio_prom FROM "%s"' % DIARIO)
    par = {}
    if desde:
        sql += ' WHERE fecha >= :desde'
        par['desde'] = desde
    d = leer(sql, par)
    d['fecha'] = pd.to_datetime(d.fecha)
    return d


def procedencia():
    return leer('SELECT anio, mes, mercado_cod, producto_cod, producto, variedad, '
                'provincia, region, volumen_t FROM "%s"' % PROCEDENCIA)


def exportar_parquet(destino=None, log=print):
    """Escribe los dos parquet desde la base, para quien los necesite sueltos."""
    destino = destino or carpeta_datos()
    os.makedirs(destino, exist_ok=True)
    hechos = []
    for nombre, df in (('sisap_diario', diario()), ('sisap_procedencia', procedencia())):
        if df.empty:
            log('%s: la tabla esta vacia, no se exporta' % nombre); continue
        if 'fecha' in df.columns:
            df['fecha'] = pd.to_datetime(df.fecha).dt.date   # igual que el parquet original
        ruta = os.path.join(destino, nombre + '.parquet')
        df.to_parquet(ruta, index=False)
        log('%s -> %s (%d filas)' % (nombre, os.path.abspath(ruta), len(df)))
        hechos.append(ruta)
    return hechos


# ------------------------------------------------------------------ carga inicial

def cargar_desde_parquet(carpeta=None, log=print):
    """Primera carga: sube los dos parquet completos a la base.

    Existe porque bajar doce anios del portal otra vez no tiene sentido cuando esa
    historia ya esta en el parquet; y porque es lo que hacia `sisap_parquet_a_sql.py`
    del Monitor El Niño, que al mover esto aca deja de hacer falta.

    Borra TODO el contenido de cada tabla y lo reemplaza. Solo para la primera carga o
    para rehacerla: el dia a dia va por `sisap_ingesta.py semanal --sql`.
    """
    import datetime as _dt
    carpeta = carpeta or carpeta_datos()
    hoy = _dt.date.today()
    total = {}

    pd_ruta = os.path.join(carpeta, 'sisap_diario.parquet')
    if os.path.exists(pd_ruta):
        d = pd.read_parquet(pd_ruta)
        d['fecha'] = pd.to_datetime(d.fecha).dt.date
        d['fecha_descarga'] = hoy
        cols = ['fecha', 'mercado_cod', 'mercado', 'producto_cod', 'producto', 'variedad',
                'precio_prom', 'volumen_t', 'fecha_descarga']
        log('%s: %d filas, de %s a %s' % (DIARIO, len(d), d.fecha.min(), d.fecha.max()))
        total[DIARIO] = guardar(d[cols], DIARIO, LLAVE_DIARIO, ('1=1', {}), log=log)
    else:
        log('no esta %s' % pd_ruta)

    pp_ruta = os.path.join(carpeta, 'sisap_procedencia.parquet')
    if os.path.exists(pp_ruta):
        d = pd.read_parquet(pp_ruta)
        d['fecha_descarga'] = hoy
        cols = ['anio', 'mes', 'mercado_cod', 'producto_cod', 'producto', 'variedad',
                'provincia', 'region', 'volumen_t', 'fecha_descarga']
        log('%s: %d filas, de %d-%02d a %d-%02d'
            % (PROCEDENCIA, len(d), d.anio.min(), d[d.anio == d.anio.min()].mes.min(),
               d.anio.max(), d[d.anio == d.anio.max()].mes.max()))
        total[PROCEDENCIA] = guardar(d[cols], PROCEDENCIA, LLAVE_PROC, ('1=1', {}), log=log)
    else:
        log('no esta %s' % pp_ruta)
    return total


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    modo = sys.argv[1] if len(sys.argv) > 1 else 'estado'
    if modo == 'exportar':
        exportar_parquet(sys.argv[2] if len(sys.argv) > 2 else None)
    elif modo == 'cargar-inicial':
        cargar_desde_parquet(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        print('en seco:', en_seco())
        for t in (DIARIO, PROCEDENCIA):
            try:
                n = leer('SELECT count(*) AS n FROM "%s"' % t).n.iloc[0]
                print('  %-24s %8d filas' % (t, n))
            except Exception as e:
                print('  %-24s no se pudo leer: %s' % (t, str(e)[:70]))
        try:
            print('  ultimo dia cargado   :', ultima_fecha())
            print('  ultimo mes procedencia:', ultimo_mes())
        except Exception as e:
            print('  sin conexion:', str(e)[:70])
        print()
        print('uso: python sisap_db.py estado | cargar-inicial [carpeta] | exportar [carpeta]')
