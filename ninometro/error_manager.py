"""Aviso por correo al terminar la corrida. Misma convención que los demás repos de SAE-DataHub-Automations
(p. ej. scraping-COES y scraping-BCR-data: src/error_manager.py): Gmail SMTP con STARTTLS y las variables
SENDER_EMAIL, APP_PASSWORD (secretos) y RECEIVER_EMAIL (uno o varios, separados por coma).

Diferencias con el original, a propósito:
- Con PROFILE=local no envía ni el aviso de éxito ni el de fallo (en el original solo se omitía el de fallo).
- Si falta alguna variable o el envío falla, se registra en el log y la corrida sigue: un correo caído nunca
  cambia el resultado de la carga.
"""
from __future__ import annotations

import smtplib

from .config import CFG, PROFILE
from .logger import get_logger

log = get_logger("ninometro.correo")


def _send(body: str) -> None:
    if PROFILE == "local":
        return
    em = CFG.get("email") or {}
    sender, receiver, password = em.get("sender"), em.get("receiver"), em.get("app_password")
    if not (sender and receiver and password):
        log.warning("correo no enviado: faltan SENDER_EMAIL, RECEIVER_EMAIL o APP_PASSWORD")
        return
    text = f"Subject: Datahub {em['subject']}\n\n{body}"
    receivers = [e.strip() for e in receiver.split(",") if e.strip()]
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
            server.starttls()
            server.login(sender, password)
            server.sendmail(sender, receivers, text.encode("utf8"))
        log.info("correo enviado a %d destinatario(s)", len(receivers))
    except Exception as e:  # el aviso nunca debe tumbar la corrida
        log.error("no se pudo enviar el correo: %s", e)


def send_email(exception: Exception | str) -> None:
    body = exception if isinstance(exception, str) else repr(exception)
    _send(f"Project execution failed due to exception: {body}")


def send_email_success() -> None:
    _send(f"Datahub project execution success: {(CFG.get('email') or {}).get('subject')}")
