"""Log con hora de Lima.

- PROFILE=local: consola + un solo archivo acumulado (ninometro-etl.log en la carpeta del proyecto, o la ruta de la
  variable LOG_FILE). Cada corrida se agrega al final; nunca se borra lo anterior.
- PROFILE=production: solo stdout (lo captura CloudWatch en AWS).
"""
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from .config import LIMA, PROFILE, ROOT

logging.Formatter.converter = lambda *args: datetime.now(tz=LIMA).timetuple()

_FMT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
_DATEFMT = "%Y/%m/%d %H:%M:%S"
LOG_FILE = Path(os.getenv("LOG_FILE") or ROOT / "ninometro-etl.log")


def get_logger(name: str = "ninometro") -> logging.Logger:
    root = logging.getLogger("ninometro")
    if not root.handlers:
        root.setLevel(logging.INFO)
        handlers = []
        if sys.stdout is not None:  # con pythonw (tarea programada sin ventana) no hay consola
            handlers.append(logging.StreamHandler(sys.stdout))
        if PROFILE == "local":
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(LOG_FILE, encoding="utf-8", mode="a", delay=True))
        for h in handlers:
            h.setFormatter(logging.Formatter(_FMT, _DATEFMT))
            root.addHandler(h)
        root.propagate = False
    return logging.getLogger(name)
