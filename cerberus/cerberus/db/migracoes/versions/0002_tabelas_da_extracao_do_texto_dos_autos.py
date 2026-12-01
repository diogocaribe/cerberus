"""tabelas da extração do texto dos autos: auto_infracao_extracao e as filhas

Destino de ``cerberus.extracao_autos_infracao`` (``cli extrair``).

Revisão: 0002
Anterior: 0001
Criada em: 2026-11-30 20:59:21.256881
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision: str = '0002'
down_revision: str | Sequence[str] | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('auto_infracao_extracao',
    sa.Column('processo_id', sa.Text(), nullable=False),
    sa.Column('sigla_tipo', sa.Text(), nullable=False),
    sa.Column('orgao_autuante', sa.Text(), nullable=True),
    sa.Column('dt_lavratura', sa.Date(), nullable=True),
    sa.Column('conduta', sa.Text(), nullable=True),
    sa.Column('local_localidade', sa.Text(), nullable=True),
    sa.Column('local_logradouro', sa.Text(), nullable=True),
    sa.Column('local_numero', sa.Text(), nullable=True),
    sa.Column('local_complemento', sa.Text(), nullable=True),
    sa.Column('local_bairro', sa.Text(), nullable=True),
    sa.Column('local_rodovia', sa.Text(), nullable=True),
    sa.Column('local_cep', sa.Text(), nullable=True),
    sa.Column('local_municipio', sa.Text(), nullable=True),
    sa.Column('dt_constatacao', sa.Date(), nullable=True),
    sa.Column('hr_constatacao', sa.Time(), nullable=True),
    sa.Column('sistema_referencia_espacial', sa.Text(), nullable=True),
    sa.Column('area_hectare', sa.Numeric(), nullable=True),
    sa.Column('gravidade', sa.Text(), nullable=True),
    sa.Column('nro_lacre', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('especie_citada', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('autuado_nome', sa.Text(), nullable=True),
    sa.Column('autuado_tipo_documento', sa.Text(), nullable=True),
    sa.Column('autuado_nro_documento', sa.Text(), nullable=True),
    sa.Column('autuado_localidade', sa.Text(), nullable=True),
    sa.Column('autuado_logradouro', sa.Text(), nullable=True),
    sa.Column('autuado_numero', sa.Text(), nullable=True),
    sa.Column('autuado_complemento', sa.Text(), nullable=True),
    sa.Column('autuado_bairro', sa.Text(), nullable=True),
    sa.Column('autuado_rodovia', sa.Text(), nullable=True),
    sa.Column('autuado_cep', sa.Text(), nullable=True),
    sa.Column('autuado_municipio', sa.Text(), nullable=True),
    sa.Column('pontos', Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('poligonos', Geometry(geometry_type='MULTIPOLYGON', srid=4674, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('modalidade', sa.Text(), nullable=True),
    sa.Column('atividade_interditada', sa.Text(), nullable=True),
    sa.Column('excecao_interdicao', sa.Text(), nullable=True),
    sa.Column('condicao', sa.Text(), nullable=True),
    sa.Column('nro_notificacao', sa.Text(), nullable=True),
    sa.Column('fiel_depositario', sa.Text(), nullable=True),
    sa.Column('destinacao', sa.Text(), nullable=True),
    sa.Column('qtd_fornos', sa.Integer(), nullable=True),
    sa.Column('tipo_forno', sa.Text(), nullable=True),
    sa.Column('capacidade_por_forno', sa.Numeric(), nullable=True),
    sa.Column('situacao_forno', sa.Text(), nullable=True),
    sa.Column('obra_demolida', sa.ARRAY(sa.Text()), nullable=True),
    sa.Column('area_restricao_legal_uso', sa.Text(), nullable=True),
    sa.Column('objeto_embargado', sa.Text(), nullable=True),
    sa.Column('valor_multa', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('tipo_multa', sa.Text(), nullable=True),
    sa.Column('reincidente', sa.Boolean(), nullable=True),
    sa.Column('modelo', sa.Text(), nullable=False),
    sa.Column('texto_md5', sa.Text(), nullable=False),
    sa.Column('resposta', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('campos_regex', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('campos_llm', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('erro_llm', sa.Text(), nullable=True),
    sa.Column('alertas', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('extraido_em', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('carregado_em', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('atualizado_em', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(sigla_tipo = 'AIDM') = (obra_demolida IS NOT NULL)", name=op.f('auto_infracao_extracao_campos_so_aidm')),
    sa.CheckConstraint("(sigla_tipo = 'AIMU') = (reincidente IS NOT NULL) AND (sigla_tipo IN ('AIMU') OR num_nonnulls(valor_multa, tipo_multa) = 0)", name=op.f('auto_infracao_extracao_campos_so_aimu')),
    sa.CheckConstraint("autuado_tipo_documento IN ('CPF', 'CNPJ', 'RG')", name=op.f('auto_infracao_extracao_autuado_tipo_documento')),
    sa.CheckConstraint("gravidade IN ('leve', 'grave', 'gravissima')", name=op.f('auto_infracao_extracao_gravidade')),
    sa.CheckConstraint("modalidade IS NULL OR (sigla_tipo = 'AIIN' AND modalidade IN ('temporaria', 'definitiva')) OR (sigla_tipo = 'AIEM' AND modalidade IN ('temporario', 'definitivo'))", name=op.f('auto_infracao_extracao_modalidade_por_tipo')),
    sa.CheckConstraint("orgao_autuante IN ('CRA', 'IMA', 'INEMA', 'CEPRAM', 'outro')", name=op.f('auto_infracao_extracao_orgao_autuante')),
    sa.CheckConstraint("sigla_tipo IN ('AIAD', 'AIAP', 'AIDF', 'AIDM', 'AIDP', 'AIEM', 'AIIN', 'AIMU')", name=op.f('auto_infracao_extracao_sigla_tipo')),
    sa.CheckConstraint("sigla_tipo IN ('AIAD', 'AIMU') OR num_nonnulls(nro_notificacao) = 0", name=op.f('auto_infracao_extracao_campos_so_aiad_aimu')),
    sa.CheckConstraint("sigla_tipo IN ('AIAP') OR num_nonnulls(fiel_depositario, destinacao) = 0", name=op.f('auto_infracao_extracao_campos_so_aiap')),
    sa.CheckConstraint("sigla_tipo IN ('AIDF') OR num_nonnulls(qtd_fornos, tipo_forno, capacidade_por_forno, situacao_forno) = 0", name=op.f('auto_infracao_extracao_campos_so_aidf')),
    sa.CheckConstraint("sigla_tipo IN ('AIDM', 'AIEM') OR num_nonnulls(area_restricao_legal_uso) = 0", name=op.f('auto_infracao_extracao_campos_so_aidm_aiem')),
    sa.CheckConstraint("sigla_tipo IN ('AIEM') OR num_nonnulls(objeto_embargado) = 0", name=op.f('auto_infracao_extracao_campos_so_aiem')),
    sa.CheckConstraint("sigla_tipo IN ('AIIN') OR num_nonnulls(atividade_interditada, excecao_interdicao, condicao) = 0", name=op.f('auto_infracao_extracao_campos_so_aiin')),
    sa.CheckConstraint("situacao_forno IN ('ativo', 'inativo')", name=op.f('auto_infracao_extracao_situacao_forno')),
    sa.CheckConstraint("tipo_multa IN ('simples', 'diaria')", name=op.f('auto_infracao_extracao_tipo_multa')),
    sa.CheckConstraint('area_hectare >= 0', name=op.f('auto_infracao_extracao_area_hectare')),
    sa.CheckConstraint('autuado_nome IS NOT NULL OR num_nonnulls(autuado_tipo_documento, autuado_nro_documento, autuado_localidade, autuado_logradouro, autuado_numero, autuado_complemento, autuado_bairro, autuado_rodovia, autuado_cep, autuado_municipio) = 0', name=op.f('auto_infracao_extracao_autuado_com_nome')),
    sa.CheckConstraint('capacidade_por_forno >= 0', name=op.f('auto_infracao_extracao_capacidade_por_forno')),
    sa.CheckConstraint('qtd_fornos >= 0', name=op.f('auto_infracao_extracao_qtd_fornos')),
    sa.CheckConstraint('valor_multa >= 0', name=op.f('auto_infracao_extracao_valor_multa')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao.processo_id'], name=op.f('auto_infracao_extracao_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_pkey')),
    schema='silver'
    )
    op.create_index(op.f('auto_infracao_extracao_autuado_nro_documento_idx'), 'auto_infracao_extracao', ['autuado_nro_documento'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_dt_lavratura_idx'), 'auto_infracao_extracao', ['dt_lavratura'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_local_municipio_idx'), 'auto_infracao_extracao', ['local_municipio'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_modelo_idx'), 'auto_infracao_extracao', ['modelo'], unique=False, schema='silver')
    op.create_index('auto_infracao_extracao_poligonos_idx', 'auto_infracao_extracao', ['poligonos'], unique=False, schema='silver', postgresql_using='gist')
    op.create_index('auto_infracao_extracao_pontos_idx', 'auto_infracao_extracao', ['pontos'], unique=False, schema='silver', postgresql_using='gist')
    op.create_index(op.f('auto_infracao_extracao_sigla_tipo_idx'), 'auto_infracao_extracao', ['sigla_tipo'], unique=False, schema='silver')
    op.create_table('auto_infracao_extracao_bem',
    sa.Column('processo_id', sa.Text(), nullable=False),
    sa.Column('ordem', sa.Integer(), nullable=False),
    sa.Column('situacao', sa.Text(), nullable=False),
    sa.Column('descricao', sa.Text(), nullable=False),
    sa.Column('quantidade', sa.Numeric(), nullable=True),
    sa.Column('unidade', sa.Text(), nullable=True),
    sa.Column('valor_avaliado', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('identificacao', sa.Text(), nullable=True),
    sa.CheckConstraint("situacao IN ('apreendido', 'destruido')", name=op.f('auto_infracao_extracao_bem_situacao')),
    sa.CheckConstraint('ordem >= 1', name=op.f('auto_infracao_extracao_bem_ordem')),
    sa.CheckConstraint('quantidade >= 0', name=op.f('auto_infracao_extracao_bem_quantidade')),
    sa.CheckConstraint('valor_avaliado >= 0', name=op.f('auto_infracao_extracao_bem_valor_avaliado')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_bem_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', 'ordem', name=op.f('auto_infracao_extracao_bem_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_coordenada',
    sa.Column('processo_id', sa.Text(), nullable=False),
    sa.Column('ordem', sa.Integer(), nullable=False),
    sa.Column('latitude', sa.Text(), nullable=False),
    sa.Column('longitude', sa.Text(), nullable=False),
    sa.Column('fuso_utm', sa.Text(), nullable=True),
    sa.Column('tipo', sa.Text(), nullable=False),
    sa.Column('area', sa.Integer(), nullable=True),
    sa.CheckConstraint("tipo IN ('ponto', 'vertice')", name=op.f('auto_infracao_extracao_coordenada_tipo')),
    sa.CheckConstraint('area IS NULL OR area >= 1', name=op.f('auto_infracao_extracao_coordenada_area')),
    sa.CheckConstraint('ordem >= 1', name=op.f('auto_infracao_extracao_coordenada_ordem')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_coordenada_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', 'ordem', name=op.f('auto_infracao_extracao_coordenada_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_exigencia',
    sa.Column('processo_id', sa.Text(), nullable=False),
    sa.Column('ordem', sa.Integer(), nullable=False),
    sa.Column('descricao', sa.Text(), nullable=False),
    sa.Column('prazo_dias', sa.Integer(), nullable=True),
    sa.CheckConstraint('ordem >= 1', name=op.f('auto_infracao_extracao_exigencia_ordem')),
    sa.CheckConstraint('prazo_dias >= 0', name=op.f('auto_infracao_extracao_exigencia_prazo_dias')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_exigencia_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', 'ordem', name=op.f('auto_infracao_extracao_exigencia_pkey')),
    schema='silver'
    )


def downgrade() -> None:
    op.drop_table('auto_infracao_extracao_exigencia', schema='silver')
    op.drop_table('auto_infracao_extracao_coordenada', schema='silver')
    op.drop_table('auto_infracao_extracao_bem', schema='silver')
    op.drop_index(op.f('auto_infracao_extracao_sigla_tipo_idx'), table_name='auto_infracao_extracao', schema='silver')
    op.drop_index('auto_infracao_extracao_pontos_idx', table_name='auto_infracao_extracao', schema='silver', postgresql_using='gist')
    op.drop_index('auto_infracao_extracao_poligonos_idx', table_name='auto_infracao_extracao', schema='silver', postgresql_using='gist')
    op.drop_index(op.f('auto_infracao_extracao_modelo_idx'), table_name='auto_infracao_extracao', schema='silver')
    op.drop_index(op.f('auto_infracao_extracao_local_municipio_idx'), table_name='auto_infracao_extracao', schema='silver')
    op.drop_index(op.f('auto_infracao_extracao_dt_lavratura_idx'), table_name='auto_infracao_extracao', schema='silver')
    op.drop_index(op.f('auto_infracao_extracao_autuado_nro_documento_idx'), table_name='auto_infracao_extracao', schema='silver')
    op.drop_table('auto_infracao_extracao', schema='silver')
