"""Carga config.yml + variables de entorno (.env en local)."""
import os
import re
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# ── Loader YAML con soporte para !ENV ${VAR} ────────────────────────────────
_ENV_PATTERN = re.compile(r"\$\{([^}]+)\}")


def _env_constructor(loader, node):
    return _ENV_PATTERN.sub(lambda m: os.getenv(m.group(1), ""), loader.construct_scalar(node))


yaml.SafeLoader.add_constructor("!ENV", _env_constructor)

with open(ROOT / "config.yml", encoding="utf-8") as f:
    CFG = yaml.safe_load(f)

PROFILE = CFG.get("profile") or "production"
RAW_DIR = Path(CFG["raw_dir"]) if CFG.get("raw_dir") else None
OGIMET_DIAS = int(CFG["descarga"]["ogimet_dias"])
TABLA_HISTORICO = CFG["tabla_historico"]
ESTACIONES_NORMAL = CFG["estaciones_normal"]
TEMPORADAS_HIST = [tuple(t) for t in CFG["temporadas_historicas"]]
KEYS = CFG["tablas"]
SERIES = CFG["series"]
MAX_NORMAL_KM = CFG["max_normal_km"]
AEROPUERTOS = CFG["aeropuertos"]
AIRPORT_XY = {k: (v["lat"], v["lon"]) for k, v in AEROPUERTOS.items() if "lat" in v}
AIR_DEP = {k: v["departamento"] for k, v in AEROPUERTOS.items()}

LIMA = ZoneInfo("America/Lima")


def hoy() -> date:
    """Fecha de Lima: define la temporada en curso y el último día del export, sin depender del reloj del servidor."""
    return datetime.now(LIMA).date()


def inicio_temporada(d: date) -> date:
    return date(d.year if d.month >= 9 else d.year - 1, 9, 1)
