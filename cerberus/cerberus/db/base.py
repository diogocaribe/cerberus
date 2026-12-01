"""Base declarativa das tabelas do banco de destino (PostgreSQL + PostGIS).

Três esquemas, cada tabela declara o seu em ``__table_args__``:

- ``silver`` (``SILVER``): os dados brutos do CERBERUS, como o ETL carrega;
- ``dominio`` (``DOMINIO``): as tabelas de domínio (lookup), como ``tipo_ato``;
- ``auto_infracao`` (``AUTO_INFRACAO``): os autos estruturados a partir do
  ``texto_auto_infracao`` (regex + LLM).
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

SILVER = 'silver'
DOMINIO = 'dominio'
AUTO_INFRACAO = 'auto_infracao'
ESQUEMAS = (SILVER, DOMINIO, AUTO_INFRACAO)
SRID = 4674  # SIRGAS 2000

# Nomes previsíveis para constraints e índices: o DDL gerado não depende da ordem.
CONVENCAO_DE_NOMES = {
    'ix': '%(table_name)s_%(column_0_N_name)s_idx',
    'uq': '%(table_name)s_%(column_0_N_name)s_key',
    'ck': '%(table_name)s_%(constraint_name)s',
    'fk': '%(table_name)s_%(column_0_N_name)s_fkey',
    'pk': '%(table_name)s_pkey',
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO_DE_NOMES)
