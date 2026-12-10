"""Ajustes del tablero (solo biblioteca estándar: los usan la página y la función de Vercel)."""

# 2026-12-04 (decisión de la usuaria): la vista "Monitoreo de medios" sale del sitio; los posts siguen en
# reportes_diarios/. Con False no se muestra la pestaña ni se envían los posts. Para reactivarla: True y push.
MOSTRAR_MONITOREO = False

# Cuánto guarda Vercel la respuesta de /api/datos antes de volver a leer el SQL (segundos). Los datos cambian
# una vez al día (corrida de las 09:50), así que una hora basta.
CACHE_SEGUNDOS = 3600
