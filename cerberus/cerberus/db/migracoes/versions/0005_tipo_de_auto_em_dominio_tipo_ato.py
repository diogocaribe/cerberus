"""tipo de auto em dominio.tipo_ato, com id como no diario_oficial

``auto_infracao.tipo_auto`` (chave ``sigla``) vira ``dominio.tipo_ato``, como no
projeto ``diario_oficial``: chave ``id``, ``nome`` único e ``sigla``. Os tipos vêm do
que o ETL carregou do CERBERUS (``silver.auto_infracao``: ``sigla_tipo`` e
``tipo_auto``, de ``TIPO_PROCESSO``); os que não estiverem lá (banco novo, sem carga)
entram pela lista fixa. A coluna ``tabela`` sai: a tabela do subtipo é escolhida pela
sigla no código (``ENTIDADE_POR_SIGLA``).

- ``auto_infracao.auto_infracao`` ganha ``tipo_ato_id``; a FK composta
  (``tipo_ato_id``, ``sigla_tipo``) -> (``id``, ``sigla``) impede que os dois divirjam.
- ``auto_infracao.extracao.sigla_tipo`` fica sem FK, como
  ``extracao_trecho.sigla_tipo_ato`` no DOE: é a sigla com que o texto foi extraído.
- ``vw_auto_infracao`` passa a buscar o nome do tipo em ``dominio.tipo_ato``, com as
  mesmas colunas (as views dos subtipos não mudam).

Revisão: 0005
Anterior: 0004
Criada em: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0005'
down_revision: str | Sequence[str] | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# sigla -> (nome, tabela do subtipo): o que já estava em auto_infracao.tipo_auto
TIPOS = {
    'AIAD': ('Auto de Infração de Advertência', 'auto_advertencia'),
    'AIAP': ('Auto de Infração de Apreensão', 'auto_apreensao'),
    'AIDF': (
        'Auto de Infração de Destruição de Fornos para Produção de Carvão Vegetal',
        'auto_destruicao_fornos',
    ),
    'AIDM': ('Auto de Infração de Demolição', 'auto_demolicao'),
    'AIDP': (
        'Auto de Infração de Destruição ou Inutilização de Produtos',
        'auto_destruicao_produtos',
    ),
    'AIEM': ('Auto de Infração de Embargo', 'auto_embargo'),
    'AIIN': ('Auto de Infração de Interdição', 'auto_interdicao'),
    'AIMU': ('Auto de Infração de Multa', 'auto_multa'),
}


def _endereco_em_texto(alias: str) -> str:
    """Partes preenchidas do endereço, separadas por vírgula (NULL se nenhuma)."""
    partes = (
        'logradouro',
        'numero',
        'complemento',
        'bairro',
        'localidade',
        'rodovia',
        'municipio',
        'cep',
    )
    return "NULLIF(concat_ws(', ', {}), '')".format(
        ', '.join(f"NULLIF(btrim({alias}.{p}), '')" for p in partes)
    )


def _vw_auto_infracao(join_do_tipo: str) -> str:
    """A ``vw_auto_infracao`` da 0004, com o JOIN do tipo trocado."""
    return f"""
    CREATE OR REPLACE VIEW auto_infracao.vw_auto_infracao AS
    SELECT
        a.id,
        x.processo_id,
        s.numero,
        a.sigla_tipo,
        t.nome AS tipo_auto,
        s.data_formacao,
        a.orgao_autuante,
        a.dt_lavratura,
        a.gravidade,
        a.conduta,
        a.dt_constatacao,
        a.hr_constatacao,
        a.autuado_nome,
        pe.tipo_documento AS autuado_tipo_documento,
        pe.nro_documento AS autuado_nro_documento,
        {_endereco_em_texto('ea')} AS endereco_autuado,
        ea.municipio AS municipio_autuado,
        {_endereco_em_texto('li')} AS local_infracao,
        li.municipio AS municipio_infracao,
        s.municipio AS municipio_cerberus,
        s.codigo_ibge,
        a.area_hectare,
        a.nro_lacre,
        a.especie_citada,
        a.sistema_referencia_espacial,
        a.pontos,
        a.poligonos,
        s.fundamento_legal,
        s.disposicao_infringida,
        s.num_procedimento_sei,
        s.link_sei,
        x.modelo,
        x.erro_llm,
        x.alertas,
        x.extraido_em
    FROM auto_infracao.auto_infracao a
    JOIN auto_infracao.extracao x ON a.extracao_id = x.id
    {join_do_tipo}
    JOIN silver.auto_infracao s ON x.processo_id = s.processo_id
    LEFT JOIN auto_infracao.pessoa pe ON a.autuado_pessoa_id = pe.id
    LEFT JOIN auto_infracao.endereco ea ON a.endereco_autuado_id = ea.id
    LEFT JOIN auto_infracao.endereco li ON a.local_infracao_id = li.id;
"""


def upgrade() -> None:
    op.execute(sa.text('CREATE SCHEMA dominio'))
    op.create_table(
        'tipo_ato',
        sa.Column('id', sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column('nome', sa.Text(), nullable=False),
        sa.Column('sigla', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('tipo_ato_pkey')),
        sa.UniqueConstraint('id', 'sigla', name='tipo_ato_id_sigla_key'),
        sa.UniqueConstraint('nome', name=op.f('tipo_ato_nome_key')),
        schema='dominio',
    )
    # do ETL do CERBERUS, se já houver carga
    op.execute(
        sa.text("""
        INSERT INTO dominio.tipo_ato (nome, sigla)
        SELECT DISTINCT tipo_auto, sigla_tipo
          FROM silver.auto_infracao
         WHERE tipo_auto IS NOT NULL
         ORDER BY sigla_tipo, tipo_auto
    """)
    )
    # o que faltar (banco sem carga), pela lista fixa
    valores = ', '.join(f"('{nome}', '{sigla}')" for sigla, (nome, _) in TIPOS.items())
    op.execute(
        sa.text(f"""
        INSERT INTO dominio.tipo_ato (nome, sigla)
        SELECT v.nome, v.sigla
          FROM (VALUES {valores}) AS v (nome, sigla)
         WHERE NOT EXISTS (
               SELECT 1 FROM dominio.tipo_ato t WHERE t.sigla = v.sigla)
         ORDER BY v.sigla
    """)
    )

    op.add_column(
        'auto_infracao',
        sa.Column(
            'tipo_ato_id',
            sa.Integer(),
            nullable=True,
            comment='Tipo do auto em dominio.tipo_ato.',
        ),
        schema='auto_infracao',
    )
    op.execute(
        sa.text("""
        UPDATE auto_infracao.auto_infracao a
           SET tipo_ato_id = t.id
          FROM dominio.tipo_ato t
         WHERE t.sigla = a.sigla_tipo
    """)
    )
    op.alter_column(
        'auto_infracao', 'tipo_ato_id', nullable=False, schema='auto_infracao'
    )
    op.create_index(
        op.f('auto_infracao_tipo_ato_id_idx'),
        'auto_infracao',
        ['tipo_ato_id'],
        schema='auto_infracao',
    )
    op.drop_constraint(
        'auto_infracao_sigla_tipo_fkey', 'auto_infracao', schema='auto_infracao'
    )
    op.create_foreign_key(
        'auto_infracao_tipo_ato_fkey',
        'auto_infracao',
        'tipo_ato',
        ['tipo_ato_id', 'sigla_tipo'],
        ['id', 'sigla'],
        source_schema='auto_infracao',
        referent_schema='dominio',
    )
    op.alter_column(
        'auto_infracao',
        'sigla_tipo',
        comment='Sigla de dominio.tipo_ato; escolhe a tabela do subtipo.',
        existing_comment='Tipo do auto; a tabela do subtipo está em tipo_auto.tabela.',
        existing_type=sa.Text(),
        existing_nullable=False,
        schema='auto_infracao',
    )
    op.drop_constraint('extracao_sigla_tipo_fkey', 'extracao', schema='auto_infracao')
    op.alter_column(
        'extracao',
        'sigla_tipo',
        comment='Sigla de dominio.tipo_ato da extração (esquema usado).',
        existing_comment='Esquema usado.',
        existing_type=sa.Text(),
        existing_nullable=False,
        schema='auto_infracao',
    )

    op.execute(
        sa.text(
            _vw_auto_infracao(
                'JOIN dominio.tipo_ato t ON a.tipo_ato_id = t.id'
            )
        )
    )
    op.drop_table('tipo_auto', schema='auto_infracao')


def downgrade() -> None:
    op.create_table(
        'tipo_auto',
        sa.Column('sigla', sa.Text(), nullable=False),
        sa.Column('nome', sa.Text(), nullable=False),
        sa.Column(
            'tabela',
            sa.Text(),
            nullable=False,
            comment='Tabela do subtipo neste esquema.',
        ),
        sa.PrimaryKeyConstraint('sigla', name=op.f('tipo_auto_pkey')),
        sa.UniqueConstraint('nome', name=op.f('tipo_auto_nome_key')),
        sa.UniqueConstraint('tabela', name=op.f('tipo_auto_tabela_key')),
        schema='auto_infracao',
    )
    tabelas = ', '.join(
        f"('{sigla}', '{tabela}')" for sigla, (_, tabela) in TIPOS.items()
    )
    op.execute(
        sa.text(f"""
        INSERT INTO auto_infracao.tipo_auto (sigla, nome, tabela)
        SELECT DISTINCT ON (t.sigla) t.sigla, t.nome, v.tabela
          FROM dominio.tipo_ato t
          JOIN (VALUES {tabelas}) AS v (sigla, tabela) ON v.sigla = t.sigla
         ORDER BY t.sigla, t.id
    """)
    )
    op.execute(
        sa.text(
            _vw_auto_infracao(
                'JOIN auto_infracao.tipo_auto t ON a.sigla_tipo = t.sigla'
            )
        )
    )
    op.create_foreign_key(
        'extracao_sigla_tipo_fkey',
        'extracao',
        'tipo_auto',
        ['sigla_tipo'],
        ['sigla'],
        source_schema='auto_infracao',
        referent_schema='auto_infracao',
    )
    op.alter_column(
        'extracao',
        'sigla_tipo',
        comment='Esquema usado.',
        existing_comment='Sigla de dominio.tipo_ato da extração (esquema usado).',
        existing_type=sa.Text(),
        existing_nullable=False,
        schema='auto_infracao',
    )
    op.drop_constraint(
        'auto_infracao_tipo_ato_fkey', 'auto_infracao', schema='auto_infracao'
    )
    op.create_foreign_key(
        'auto_infracao_sigla_tipo_fkey',
        'auto_infracao',
        'tipo_auto',
        ['sigla_tipo'],
        ['sigla'],
        source_schema='auto_infracao',
        referent_schema='auto_infracao',
    )
    op.alter_column(
        'auto_infracao',
        'sigla_tipo',
        comment='Tipo do auto; a tabela do subtipo está em tipo_auto.tabela.',
        existing_comment='Sigla de dominio.tipo_ato; escolhe a tabela do subtipo.',
        existing_type=sa.Text(),
        existing_nullable=False,
        schema='auto_infracao',
    )
    op.drop_index(
        op.f('auto_infracao_tipo_ato_id_idx'),
        table_name='auto_infracao',
        schema='auto_infracao',
    )
    op.drop_column('auto_infracao', 'tipo_ato_id', schema='auto_infracao')
    op.drop_table('tipo_ato', schema='dominio')
    op.execute(sa.text('DROP SCHEMA dominio'))
