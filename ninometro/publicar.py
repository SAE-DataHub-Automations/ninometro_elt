"""Pide a Vercel que vuelva a desplegar el tablero (deploy hook) después de actualizar el SQL.

La URL del hook se crea en Vercel (Project → Settings → Git → Deploy Hooks) y va en la variable de entorno
VERCEL_DEPLOY_HOOK (en el .env de la laptop; nunca en el código: quien la tenga puede disparar despliegues).
Vercel descarga el repo, corre dashboard.build_dashboard leyendo el SQL y publica. Si la variable no está,
no se hace nada. Un fallo aquí no cambia el resultado de la carga: solo queda en el log.
"""
from __future__ import annotations

import os

import requests

from .logger import get_logger

log = get_logger("ninometro.publicar")


def desplegar() -> bool:
    hook = os.getenv("VERCEL_DEPLOY_HOOK")
    if not hook:
        log.info("sin VERCEL_DEPLOY_HOOK: no se pidió despliegue del tablero")
        return False
    try:
        r = requests.post(hook, timeout=30)
        r.raise_for_status()
        log.info("despliegue del tablero pedido a Vercel (HTTP %s)", r.status_code)
        return True
    except Exception as e:  # no se muestra la URL: es un secreto
        log.error("no se pudo pedir el despliegue a Vercel: %s", type(e).__name__)
        return False
