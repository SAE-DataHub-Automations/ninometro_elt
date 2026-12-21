"""Conexión a datasae (PostgreSQL en AWS RDS) desde la variable de entorno DATABASE_URL."""
import os
import time

from sqlalchemy import create_engine, event

from . import config  # noqa: F401  (carga el .env)


def get_engine():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL no está configurado en el entorno")
    # SQLAlchemy 2.1 usa psycopg (v3) por defecto; se fija psycopg2, que es el que usa la carga (execute_values)
    for pref in ("postgresql://", "postgres://"):
        if db_url.startswith(pref):
            db_url = "postgresql+psycopg2://" + db_url[len(pref):]
    # AWS RDS exige SSL: se agrega si no está en la URL
    if "sslmode=" not in db_url:
        db_url += ("&" if "?" in db_url else "?") + "sslmode=require"
    engine = create_engine(db_url, pool_pre_ping=True)

    @event.listens_for(engine, "do_connect")
    def _reintentar(dialect, conn_rec, cargs, cparams):
        """Cortes breves de RDS ("server closed the connection unexpectedly", 21-dic-2026): 3 intentos."""
        for i in range(3):
            try:
                return dialect.connect(*cargs, **cparams)
            except dialect.loaded_dbapi.OperationalError:
                if i == 2:
                    raise
                time.sleep(15 * (i + 1))

    return engine
