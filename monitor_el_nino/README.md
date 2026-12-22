# Monitor El Niño: sección "Otros indicadores" del tablero

Dengue, camas UCI, emergencias viales y precios mayoristas, debajo de "Veces la normal". La página no calcula: lee la última fila de `monitor_el_nino_resultados_diario`.

```
Fuentes ─► actualizacion/ ─► 6 tablas en datasae ─► calcular_semana.py ─► monitor_el_nino_resultados_diario ─► /api/monitor ─► página
```

## Carpetas
- `generar_monitor.py`: corre todo; es lo único que se programa.
- `actualizacion/`: un script por tabla, con el nombre de la tabla, y los cálculos.
- `diseno/`: la sección web. `dashboard/pagina.py` la inserta en la página con `seccion.py`.
- `sisap/`: descarga del portal SISAP. Copia de los scripts del Monitor SISAP: los cambios se hacen allá y se copian aquí.

## Instalación (en una PC con internet de Perú)
```powershell
.\.venv\Scripts\python.exe -m pip install -r monitor_el_nino/actualizacion/requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```
Usa el `DATABASE_URL` del `.env` del repositorio, salvo que exista la variable `DATAHUB_DB_URL` o `DATASAE_URL`. A diferencia del ETL de lluvias, la cuenta **sí necesita borrar** en las 6 tablas de datos, porque cada corrida reemplaza los días recientes:
```sql
GRANT DELETE ON vias_emergencias_diario, camas_dengue_diresa_diario, pescado_mayorista_diario,
  sisap_mayorista_diario, dengue_sala_cdc_semanal, sisap_procedencia_mes TO datasae_prac;
```

## Primera carga (una sola vez)
Desde `monitor_el_nino/actualizacion/`, con el Python del entorno:
```powershell
python vias_emergencias_diario.py 2023-01-01
python camas_dengue_diresa_diario.py 1200
python pescado_mayorista_diario.py 24
python sisap_mayorista_diario.py inicial
python sisap_procedencia_mes.py inicial
python dengue_sala_cdc_semanal.py
```
Los dos `inicial` leen la historia del Monitor SISAP, que está en la carpeta compartida del equipo.

## Corridas
```powershell
python monitor_el_nino/generar_monitor.py --descargar             # diaria, después de las 11:00
python monitor_el_nino/actualizacion/sisap_procedencia_mes.py     # una vez al mes
```
Termina con código 1 si una fuente falló o está atrasada, y dice cuál. Las cifras se guardan igual con lo que haya; si falla la base o el cálculo, el tablero sigue mostrando el último día bueno.

Prueba sin escribir en la base: `MONITOR_FEN_DRY=1` deja las descargas en CSV (`actualizacion/salida/`) y `MONITOR_FEN_CSV=1` calcula desde esos CSV.
