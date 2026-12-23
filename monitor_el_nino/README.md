# Monitor El Niño: sección "Otros indicadores" del tablero

Dengue, camas UCI, emergencias viales y precios mayoristas, debajo de "Veces la normal". La página no calcula: lee la última fila de `monitor_el_nino_resultados_diario`.

```
Fuentes ─► actualizacion/ ─► 6 tablas en datasae ─► calcular_semana.py ─► monitor_el_nino_resultados_diario ─► /api/monitor ─► página
```

**Primero se sube la historia (una sola vez) y después se programa la corrida diaria.** Los pasos van en orden.

## Puesta en marcha

Todos los comandos se corren en PowerShell desde la carpeta del repositorio (`ninometro_elt`), en una PC con internet de Perú: las fuentes no responden desde AWS.

### 1. Preparar la PC
```powershell
git fetch
git switch monitor-el-nino
git pull
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r monitor_el_nino/actualizacion/requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```
- La conexión va en el archivo `.env` del repositorio, como `DATABASE_URL` (plantilla: `.env.example`). Si la PC tiene la variable `DATAHUB_DB_URL` o `DATASAE_URL`, se usa esa y no la del `.env`.
- La carpeta compartida `Monitor SISAP` tiene que estar sincronizada: de ahí sale la historia de precios. Solo hace falta para el paso 3. Si está en otra ruta, se pone la de su carpeta `Scripts` en la variable `SISAP_SCRIPTS` y se borra la variable al terminar ese paso.

### 2. Dar permiso para borrar
Cada corrida reemplaza los días recientes, así que la cuenta necesita leer, agregar y **borrar** en las 6 tablas de datos. Lo da una sola vez la cuenta dueña (cambiar `datasae_prac` si se usa otra):
```sql
GRANT DELETE ON vias_emergencias_diario, camas_dengue_diresa_diario, pescado_mayorista_diario,
  sisap_mayorista_diario, dengue_sala_cdc_semanal, sisap_procedencia_mes TO datasae_prac;
```

### 3. Subir la historia (una sola vez)
```powershell
.\.venv\Scripts\python.exe monitor_el_nino/primera_carga.py
```
Carga las 6 tablas y al final muestra cuántas filas y qué fechas quedaron. Tarda varios minutos. Si se corta o falla una fuente, se corre otra vez: solo carga las tablas que falten.

| Tabla | Historia que sube |
|---|---|
| `vias_emergencias_diario` | Desde enero de 2023 |
| `camas_dengue_diresa_diario` | Desde setiembre de 2023, cuando empieza el tablero |
| `pescado_mayorista_diario` | 24 meses |
| `sisap_mayorista_diario` | Desde 2015 |
| `sisap_procedencia_mes` | Desde 2019 |
| `dengue_sala_cdc_semanal` | El último corte, que ya trae todos los años |

Para ver cómo están las tablas sin cargar nada: agregar `--revisar`.

### 4. Hacer la primera corrida diaria
```powershell
.\.venv\Scripts\python.exe monitor_el_nino/generar_monitor.py --descargar
```
Trae los días que falten, calcula y guarda la primera fila de `monitor_el_nino_resultados_diario`. Si falta la historia de alguna tabla, se detiene y dice cuál.

### 5. Avisar y comparar
Avisar al equipo SAE para comparar las cifras con los valores de control. No programar nada hasta tener su visto bueno.

### 6. Programar
| Tarea | Cuándo | Comando |
|---|---|---|
| Diaria | Después de las 11:00 | `.\.venv\Scripts\python.exe monitor_el_nino/generar_monitor.py --descargar` |
| Mensual | Una vez al mes | `.\.venv\Scripts\python.exe monitor_el_nino/actualizacion/sisap_procedencia_mes.py` |

Las dos terminan con un código distinto de 0 si algo falló; la tarea debe mandar una alerta en ese caso, porque Windows no avisa por su cuenta. En la diaria, el mensaje dice qué fuente falló o está atrasada. Las cifras se guardan igual con lo que haya; si falla la base o el cálculo, el tablero sigue mostrando el último día bueno.

## Carpetas
- `primera_carga.py`: sube la historia. Se corre una vez.
- `generar_monitor.py`: corre todo lo diario; es lo que se programa.
- `actualizacion/`: un script por tabla, con el nombre de la tabla, y los cálculos.
- `diseno/`: la sección web. `dashboard/pagina.py` la inserta en la página con `seccion.py`.
- `sisap/`: descarga del portal SISAP. Copia de los scripts del Monitor SISAP: los cambios se hacen allá y se copian aquí.

## Probar sin escribir en la base
Con `MONITOR_FEN_DRY=1`, las descargas quedan en CSV (`actualizacion/salida/`). Con `MONITOR_FEN_CSV=1`, se calcula desde esos CSV.
