"""As migrações formam uma cadeia só e cobrem todas as tabelas dos modelos.

A comparação com um banco de verdade fica no ``python -m cerberus.cli db verificar``.
"""

import re

from alembic.script import ScriptDirectory

from cerberus.db import versionamento
from cerberus.db.base import Base
import cerberus.db.auto_infracao  # noqa: F401
import cerberus.db.silver  # noqa: F401


def _script():
    return ScriptDirectory.from_config(versionamento.configuracao())


def test_uma_cabeca_so():
    assert len(_script().get_heads()) == 1


def test_revisoes_numeradas_em_sequencia():
    revisoes = [r.revision for r in reversed(list(_script().walk_revisions()))]
    assert revisoes == [f'{n:04d}' for n in range(1, len(revisoes) + 1)]


def test_toda_tabela_dos_modelos_e_criada_por_uma_migracao():
    codigo = ''.join(
        caminho.read_text(encoding='utf-8')
        for caminho in (versionamento.PASTA_MIGRACOES / 'versions').glob('*.py')
    )
    criadas = set(re.findall(r"create_table\(\s*'(\w+)'", codigo))
    criadas |= set(re.findall(r'CREATE TABLE IF NOT EXISTS silver\.(\w+)', codigo))
    assert {tabela.name for tabela in Base.metadata.sorted_tables} <= criadas
