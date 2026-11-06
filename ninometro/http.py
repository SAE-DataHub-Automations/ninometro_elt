"""Cliente HTTP con reintentos. Si RAW_DIR está definido, guarda cada respuesta sin modificar (auditoría)."""
from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import requests

from .config import RAW_DIR
from .logger import get_logger

log = get_logger("ninometro.http")
UA = "ninometro-etl/1.0 (APOYO Consultoria - monitoreo de lluvias; contacto interno)"


@dataclass
class Fetch:
    url: str
    status: int
    content: bytes
    downloaded_at: str


TIMEOUT = (20, 120)  # (conectar, recibir) en segundos: si el servidor no contesta, se falla rápido y se reintenta
_local = threading.local()


def _session() -> requests.Session:
    """Una sesión por hilo: reutiliza la conexión (keep-alive) en vez de abrir una nueva en cada pedido."""
    s = getattr(_local, "s", None)
    if s is None:
        s = _local.s = requests.Session()
        s.headers["User-Agent"] = UA
    return s


def fetch(url: str, *, timeout: float | tuple[float, float] = TIMEOUT, retries: int = 4, raw_subdir: str | None = None,
          raw_name: str | None = None) -> Fetch:
    """GET con reintentos exponenciales (espera 3, 6 y 12 s entre intentos)."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            r = _session().get(url, timeout=timeout)
            ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
            log.info("HTTP GET %s -> %s (%d bytes)", url, r.status_code, len(r.content))
            if r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            if not r.content:
                raise requests.HTTPError("respuesta vacía")
            if RAW_DIR and raw_subdir and raw_name:
                _save_raw(raw_subdir, raw_name, r.content)
            return Fetch(url, r.status_code, r.content, ts)
        except (requests.RequestException, OSError) as e:
            last_exc = e
            log.warning("intento %d/%d falló para %s: %s", attempt + 1, retries, url, e)
            if attempt + 1 < retries:  # tras el último intento no se espera
                time.sleep(2 ** attempt * 3)
    raise RuntimeError(f"No se pudo descargar {url}: {last_exc}")


def _save_raw(subdir: str, name: str, content: bytes) -> None:
    """Nunca sobrescribe: si ya existe con otro contenido, agrega sufijo de hash."""
    d = RAW_DIR / subdir
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    if p.exists():
        if p.read_bytes() == content:
            return
        p = d / f"{p.stem}__{hashlib.sha1(content).hexdigest()[:8]}{p.suffix}"
        if p.exists():
            return
    p.write_bytes(content)
