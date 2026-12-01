"""Ambiente do Alembic para o banco de destino (PostgreSQL + PostGIS).

Compara o ``Base.metadata`` (modelos de ``cerberus.db``) só com os esquemas do projeto
(``silver``, ``dominio`` e ``auto_infracao``): as tabelas do PostGIS
(``spatial_ref_sys``, topologia, tiger) e o que mais houver no banco ficam de fora.
As views e os triggers são escritos à mão nas migrações. A tabela de versões fica em ``public.alembic_version``, porque a
primeira migração é a que cria (ou renomeia) o schema ``silver``.

A conexão vem de ``cerberus.pg`` (variáveis ``PG_*``), ou da que for passada em
``config.attributes['connection']`` (ver ``cerberus.db.versionamento``).
"""

from alembic import context
from geoalchemy2 import alembic_helpers
from sqlalchemy import create_engine

import cerberus.db.auto_infracao  # noqa: F401  registra as tabelas
import cerberus.db.dominio  # noqa: F401
import cerberus.db.silver  # noqa: F401
from cerberus.db.base import ESQUEMAS, Base

config = context.config


def _incluir_nome(nome, tipo, pais) -> bool:
    """Só os esquemas do projeto entram na comparação."""
    if tipo == 'schema':
        return nome in ESQUEMAS
    return True


def _configurar(conexao) -> None:
    context.configure(
        connection=conexao,
        target_metadata=Base.metadata,
        include_schemas=True,
        include_name=_incluir_nome,
        include_object=alembic_helpers.include_object,
        render_item=alembic_helpers.render_item,
        compare_type=True,
        version_table_schema='public',
    )


def rodar_online() -> None:
    conexao = config.attributes.get('connection')
    if conexao is not None:
        _configurar(conexao)
        with context.begin_transaction():
            context.run_migrations()
        return

    from cerberus.pg import get_pg_connection

    engine = create_engine('postgresql+psycopg://', creator=get_pg_connection)
    with engine.connect() as conexao:
        _configurar(conexao)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit('Use o modo online: as migrações precisam do banco.')
rodar_online()
