"""Versionamento do banco de destino com o Alembic.

As migrações ficam em ``cerberus/db/migracoes/versions``. ``atualizar`` leva o banco à
última versão e é chamado pelo ETL e pela extração antes de gravar, então rodar um deles
num banco novo (ou antigo) já cria ou ajusta o schema ``silver``.

Pela linha de comando: ``python -m cerberus.cli db --help``. O ``alembic.ini`` da raiz
aponta para a mesma pasta, para quem preferir o comando ``alembic``.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

PASTA_MIGRACOES = Path(__file__).resolve().parent / 'migracoes'


def configuracao() -> Config:
    config = Config()
    config.set_main_option('script_location', str(PASTA_MIGRACOES))
    config.set_main_option('file_template', '%%(rev)s_%%(slug)s')
    config.set_main_option('truncate_slug_length', '60')
    return config


def atualizar(revisao: str = 'head') -> None:
    """Aplica as migrações até ``revisao`` (padrão: a última)."""
    command.upgrade(configuracao(), revisao)


def voltar(revisao: str) -> None:
    """Desfaz as migrações até ``revisao`` (ex.: ``-1``, ``0001``, ``base``)."""
    command.downgrade(configuracao(), revisao)


def nova_revisao(mensagem: str, autogerar: bool = True) -> None:
    """Cria a próxima migração; com ``autogerar``, a partir da diferença entre os
    modelos de ``cerberus.db`` e o banco (que precisa estar na última versão)."""
    script = ScriptDirectory.from_config(configuracao())
    atual = script.get_current_head()
    numero = int(atual) + 1 if atual and atual.isdigit() else 1
    command.revision(
        configuracao(),
        message=mensagem,
        autogenerate=autogerar,
        rev_id=f'{numero:04d}',
    )


def verificar() -> None:
    """Falha se os modelos tiverem mudanças sem migração."""
    command.check(configuracao())


def versao_atual() -> str | None:
    """Revisão aplicada no banco (``None`` se nunca foi migrado)."""
    from sqlalchemy import create_engine

    from cerberus.pg import get_pg_connection

    engine = create_engine('postgresql+psycopg://', creator=get_pg_connection)
    with engine.connect() as conexao:
        return MigrationContext.configure(
            conexao, opts={'version_table_schema': 'public'}
        ).get_current_revision()


def ultima_versao() -> str | None:
    return ScriptDirectory.from_config(configuracao()).get_current_head()


def historico() -> None:
    command.history(configuracao(), indicate_current=True)
