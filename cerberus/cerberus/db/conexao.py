"""Conexão com o banco CERBERUS (SQL Server) via pyodbc / SQLAlchemy.

DB_DRIVER controla o driver:
  - "FreeTDS"                       -> SQL Server antigo (2000/2005/2008). Usa DB_TDS_VERSION.
  - "ODBC Driver 18 for SQL Server" -> SQL Server 2012+.
"""

import os
from urllib.parse import quote_plus

import pyodbc
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


def _conn_str() -> str:
    driver = os.getenv("DB_DRIVER", "FreeTDS")
    host, port = os.environ["DB_HOST"], os.getenv("DB_PORT", "1433")
    common = (
        f"DATABASE={os.environ['DB_NAME']};"
        f"UID={os.environ['DB_USER']};"
        f"PWD={{{os.environ['DB_PASSWORD']}}};"
    )
    if "freetds" in driver.lower():
        # TDS 7.1 = SQL Server 2000, 7.2 = 2005, 7.3 = 2008, 7.4 = 2012+
        return (
            f"DRIVER={{{driver}}};SERVER={host};PORT={port};{common}"
            f"TDS_Version={os.getenv('DB_TDS_VERSION', '7.1')};"
            "ClientCharset=UTF-8;LoginTimeout=15;"
        )
    return (
        f"DRIVER={{{driver}}};SERVER={host},{port};{common}"
        f"Encrypt={os.getenv('DB_ENCRYPT', 'yes')};"
        f"TrustServerCertificate={os.getenv('DB_TRUST_SERVER_CERTIFICATE', 'yes')};"
        "Connection Timeout=15;"
    )


def get_connection() -> pyodbc.Connection:
    """Conexão pyodbc crua (mais robusta com servidores antigos)."""
    return pyodbc.connect(_conn_str())


def get_engine(**kwargs) -> Engine:
    """Engine SQLAlchemy (útil com pandas.read_sql)."""
    url = f"mssql+pyodbc:///?odbc_connect={quote_plus(_conn_str())}"
    return create_engine(url, pool_pre_ping=True, **kwargs)


if __name__ == "__main__":
    print(f"Driver: {os.getenv('DB_DRIVER')} -> {os.environ['DB_HOST']}:{os.getenv('DB_PORT', '1433')}")
    with get_connection() as conn:
        row = conn.execute(
            "SELECT @@SERVERNAME, DB_NAME(), SUSER_SNAME(), @@VERSION"
        ).fetchone()
        print(f"Conectado: servidor={row[0]} banco={row[1]} usuario={row[2]}")
        print(row[3].splitlines()[0])
