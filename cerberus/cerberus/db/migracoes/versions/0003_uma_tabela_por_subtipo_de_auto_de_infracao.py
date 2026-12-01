"""uma tabela por subtipo de auto de infração na extração do texto

As colunas próprias de cada subtipo saem de ``auto_infracao_extracao`` e vão para uma
tabela do subtipo, com a mesma chave (``processo_id``) e herança joined-table pela
``sigla_tipo``: ``auto_infracao_extracao_advertencia`` (AIAD), ``_apreensao`` (AIAP),
``_destruicao_fornos`` (AIDF), ``_demolicao`` (AIDM), ``_destruicao_produtos`` (AIDP),
``_embargo`` (AIEM), ``_interdicao`` (AIIN) e ``_multa`` (AIMU). As constraints
``campos_so_<sigla>`` deixam de ser necessárias.

O que já estiver extraído é copiado para as tabelas novas (e de volta no downgrade).

Revisão: 0003
Anterior: 0002
Criada em: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: str | Sequence[str] | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BASE = 'auto_infracao_extracao'

# sigla -> (sufixo da tabela, colunas copiadas da base)
SUBTIPOS = {
    'AIAD': ('advertencia', ['nro_notificacao']),
    'AIAP': ('apreensao', ['fiel_depositario', 'destinacao']),
    'AIDF': (
        'destruicao_fornos',
        ['qtd_fornos', 'tipo_forno', 'capacidade_por_forno', 'situacao_forno'],
    ),
    'AIDM': ('demolicao', ['obra_demolida', 'area_restricao_legal_uso']),
    'AIDP': ('destruicao_produtos', []),
    'AIEM': ('embargo', ['modalidade', 'objeto_embargado', 'area_restricao_legal_uso']),
    'AIIN': (
        'interdicao',
        ['modalidade', 'atividade_interditada', 'excecao_interdicao', 'condicao'],
    ),
    'AIMU': ('multa', ['valor_multa', 'tipo_multa', 'reincidente', 'nro_notificacao']),
}
# na base podiam ser nulas; no subtipo não são
NAO_NULAS = {
    'obra_demolida': "coalesce(obra_demolida, '{}')",
    'reincidente': 'coalesce(reincidente, false)',
}

# colunas e constraints da 0002 que saem da base
COLUNAS_DA_BASE = [
    ('modalidade', sa.Text()),
    ('atividade_interditada', sa.Text()),
    ('excecao_interdicao', sa.Text()),
    ('condicao', sa.Text()),
    ('nro_notificacao', sa.Text()),
    ('fiel_depositario', sa.Text()),
    ('destinacao', sa.Text()),
    ('qtd_fornos', sa.Integer()),
    ('tipo_forno', sa.Text()),
    ('capacidade_por_forno', sa.Numeric()),
    ('situacao_forno', sa.Text()),
    ('obra_demolida', sa.ARRAY(sa.Text())),
    ('area_restricao_legal_uso', sa.Text()),
    ('objeto_embargado', sa.Text()),
    ('valor_multa', sa.Numeric(precision=14, scale=2)),
    ('tipo_multa', sa.Text()),
    ('reincidente', sa.Boolean()),
]
CONSTRAINTS_DA_BASE = {
    'campos_so_aidm': "(sigla_tipo = 'AIDM') = (obra_demolida IS NOT NULL)",
    'campos_so_aimu': "(sigla_tipo = 'AIMU') = (reincidente IS NOT NULL) AND "
    "(sigla_tipo IN ('AIMU') OR num_nonnulls(valor_multa, tipo_multa) = 0)",
    'modalidade_por_tipo': 'modalidade IS NULL'
    " OR (sigla_tipo = 'AIIN' AND modalidade IN ('temporaria', 'definitiva'))"
    " OR (sigla_tipo = 'AIEM' AND modalidade IN ('temporario', 'definitivo'))",
    'campos_so_aiad_aimu': "sigla_tipo IN ('AIAD', 'AIMU') OR "
    'num_nonnulls(nro_notificacao) = 0',
    'campos_so_aiap': "sigla_tipo IN ('AIAP') OR "
    'num_nonnulls(fiel_depositario, destinacao) = 0',
    'campos_so_aidf': "sigla_tipo IN ('AIDF') OR num_nonnulls(qtd_fornos, tipo_forno, "
    'capacidade_por_forno, situacao_forno) = 0',
    'campos_so_aidm_aiem': "sigla_tipo IN ('AIDM', 'AIEM') OR "
    'num_nonnulls(area_restricao_legal_uso) = 0',
    'campos_so_aiem': "sigla_tipo IN ('AIEM') OR num_nonnulls(objeto_embargado) = 0",
    'campos_so_aiin': "sigla_tipo IN ('AIIN') OR num_nonnulls(atividade_interditada, "
    'excecao_interdicao, condicao) = 0',
    'situacao_forno': "situacao_forno IN ('ativo', 'inativo')",
    'tipo_multa': "tipo_multa IN ('simples', 'diaria')",
    'capacidade_por_forno': 'capacidade_por_forno >= 0',
    'qtd_fornos': 'qtd_fornos >= 0',
    'valor_multa': 'valor_multa >= 0',
}


def _chave(tabela: str) -> list:
    """PK do subtipo, que é FK para a base."""
    return [
        sa.Column('processo_id', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ['processo_id'],
            [f'silver.{BASE}.processo_id'],
            name=op.f(f'{tabela}_processo_id_fkey'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('processo_id', name=op.f(f'{tabela}_pkey')),
    ]


def _check(tabela: str, nome: str, condicao: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condicao, name=op.f(f'{tabela}_{nome}'))


def upgrade() -> None:
    t = 'auto_infracao_extracao_advertencia'
    op.create_table('auto_infracao_extracao_advertencia',
        *_chave(t),
        sa.Column('nro_notificacao', sa.Text()),
        schema='silver',
    )  # fmt: skip

    t = 'auto_infracao_extracao_apreensao'
    op.create_table('auto_infracao_extracao_apreensao',
        *_chave(t),
        sa.Column('fiel_depositario', sa.Text()),
        sa.Column('destinacao', sa.Text()),
        schema='silver',
    )  # fmt: skip

    t = 'auto_infracao_extracao_destruicao_fornos'
    op.create_table('auto_infracao_extracao_destruicao_fornos',
        *_chave(t),
        sa.Column('qtd_fornos', sa.Integer()),
        sa.Column('tipo_forno', sa.Text()),
        sa.Column('capacidade_por_forno', sa.Numeric()),
        sa.Column('situacao_forno', sa.Text()),
        _check(t, 'qtd_fornos', 'qtd_fornos >= 0'),
        _check(t, 'capacidade_por_forno', 'capacidade_por_forno >= 0'),
        _check(t, 'situacao_forno', "situacao_forno IN ('ativo', 'inativo')"),
        schema='silver',
    )  # fmt: skip

    t = 'auto_infracao_extracao_demolicao'
    op.create_table('auto_infracao_extracao_demolicao',
        *_chave(t),
        sa.Column(
            'obra_demolida',
            sa.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column('area_restricao_legal_uso', sa.Text()),
        schema='silver',
    )  # fmt: skip

    # AIDP não tem colunas próprias: a tabela marca o subtipo, como as demais
    t = 'auto_infracao_extracao_destruicao_produtos'
    op.create_table('auto_infracao_extracao_destruicao_produtos',
        *_chave(t),
        schema='silver',
    )  # fmt: skip

    t = 'auto_infracao_extracao_embargo'
    op.create_table('auto_infracao_extracao_embargo',
        *_chave(t),
        sa.Column('modalidade', sa.Text()),
        sa.Column('objeto_embargado', sa.Text()),
        sa.Column('area_restricao_legal_uso', sa.Text()),
        _check(t, 'modalidade', "modalidade IN ('temporario', 'definitivo')"),
        schema='silver',
    )  # fmt: skip

    t = 'auto_infracao_extracao_interdicao'
    op.create_table('auto_infracao_extracao_interdicao',
        *_chave(t),
        sa.Column('modalidade', sa.Text()),
        sa.Column('atividade_interditada', sa.Text()),
        sa.Column('excecao_interdicao', sa.Text()),
        sa.Column('condicao', sa.Text()),
        _check(t, 'modalidade', "modalidade IN ('temporaria', 'definitiva')"),
        schema='silver',
    )  # fmt: skip

    t = 'auto_infracao_extracao_multa'
    op.create_table('auto_infracao_extracao_multa',
        *_chave(t),
        sa.Column('valor_multa', sa.Numeric(precision=14, scale=2)),
        sa.Column('tipo_multa', sa.Text()),
        sa.Column('reincidente', sa.Boolean(), nullable=False),
        sa.Column('nro_notificacao', sa.Text()),
        _check(t, 'valor_multa', 'valor_multa >= 0'),
        _check(t, 'tipo_multa', "tipo_multa IN ('simples', 'diaria')"),
        schema='silver',
    )  # fmt: skip

    # o que já foi extraído vai para a tabela do subtipo
    for sigla, (sufixo, colunas) in SUBTIPOS.items():
        destino = ', '.join(['processo_id', *colunas])
        origem = ', '.join(['processo_id', *(NAO_NULAS.get(c, c) for c in colunas)])
        op.execute(
            f'INSERT INTO silver.{BASE}_{sufixo} ({destino}) '
            f"SELECT {origem} FROM silver.{BASE} WHERE sigla_tipo = '{sigla}'"
        )

    for nome in CONSTRAINTS_DA_BASE:
        op.drop_constraint(op.f(f'{BASE}_{nome}'), BASE, schema='silver', type_='check')
    for coluna, _ in COLUNAS_DA_BASE:
        op.drop_column(BASE, coluna, schema='silver')


def downgrade() -> None:
    for coluna, tipo in COLUNAS_DA_BASE:
        op.add_column(BASE, sa.Column(coluna, tipo, nullable=True), schema='silver')

    for sufixo, colunas in SUBTIPOS.values():
        if colunas:
            atribuicoes = ', '.join(f'{c} = s.{c}' for c in colunas)
            op.execute(
                f'UPDATE silver.{BASE} b SET {atribuicoes} '
                f'FROM silver.{BASE}_{sufixo} s WHERE s.processo_id = b.processo_id'
            )
    for sufixo, _ in SUBTIPOS.values():
        op.drop_table(f'{BASE}_{sufixo}', schema='silver')

    for nome, condicao in CONSTRAINTS_DA_BASE.items():
        op.create_check_constraint(op.f(f'{BASE}_{nome}'), BASE, condicao, schema='silver')
