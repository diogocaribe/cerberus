"""sistema de referência inferido e fuso UTM do auto

Pares UTM sem sistema de referência no texto passam a ter o sistema inferido: o fuso
sai do município (o do local da infração no texto ou o do processo no CERBERUS) e o
datum é o SIRGAS 2000. Três colunas novas em ``auto_infracao.auto_infracao``, também
nas views ``vw_auto_*`` (logo depois de ``sistema_referencia_espacial``):

- ``sistema_referencia_inferido``: o sistema não veio do texto;
- ``fuso_utm``: o fuso usado nos pares UTM;
- ``fuso_utm_origem``: de onde veio o fuso.

As views são apagadas e criadas de novo, como na 0009, e comentadas de novo. Os dados
são refeitos por ``cerberus.cli recalcular-geometrias``.

Revisão: 0010
Anterior: 0009
Criada em: 2026-12-09
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision: str = '0010'
down_revision: str | Sequence[str] | None = '0009'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ESQUEMA = 'auto_infracao'
TABELA = 'auto_infracao'


def _migracao_0009():
    """O módulo da 0009, para refazer as views com o mesmo SQL e os mesmos
    comentários (o nome do arquivo começa com número: não dá para importar direto)."""
    caminho = Path(__file__).with_name('0009_revisao_views.py')
    spec = importlib.util.spec_from_file_location('migracao_0009', caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


SISTEMA_ANTES = 'Datum citado no texto; as geometrias estão em SIRGAS 2000.'
SISTEMA_DEPOIS = (
    'Datum citado no texto (ou inferido, ver sistema_referencia_inferido); '
    'as geometrias estão em SIRGAS 2000.'
)
INFERIDO = (
    'O texto tem coordenada UTM e não informa o sistema de referência: '
    'sistema_referencia_espacial foi inferido (SIRGAS 2000, no fuso '
    'estimado, ver fuso_utm_origem).'
)
FUSO = 'Fuso UTM usado para converter os pares UTM (23 ou 24); nulo sem UTM.'
ORIGEM = (
    'De onde veio fuso_utm: texto, coordenada_em_graus (par em graus do mesmo '
    'auto), municipio_infracao (município do local, no texto), '
    'municipio_cerberus (município do processo) ou limite_da_bahia (único '
    'fuso em que os pares caem na Bahia).'
)
ORIGENS = (
    'texto',
    'coordenada_em_graus',
    'municipio_infracao',
    'municipio_cerberus',
    'limite_da_bahia',
)
COLUNAS_NA_VIEW = {
    'sistema_referencia_inferido': 'Se o sistema de referência foi inferido (o texto '
    'tem UTM sem sistema): SIRGAS 2000, no fuso estimado.',
    'fuso_utm': 'Fuso UTM usado nos pares UTM do texto.',
    'fuso_utm_origem': 'De onde veio o fuso: texto, coordenada_em_graus, '
    'municipio_infracao, municipio_cerberus ou limite_da_bahia.',
}
CHECKS = {
    'fuso_utm': 'fuso_utm IN (23, 24)',
    'fuso_utm_origem': 'fuso_utm_origem IN ({})'.format(
        ', '.join(f"'{origem}'" for origem in ORIGENS)
    ),
    'fuso_utm_com_origem': '(fuso_utm IS NULL) = (fuso_utm_origem IS NULL)',
    'sistema_inferido_com_fuso': 'NOT sistema_referencia_inferido OR fuso_utm IS NOT NULL',
}


def _criar_views(m) -> None:
    """As views da 0009 com as colunas novas depois de sistema_referencia_espacial."""
    base = m._vw_auto_infracao(completa=False)
    alvo = 'a.sistema_referencia_espacial,'
    assert base.count(alvo) == 1
    novas = ''.join(f'\n        a.{coluna},' for coluna in COLUNAS_NA_VIEW)
    m._sql(base.replace(alvo, alvo + novas))
    for tabela, colunas in m.COLUNAS_DAS_VIEWS.items():
        m._sql(f"""
            CREATE VIEW {ESQUEMA}.vw_{tabela} AS
            SELECT
                v.*,{colunas}
            FROM {ESQUEMA}.vw_auto_infracao v
            JOIN {ESQUEMA}.{tabela} s ON s.auto_infracao_id = v.id;
        """)


def _colunas_da_base(m, sistema: str, novas: dict[str, str]) -> dict[str, str]:
    colunas = {}
    for coluna, texto in m.COLUNAS_DA_BASE.items():
        colunas[coluna] = texto
        if coluna == 'sistema_referencia_espacial':
            colunas[coluna] = sistema
            colunas |= novas
    return colunas


def upgrade() -> None:
    m = _migracao_0009()
    m._apagar_views()
    op.add_column(
        TABELA,
        sa.Column(
            'sistema_referencia_inferido',
            sa.Boolean(),
            server_default=sa.text('false'),
            nullable=False,
            comment=INFERIDO,
        ),
        schema=ESQUEMA,
    )
    op.add_column(TABELA, sa.Column('fuso_utm', sa.Integer(), comment=FUSO), schema=ESQUEMA)
    op.add_column(
        TABELA, sa.Column('fuso_utm_origem', sa.Text(), comment=ORIGEM), schema=ESQUEMA
    )
    for nome, condicao in CHECKS.items():
        op.create_check_constraint(
            op.f(f'{TABELA}_{nome}'), TABELA, condicao, schema=ESQUEMA
        )
    op.alter_column(
        TABELA,
        'sistema_referencia_espacial',
        existing_type=sa.Text(),
        comment=SISTEMA_DEPOIS,
        existing_comment=SISTEMA_ANTES,
        schema=ESQUEMA,
    )
    _criar_views(m)
    m._comentar_views(
        m.COMENTARIO_DA_BASE,
        _colunas_da_base(
            m,
            'Datum citado no texto ou inferido (ver sistema_referencia_inferido); as '
            'geometrias estão em SIRGAS 2000.',
            COLUNAS_NA_VIEW,
        ),
    )


def downgrade() -> None:
    m = _migracao_0009()
    m._apagar_views()
    for nome in CHECKS:
        op.drop_constraint(op.f(f'{TABELA}_{nome}'), TABELA, schema=ESQUEMA)
    for coluna in ('fuso_utm_origem', 'fuso_utm', 'sistema_referencia_inferido'):
        op.drop_column(TABELA, coluna, schema=ESQUEMA)
    op.alter_column(
        TABELA,
        'sistema_referencia_espacial',
        existing_type=sa.Text(),
        comment=SISTEMA_ANTES,
        existing_comment=SISTEMA_DEPOIS,
        schema=ESQUEMA,
    )
    m._criar_views(completa=False)
    m._comentar_views(m.COMENTARIO_DA_BASE, m.COLUNAS_DA_BASE)
