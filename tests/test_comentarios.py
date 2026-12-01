"""Toda tabela e toda coluna do banco de destino tem comentário (COMMENT ON).

O comentário é o que aparece no DBeaver e no psql (``\\d+``): é a documentação do
modelo para quem lê o banco. Coluna nova sem ``comment=`` faz este teste falhar.
"""

import cerberus.db.auto_infracao  # noqa: F401
import cerberus.db.dominio  # noqa: F401
import cerberus.db.silver  # noqa: F401
from cerberus.db.base import Base


def test_toda_tabela_tem_comentario():
    sem = [t.fullname for t in Base.metadata.sorted_tables if not t.comment]
    assert sem == []


def test_toda_coluna_tem_comentario():
    sem = [
        f'{t.fullname}.{c.name}'
        for t in Base.metadata.sorted_tables
        for c in t.columns
        if not c.comment
    ]
    assert sem == []
