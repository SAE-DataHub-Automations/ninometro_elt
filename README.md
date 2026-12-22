# Niñómetro: ETL a datasae + tablero

Proyecto completo del **Niñómetro** (lluvia en estaciones de la costa frente a su normal y a los Niños de 1982-83 y 1997-98):

1. **ETL** (`main.py`): descarga la lluvia de SENAMHI y de los aeropuertos (Ogimet), aplica las reglas del Niñómetro y actualiza 5 tablas en **datasae** (PostgreSQL en AWS RDS). Corre en una laptop en Perú.
2. **Tablero** (`dashboard/` + `api/`): página en **Vercel** (https://monitor-sae-fen-sigma.vercel.app, proyecto `monitor-sae-fen` del equipo *SAE DataHub's projects*) que, al abrirse, pide los datos a la función `/api/datos`. Esa función lee de datasae las tablas que calcula el ETL y arma el JSON del tablero **copiando valores, sin recalcular**. Vercel guarda la respuesta 1 hora en caché.

Responsable de los datos: Milagros Santa María.

```
Laptop (L-V 09:50)                          datasae (SQL)                    Vercel
SENAMHI + Ogimet ─► ETL ─► upsert ─► clima_lluvia_ninometro_* ◄── /api/datos ◄── navegador (index.html)
                                     clima_lluvia_normal_diario     (caché 1 h)
                                     clima_lluvia_diario
```

Si la laptop no corre un día, el tablero sigue mostrando el último corte que haya en el SQL.

## Flujo del ETL

```
Monitor SENAMHI (15 días) ─┐
Ogimet SYNOP (20 días) ────┼─► base en memoria ─► reglas del Niñómetro ─► upsert por llave ─► datasae
datasae: histórico fijo ───┤      (DuckDB)          (calidad, normal 1991-2020, múltiplo)
datasae: temporada actual ─┘
```

El contenedor **no guarda estado** de una corrida a otra y la imagen solo lleva código: todo lo que necesita lo lee de datasae.
- **Histórico fijo** (`clima_lluvia_historico_diario`): lluvia diaria bruta de las estaciones históricas, de las estaciones de la normal y de los tramos de la normal propia de aeropuertos. Se carga una sola vez con `scripts/cargar_historico.py`.
- **Temporada en curso:** se lee de vuelta la lluvia bruta de `clima_lluvia_diario`. Esto importa porque el monitor de SENAMHI solo publica 15 días.

| Tabla destino | Contenido | Llave |
|---|---|---|
| `clima_lluvia_ninometro_estaciones` | Ficha de cada serie | estacion_ninometro |
| `clima_lluvia_ninometro_mes` | Lluvia mensual, normal y múltiplo | estacion_ninometro + periodo |
| `clima_lluvia_normal_diario` | Normal acumulada día a día | estacion_ninometro + periodo |
| `clima_lluvia_diario` | Lluvia diaria bruta y con control de calidad | estacion_ninometro + periodo + fuente + estacion_id |
| `clima_lluvia_estaciones` | Estaciones usadas | fuente + estacion_id |
| `clima_lluvia_historico_diario` | Histórico fijo: el ETL **solo lo lee** (se carga una vez con el script) | fuente + estacion_id + periodo |

La carga actualiza lo que cambió y agrega lo nuevo, **sin borrar**. Las tablas con fecha solo se revisan desde el 1-sep de la temporada en curso. Todo va en una transacción: si algo falla, no se guarda nada.

## Estructura

```
ninometro-etl/
├── main.py                  # CLI orquestador
├── config.yml               # Series, aeropuertos, tablas y ventanas (resuelve !ENV ${VAR})
├── requirements-etl.txt     # dependencias del ETL (laptop / Docker)
├── requirements.txt         # dependencias de la función de Vercel (solo psycopg2)
├── Dockerfile
├── .env.example             # plantilla de variables de entorno
├── scripts/
│   ├── descargar_historico.py  # carga única del histórico a datasae desde las fuentes (reanudable)
│   └── cargar_historico.py     # alternativa: carga desde rain_monitor.duckdb
└── ninometro/
    ├── config.py            # config.yml + .env, fecha de Lima
    ├── db.py                # engine SQLAlchemy (fuerza sslmode=require para RDS)
    ├── logger.py            # log a archivo (local) o stdout (producción / CloudWatch)
    ├── error_manager.py     # aviso por correo al terminar (convención de SAE-DataHub-Automations)
    ├── http.py              # descargas con reintentos
    ├── fuentes/             # senamhi_monitor.py, ogimet_synop.py
    ├── estado.py            # arma la base en memoria: histórico + temporada (datasae) + descarga
    ├── calculo.py           # reglas del Niñómetro (compartidas por ETL y tablero)
    ├── export.py            # arma las 5 tablas
    ├── carga.py             # upsert por llave en datasae
    ├── series.py            # series con los textos del tablero (etiqueta de la normal, nota)
    ├── reglas.py            # constantes compartidas con la función de Vercel (80 %, meses, temporadas)
    └── reportes.py          # posts de monitoreo de medios (reportes_diarios/)
dashboard/
├── pagina.py                # arma output/index.html: la plantilla, pidiendo los datos a /api/datos (build de Vercel)
├── tablas.py                # arma el JSON del tablero desde las tablas calculadas (sin pandas)
├── ajustes.py               # monitoreo de medios visible o no, caché de /api/datos
├── build_dashboard.py       # versión con datos incrustados, recalculada desde el histórico (referencia y pruebas)
└── templates/ninometro.html # plantilla del tablero
api/datos.py                 # función de Vercel: GET /api/datos -> JSON del tablero
api/monitor.py               # función de Vercel: GET /api/monitor -> cifras de "Otros indicadores"
monitor_el_nino/             # dengue, UCI, vías y precios: descargas, cálculos y sección web (ver su README)
reportes_diarios/            # monitoreo de medios (oculto hoy: MOSTRAR_MONITOREO = False)
vercel.json                  # build de la página, carpeta output/ y la función api/datos.py
scripts/verificar_tablero.py # compara /api/datos con el recalculado (debe salir IDÉNTICO)
```

## Configuración local

1. Entorno virtual:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-etl.txt
   ```
2. Copiar `.env.example` como `.env` y completar `DATABASE_URL`. Basta el rol `datasae_prac`, porque el proceso no borra. Si la clave tiene símbolos, hay que codificarlos; por ejemplo, `$` se escribe `%24`.
3. Cargar el histórico **una sola vez**. Hay dos caminos; ambos solo agregan lo que falta, sin borrar, y se pueden volver a correr:
   - **Desde las fuentes** (no necesita nada más): SENAMHI histórico, NOAA GHCN-Daily 1981-2025 y Ogimet 2001-2025. Tarda unos 15-20 minutos, casi todo por las pausas entre pedidos a Ogimet. Es reanudable: si se corta, se relanza y sigue donde quedó.
     ```powershell
     python scripts/descargar_historico.py --solo senamhi --ensayo   # prueba rápida sin guardar
     python scripts/descargar_historico.py                           # todo
     ```
   - **Desde la base del tablero** (`rain_monitor.duckdb`, en la PC de Milagros):
     ```powershell
     python scripts/cargar_historico.py RUTA\rain-monitor\data\rain_monitor.duckdb --ensayo
     python scripts/cargar_historico.py RUTA\rain-monitor\data\rain_monitor.duckdb
     ```

## Uso (CLI)

```powershell
python main.py              # corrida diaria (lo que corre el scheduler)
python main.py --ensayo     # todo igual, pero deshace la escritura al final
python main.py --preview    # recalcula y deja CSV en salida/, sin escribir en el SQL
python main.py estado       # filas y último periodo de cada tabla en datasae
python main.py descarga     # solo prueba las fuentes (no usa el SQL)
```

Sale con código 1 si algo falla, para que el scheduler pueda alertar. Si una fuente cae, el SQL se actualiza con lo disponible y sale igual con 1.

**Aviso por correo** (`ninometro/error_manager.py`, misma convención que scraping-COES, scraping-BCR-data y los demás repos de la organización): al terminar la corrida diaria (`python main.py`) envía por Gmail SMTP un correo con asunto `Datahub ninometro-etl`:
- éxito: `Datahub project execution success: ninometro-etl`;
- fallo: `Project execution failed due to exception: ...` (también si una fuente cayó).

Usa `SENDER_EMAIL` y `APP_PASSWORD` (secretos) y `RECEIVER_EMAIL` (uno o varios, separados por coma). No envía con `PROFILE=local` ni en `--ensayo` / `--preview`. Si el correo falla, queda en el log y la corrida no cambia de resultado.

Cómo leer la salida: `clima_lluvia_ninometro_mes: 1 actualizadas, 0 nuevas, 120 sin cambio (desde 2026-09-01)`. Si aparece **AVISO: N filas en el SQL que ya no vienen en el export**, normalmente es porque cambió la estación de una serie. El proceso no borra esas filas: hay que pedir su borrado a SAE DataHub.

## Docker

```powershell
docker build -t ninometro-etl:latest .
docker run --rm -e DATABASE_URL="postgresql://..." ninometro-etl:latest
docker run --rm -e DATABASE_URL="postgresql://..." ninometro-etl:latest python main.py --ensayo
```

La imagen trae `PROFILE=production` (logs a stdout) y la hora de Lima.

## Tablero (Vercel)

- **Página:** `python3 dashboard/pagina.py` genera `output/index.html` a partir de la plantilla; al abrirse muestra "Cargando datos…" y pide `/api/datos`. Si la función falla, muestra un aviso.
- **Datos (`api/datos.py`):** lee `clima_lluvia_ninometro_estaciones`, `clima_lluvia_ninometro_mes`, `clima_lluvia_normal_diario`, `clima_lluvia_diario` y, de `clima_lluvia_historico_diario`, solo los días con flag D de NOAA (para el tooltip de 1982-83 y 1997-98). El día de corte es el de la última corrida del ETL (un sábado se ve el corte del viernes). Tarda ~2-3 s; con la caché, como mucho una consulta por hora.
- **Lo que guarda el ETL para el tablero:** la nota final de cada serie (con la normal lejana y los meses sin múltiplo), la etiqueta de la normal tal como se muestra y la red (Chimbote · Buena Vista va con los aeropuertos). Las reglas y textos están en un solo lugar (`ninometro/series.py`, `ninometro/reglas.py`).
- **Ver en local:** `python scripts/servir_local.py` abre http://localhost:8765 con la misma página y `/api/datos` (lee datasae con el `DATABASE_URL` del `.env`; Ctrl+C para detenerlo).
- **Verificación:** `python scripts/verificar_tablero.py --sql` compara lo que devuelve `/api/datos` con el tablero recalculado desde el histórico. Verificado el 2026-12-10 (cortes 1-dic y 9-dic, desde memoria y desde datasae): IDÉNTICO en las 11 series.
- **Monitoreo de medios:** los posts van en `reportes_diarios/publicados/AAAA-MM-DD_<lluvias|sequias>.md` (y los titulares de sequías en `titulares_sequias.json`). La pestaña está oculta (`MOSTRAR_MONITOREO = False` en `dashboard/ajustes.py`); para reactivarla, cambiar a `True` y hacer push.
- **Regla de cobertura:** un mes se compara con la normal desde 80 % de días con dato (`MIN_COMPLETE` en `ninometro/reglas.py`, decisión del 2026-12-03; antes 90 %). Aplica igual al tablero y al SQL.

### Configuración en Vercel (una sola vez)

Hecho el 2026-12-21 (proyecto `monitor-sae-fen`, equipo *SAE DataHub's projects*, plan Hobby). Para repetirlo:

1. *Add New → Project → Import* el repo de GitHub, con **Application Preset: Other** (no Python: `main.py` es el ETL, no un servidor web; la advertencia "Possible configuration mismatch" es esperable). En el plan Hobby el repo tiene que ser **público** (Vercel no despliega repos privados de una organización de GitHub). Vercel toma `vercel.json`: corre `python3 dashboard/pagina.py`, publica `output/` y crea la función `api/datos.py` (instala `requirements.txt`).
2. *Settings → Environment Variables*: `DATABASE_URL` = conexión a datasae (`postgresql://usuario:clave@host:5432/datasae`, solo el valor, sin `DATABASE_URL=` ni comillas; los símbolos de la clave codificados igual que en el `.env`), de preferencia con un usuario **de solo lectura** sobre `clima_lluvia_*` y `monitor_el_nino_resultados_diario`. Si se cambia, hay que volver a desplegar (*Deployments → ⋯ → Redeploy*).
3. Desplegar y abrir el sitio. Cada push al repo (p. ej. un post nuevo) vuelve a desplegar; los datos se actualizan solos cuando el ETL carga el SQL (con hasta 1 h de caché).

## Ejecución programada del ETL (actual: local, en Windows)

**Hoy el ETL corre en una laptop en Perú, no en AWS**, porque SENAMHI rechaza toda conexión desde IPs de AWS (verificado el 2026-11-05/06 desde Ohio, São Paulo, la Local Zone de Lima con IP peruana, con rotador de IPs vía API Gateway y con Selenium; `www.gob.pe` y Ogimet sí responden). La tarea `scraping-senamhi-volumen-reservorios` tiene el mismo problema desde julio de 2026.

- **Tarea de Windows** `\SAE\ninometro-etl` (Programador de tareas): lunes a viernes a las 09:50, `.venv\Scripts\pythonw.exe main.py` (sin ventana) en esta carpeta. Si la laptop estaba apagada o suspendida, corre apenas se enciende; si falla, reintenta 2 veces cada 10 minutos.
- **Log:** un solo archivo acumulado, `ninometro-etl.log` en esta carpeta (o la ruta de la variable `LOG_FILE`). Cada corrida empieza con `=== INICIO` y termina con `=== FIN OK`, `FIN con avisos` o `FIN ERROR`.
- **Sin correo:** con `PROFILE=local` no se envían avisos.
- **Tablero:** no hay que publicar nada; `/api/datos` lee lo que dejó la corrida (con hasta 1 h de caché en Vercel).
- **Revisión completa:** `python main.py --completo` revisa también 1982-83 y 1997-98 en el SQL (solo si cambia una regla que afecte esas temporadas).
- **Fines de semana y días sin correr:** no se pierde nada mientras no pasen más de 15 días seguidos (SENAMHI publica 15 días y Ogimet se pide con 20).
- **Ver o cambiar la tarea:** `Get-ScheduledTask -TaskPath \SAE\ -TaskName ninometro-etl` / `Start-ScheduledTask ...` (o desde el Programador de tareas).

## Despliegue en AWS (en pausa)

La regla de EventBridge `ninometro_etl` está **desactivada** (2026-11-06); la imagen `ninometro_etl:latest` en ECR y la task definition siguen listas. Para volver a AWS hace falta que SENAMHI acepte la conexión (permiso para una IP fija, o un proxy con IP residencial peruana solo para SENAMHI); luego basta con reactivar la regla.

```
EventBridge Scheduler (cron) → ECS Fargate Task → imagen en ECR → main.py → upsert a RDS → logs en CloudWatch
```

- `DATABASE_URL`, `SENDER_EMAIL` y `APP_PASSWORD` se guardan en Secrets Manager o Parameter Store y se inyectan en la task; `RECEIVER_EMAIL` va como variable de entorno.
- El security group de la task tiene que poder alcanzar el del RDS por el puerto 5432.
- No hace falta EFS ni S3: el contenedor no guarda estado.
- Programarlo una vez al día después de las 10:00 de Lima, cuando SENAMHI ya publicó el día anterior. Con EventBridge Scheduler y zona `America/Lima`: `cron(30 10 * * ? *)`.
- No dejar pasar más de 15 días sin correr: el monitor de SENAMHI no vuelve a publicar los días anteriores.
- Una corrida dura ~30-40 s si las fuentes responden bien (casi todo es descarga). SENAMHI y Ogimet se descargan a la vez. SENAMHI: 17 pedidos (visor + 1 acumulado de 7 días para los códigos + 15 días), de a 2 días a la vez, reutilizando la conexión; cada intento se corta a los 20 s si no conecta. Ogimet: un solo pedido por bloque (`84`) para los 8 aeropuertos; si falla, vuelve a pedir uno por uno con pausa de 2 s. Si SENAMHI está inestable, los reintentos pueden llevarla a unos minutos: con un timeout de 15 minutos en la task sobra margen.

## Mantenimiento

- **Cambiar o agregar una serie:** editar `series` en `config.yml` (y `estaciones_normal` si la normal sale de una estación nueva), volver a correr `scripts/cargar_historico.py` si la estación histórica o la de la normal es nueva, y reconstruir la imagen.
- **Reglas de cálculo:** `ninometro/calculo.py` es la única copia de las reglas (la usan el ETL y el tablero). Viene de `rain-monitor/src/transforms/ninometro.py`, optimizada: `window()` usa un índice por mes en vez de filtrar la serie completa, y cada serie se lee una sola vez por cálculo (caché que `export.build` vacía con `reiniciar()`). El resultado es idéntico (verificado el 2026-11-04 contra datasae y contra la función original) y el cálculo pasó de 4-7 minutos a ~2 segundos. 
- **Cambio de temporada (1-sep-2027):** `calculo.block` tiene fijada la temporada 2026-27 (la usan el ETL y el tablero). Hay que actualizar ese año antes del 1-sep.
