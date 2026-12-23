"""NO LLENA TABLAS: recetas, variedades y precios de los platos; lo usa calcular_semana.py.

  - Precio de cada variedad en la semana: ponderado por volumen (todos los días y mercados); sin volumen, promedio simple.
  - Azúcar: a la tabla le falta 2018-set 2026; esas semanas se consultan en el portal SISAP y se guardan en
    data\\azucar_sisap_portal.csv.
  - Pescado (perico para el ceviche; perico y pota para la tabla): Ventanilla + Villa María del Triunfo.
"""
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

AQUI = Path(__file__).resolve().parent
DATA = AQUI.parent / "data"
sys.path.insert(0, str(AQUI))

# nombre en el reporte -> (producto SISAP, variedad, código de producto, código de mercado)
SISAP = {
    "Limón": ("Limon", "Limon Sutil Bolsa"),
    "Cebolla": ("Cebolla", "Cebolla Cabeza Roja"),
    "Rocoto": ("Aji fresco", "Aji Rocoto"),
    "Ají escabeche": ("Aji fresco", "Aji Escabeche"),
    "Choclo": ("Choclo", "Choclo ( Tipo Cusco)"),
    "Camote": ("Camote", "Camote Amarillo"),
    "Papa amarilla": ("Papa", "Papa Amarilla"),
    "Papa blanca": ("Papa", "Papa Blanca"),
    "Aceite": ("Aceite", "Aceite Cocinero 12 X 900 Ml"),
    "Palta": ("Palta", "Palta Fuerte"),
    "Huevo": ("Huevos", "Huevos Rosados"),
    "Aceituna": ("Aceituna botija", "Aceituna Negra Botija"),
    "Ají amarillo seco": ("Aji seco", "Aji Amarillo Seco"),
    "Ají panca": ("Aji seco", "Aji Panca"),
    "Leche": ("Leche", "Leche Reconstituida ( Azul) 395 Gr"),
    "Arroz": ("Arroz", "Arroz Corriente"),
    "Pollo": ("Pollo", "Pollo Vivo"),
    "Lechuga": ("Lechuga", "Lechuga Americana"),
    "Tomate": ("Tomate", "Tomate"),
    "Zanahoria": ("Zanahoria", "Zanahoria"),
    "Harina": ("Harina", "Harina Nicolini"),
    "Azúcar": ("Azucar comercial", "Azucar Rubia San Jacinto"),
    "Ajo": ("Ajo", "Ajo Criollo O Napuri"),
    "Arveja": ("Arveja grano verde", "Arveja Verde Americana"),
    "Lenteja": ("Lenteja grano seco", "Lenteja"),
    "Fideos": ("Fideos", "Fideos Molitalia Spaghetti / Tallarin"),
    "Leche fresca": ("Leche", "Leche Fresca Gloria En Bolsa ( 12 Bolsas De Litro)"),
    "Papaya": ("Papaya", "Papaya"),
    "Piña": ("Pina", "Piña Golden"),
    "Manzana": ("Manzana", "Manzana Delicia"),
    "Mango": ("Mango", "Mango Kent"),
    "Uva": ("Uva", "Uva Red Globe"),
    "Naranja": ("Naranja", "Naranja Valencia"),
}
PORTAL = {"Azúcar": ("1005", "15013704")}   # insumos que, si faltan en el parquet, se consultan al portal
PRODUCE = {"Pescado": "Perico", "Perico": "Perico", "Pota": "Pota"}   # "Pescado" = el del ceviche
LIMA_PESCADO = ["Ventanilla", "Villa María del Triunfo"]

RECETAS = {   # 4 porciones; kg (o botellas de 900 ml / bolsas de 1 l) a precio mayorista
    "Ceviche": {"Pescado": 2.22, "Limón": 0.60, "Cebolla": 0.25, "Rocoto": 0.10, "Ají escabeche": 0.03, "Choclo": 0.30, "Camote": 0.50},
    "Causa rellena": {"Papa amarilla": 1.5, "Aceite": 0.06 / 0.9, "Ají escabeche": 0.05, "Limón": 0.10, "Pollo": 0.66,
                      "Palta": 0.25, "Huevo": 0.12, "Cebolla": 0.08, "Aceituna": 0.05},
    "Ají de gallina": {"Aceite": 0.12 / 0.9, "Cebolla": 0.40, "Ají amarillo seco": 0.015, "Ají panca": 0.010, "Ají escabeche": 0.03,
                       "Pollo": 1.15, "Leche": 0.15, "Papa amarilla": 0.80, "Huevo": 0.12, "Aceituna": 0.04, "Arroz": 0.25},
    "Pollo a la brasa": {"Pollo": 2.2, "Papa blanca": 1.0, "Aceite": 0.15 / 0.9, "Lechuga": 0.40, "Tomate": 0.30, "Zanahoria": 0.15, "Palta": 0.25},
    "Estofado de pollo": {"Pollo": 1.65, "Harina": 0.06, "Aceite": 0.12 / 0.9, "Ajo": 0.005, "Cebolla": 0.04, "Tomate": 0.30,
                          "Arveja": 0.07, "Zanahoria": 0.07, "Arroz": 0.25, "Papa amarilla": 0.80},
    "Tallarines rojos": {"Fideos": 0.50, "Pollo": 1.10, "Tomate": 0.60, "Cebolla": 0.20, "Zanahoria": 0.15, "Ajo": 0.015, "Aceite": 0.06 / 0.9},
    "Lentejas con pollo": {"Lenteja": 0.50, "Aceite": 0.08 / 0.9, "Cebolla": 0.25, "Ajo": 0.01, "Tomate": 0.20, "Pollo": 1.10, "Arroz": 0.25},
    "Leche asada": {"Leche fresca": 1.0 * 4 / 6, "Azúcar": 0.20 * 4 / 6, "Huevo": 0.24 * 4 / 6, "Limón": 0.033 * 4 / 6},
    "Ensalada de frutas": {"Papaya": 0.50, "Piña": 0.40, "Manzana": 0.30, "Mango": 0.40, "Uva": 0.25, "Naranja": 0.40},
}
POSTRES = ["Leche asada", "Ensalada de frutas"]
# Tabla "Precio mayorista por producto": 15 productos
TABLA = ["Papa blanca", "Choclo", "Zanahoria", "Cebolla", "Azúcar", "Tomate", "Huevo", "Pollo", "Harina",
         "Arroz", "Leche", "Aceite", "Limón", "Perico", "Pota"]
ETIQUETA = {"Cebolla": "Cebolla roja", "Pollo": "Pollo vivo"}


def ponderado(df, precio, volumen):
    df = df.dropna(subset=[precio])
    if df.empty:
        return None
    v = df[volumen].fillna(0)
    return float((df[precio] * v).sum() / v.sum()) if v.sum() > 0 else float(df[precio].mean())


def portal(nombre, a, b):
    from comun import scripts_sisap
    scripts_sisap()
    import sisap_ingesta as si
    cod, merc = PORTAL[nombre]
    s, pid = si.abrir_sesion()
    df = pd.DataFrame(si.parsear(si.consultar(s, pid, merc, cod, a, b), merc, cod, SISAP[nombre][0]))
    ruta = DATA / "azucar_sisap_portal.csv"   # se reemplaza en cada consulta
    df.to_csv(ruta, index=False, encoding="utf-8")
    print(f"  {nombre} {a}..{b}: sin dato en la tabla; consultado al portal SISAP -> {ruta.name}")
    df["fecha"] = pd.to_datetime(df["fecha"]).dt.date
    return df[df.variedad == SISAP[nombre][1]]
