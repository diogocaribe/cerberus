"""Conexão com o banco de destino (PostgreSQL + PostGIS) via psycopg 3.

Variáveis: PG_HOST, PG_PORT, PG_DB, PG_USER, PG_PASSWORD
e PG_MAINTENANCE_DB (banco usado para criar PG_DB, padrão "postgres").
"""

import os

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo


def _conninfo(dbname: str | None = None) -> str:
    return make_conninfo(
        host=os.getenv("PG_HOST", "localhost"),
        port=os.getenv("PG_PORT", "5432"),
        dbname=dbname or os.getenv("PG_DB", "cerberus"),
        user=os.getenv("PG_USER", "cerberus"),
        password=os.environ["PG_PASSWORD"],
        connect_timeout=15,
        application_name="cerberus-etl",
    )


def ensure_database() -> bool:
    """Cria o banco PG_DB se ainda não existir. Retorna True se criou."""
    dbname = os.getenv("PG_DB", "cerberus")
    maint = os.getenv("PG_MAINTENANCE_DB", "postgres")
    with psycopg.connect(_conninfo(maint), autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)
        ).fetchone()
        if exists:
            return False
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
        return True


def get_pg_connection(**kwargs) -> psycopg.Connection:
    return psycopg.connect(_conninfo(), **kwargs)


if __name__ == "__main__":
    created = ensure_database()
    with get_pg_connection() as conn:
        version, postgis = conn.execute(
            "SELECT version(), (SELECT extversion FROM pg_extension WHERE extname = 'postgis')"
        ).fetchone()
        print(f"{'Banco criado. ' if created else ''}{version.split(',')[0]} | PostGIS: {postgis}")
