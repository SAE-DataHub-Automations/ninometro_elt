# Niñómetro: ETL a datasae + tablero

Proyecto completo del **Niñómetro** (lluvia en estaciones de la costa frente a su normal y a los Niños de 1982-83 y 1997-98):

1. **ETL** (`main.py`): descarga la lluvia de SENAMHI y de los aeropuertos (Ogimet), aplica las reglas del Niñómetro y actualiza 5 tablas en **datasae** (PostgreSQL en AWS RDS). Corre en una laptop en Perú.
2. **Tablero** (`dashboard/`): página estática que se arma leyendo el SQL y se publica en **Vercel** (https://monitor-sae-fen.vercel.app). Vercel no consulta la base en cada visita: arma la página en cada despliegue, y el ETL pide un despliegue al terminar.

Responsable de los datos: Milagros Santa María.

```
Laptop (L-V 09:50)                    datasae (SQL)                Vercel
SENAMHI + Ogimet ─► ETL ─► upsert ─► clima_lluvia_* ─► build_dashboard ─► output/index.html ─► monitor-sae-fen
                       └──────────── deploy hook ────────────────────┘
GitHub (push de un post en reportes_diarios/) ─────────► Vercel también vuelve a desplegar
```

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
├── requirements.txt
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
    ├── publicar.py          # deploy hook de Vercel al terminar la corrida diaria
    └── reportes.py          # posts de monitoreo de medios (reportes_diarios/)
dashboard/
├── build_dashboard.py       # arma output/index.html leyendo el SQL (lo corre Vercel)
└── templates/ninometro.html # plantilla del tablero
reportes_diarios/            # monitoreo de medios (oculto hoy: MOSTRAR_MONITOREO = False)
vercel.json                  # cómo arma Vercel el sitio (instala requirements y corre build_dashboard)
```

## Configuración local

1. Entorno virtual:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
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

`python -m dashboard.build_dashboard` arma `output/index.html` con los datos incrustados: lee de datasae el histórico (`clima_lluvia_historico_diario`) y la temporada en curso (`clima_lluvia_diario`), con las mismas series (`config.yml`) y reglas (`ninometro/calculo.py`) que el ETL. Tarda unos 7 s. Verificado el 2026-12-07: idéntico, serie por serie, al tablero publicado ese día desde `rain_monitor.duckdb`.

- **Monitoreo de medios:** los posts van en `reportes_diarios/publicados/AAAA-MM-DD_<lluvias|sequias>.md` (y los titulares de sequías en `titulares_sequias.json`). La pestaña está oculta (`MOSTRAR_MONITOREO = False` en `dashboard/build_dashboard.py`); para reactivarla, cambiar a `True` y hacer push.
- **Regla de cobertura:** un mes se compara con la normal desde 80 % de días con dato (`MIN_COMPLETE`, decisión del 2026-12-03; antes 90 %). Aplica igual al tablero y al SQL.

### Configuración en Vercel (una sola vez)

1. *Add New → Project → Import* el repo de GitHub (o, en el proyecto existente `monitor-sae-fen`: *Settings → Git → Connect*). Vercel toma `vercel.json`: sin framework, instala `requirements.txt` y corre `python3 -m dashboard.build_dashboard`; publica la carpeta `output/`.
2. *Settings → Environment Variables*: `DATABASE_URL` = conexión a datasae, de preferencia con un usuario **de solo lectura** sobre `clima_lluvia_*`.
3. *Settings → Git → Deploy Hooks*: crear uno (rama `main`) y copiar su URL en el `.env` de la laptop como `VERCEL_DEPLOY_HOOK`. Es un secreto: quien la tenga puede disparar despliegues.

Con eso: cada corrida diaria del ETL termina pidiendo un despliegue (`ninometro.publicar`), y cada push al repo (p. ej. un post nuevo) también despliega. Si la laptop no corre un día, el tablero queda con el último dato hasta la próxima corrida.

## Ejecución programada del ETL (actual: local, en Windows)

**Hoy el ETL corre en una laptop en Perú, no en AWS**, porque SENAMHI rechaza toda conexión desde IPs de AWS (verificado el 2026-11-05/06 desde Ohio, São Paulo, la Local Zone de Lima con IP peruana, con rotador de IPs vía API Gateway y con Selenium; `www.gob.pe` y Ogimet sí responden). La tarea `scraping-senamhi-volumen-reservorios` tiene el mismo problema desde julio de 2026.

- **Tarea de Windows** `\SAE\ninometro-etl` (Programador de tareas): lunes a viernes a las 09:50, `.venv\Scripts\pythonw.exe main.py` (sin ventana) en esta carpeta. Si la laptop estaba apagada o suspendida, corre apenas se enciende; si falla, reintenta 2 veces cada 10 minutos.
- **Log:** un solo archivo acumulado, `ninometro-etl.log` en esta carpeta (o la ruta de la variable `LOG_FILE`). Cada corrida empieza con `=== INICIO` y termina con `=== FIN OK`, `FIN con avisos` o `FIN ERROR`.
- **Sin correo:** con `PROFILE=local` no se envían avisos.
- **Despliegue del tablero:** al terminar la corrida diaria se llama al deploy hook de Vercel si `VERCEL_DEPLOY_HOOK` está en el `.env` (también si una fuente falló, porque el SQL igual se actualizó con lo disponible; no si la corrida terminó en error).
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
