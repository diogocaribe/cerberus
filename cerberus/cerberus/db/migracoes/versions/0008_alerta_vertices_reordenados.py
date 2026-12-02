"""alerta vertices_reordenados nos comentários de extracao.alertas

A extração passa a reordenar os vértices de uma área quando, na ordem do texto, os
lados se cruzam (``utils_geo.ordenar_vertices``), e marca a extração com o alerta
``vertices_reordenados``. Só muda o comentário da coluna ``alertas`` (na tabela e nas
views ``vw_auto_*``); os dados são refeitos por ``cerberus.cli recalcular-geometrias``.

Revisão: 0008
Anterior: 0007
Criada em: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0008'
down_revision: str | Sequence[str] | None = '0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABELA_ANTES = (
    'Alertas para revisão: incoerências do texto (lavratura distante da formação, '
    'constatação depois da lavratura) e autuado_diferente_do_cerberus.'
)
TABELA_DEPOIS = (
    'Alertas para revisão: incoerências do texto (lavratura distante da formação, '
    'constatação depois da lavratura, vertices_reordenados) e '
    'autuado_diferente_do_cerberus.'
)
VIEWS = (
    'vw_auto_infracao', 'vw_auto_advertencia', 'vw_auto_apreensao',
    'vw_auto_demolicao', 'vw_auto_destruicao_fornos', 'vw_auto_destruicao_produtos',
    'vw_auto_embargo', 'vw_auto_interdicao', 'vw_auto_multa',
)
VIEW_ANTES = 'Alertas para revisão (incoerências do texto, autuado_diferente_do_cerberus).'
VIEW_DEPOIS = (
    'Alertas para revisão (incoerências do texto, vertices_reordenados, '
    'autuado_diferente_do_cerberus).'
)


def _comentar(tabela: str, view: str, anterior: str) -> None:
    op.alter_column(
        'extracao', 'alertas',
        existing_type=postgresql.ARRAY(sa.TEXT()),
        comment=tabela,
        existing_comment=anterior,
        existing_nullable=False,
        existing_server_default=sa.text("'{}'::text[]"),
        schema='auto_infracao',
    )
    # exec_driver_sql: o texto vai como está (sem tratar ":" como parâmetro)
    literal = "'" + view.replace("'", "''") + "'"
    for nome in VIEWS:
        op.get_bind().exec_driver_sql(
            f'COMMENT ON COLUMN auto_infracao.{nome}.alertas IS {literal}'
        )


def upgrade() -> None:
    _comentar(TABELA_DEPOIS, VIEW_DEPOIS, TABELA_ANTES)


def downgrade() -> None:
    _comentar(TABELA_ANTES, VIEW_ANTES, TABELA_DEPOIS)
