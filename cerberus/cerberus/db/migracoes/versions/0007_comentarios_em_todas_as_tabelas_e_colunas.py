"""comentários em todas as tabelas, colunas e views

COMMENT ON em toda tabela e coluna dos esquemas ``silver``, ``dominio`` e
``auto_infracao`` (gerado dos ``comment=`` dos modelos) e nas views ``vw_auto_*``
(escrito aqui). O teste ``tests/test_comentarios.py`` cobra o comentário das tabelas.

Views recriadas numa migração futura perdem os comentários: a migração que recriar
uma view precisa comentá-la de novo (``comentar_views`` abaixo serve de modelo).

Revisão: 0007
Anterior: 0006
Criada em: 2026-12-01
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision: str = '0007'
down_revision: str | Sequence[str] | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# --------------------------------------------------------------------------- views

VIEW_BASE = 'vw_auto_infracao'
COMENTARIO_DAS_VIEWS = {
    VIEW_BASE: 'Um auto por linha: a parte comum lida do texto, os autuados do '
    'CERBERUS, endereços em texto, geometrias, os dados do processo no CERBERUS e o '
    'controle da extração. As vw_auto_<subtipo> acrescentam os campos de cada tipo.',
}
COLUNAS_DA_BASE = {
    'id': 'Chave do auto (auto_infracao.id).',
    'processo_id': 'Chave do processo no CERBERUS.',
    'numero': 'Número do auto (ex.: 2023-001073/TEC/AIMU-0081).',
    'sigla_tipo': 'Sigla do tipo de auto (ex.: AIMU).',
    'tipo_auto': 'Nome do tipo de auto (dominio.tipo_ato).',
    'data_formacao': 'Data de formação do processo no CERBERUS.',
    'orgao_autuante': 'Órgão que aplica a penalidade, como no texto: CRA, IMA, '
    'INEMA, CEPRAM ou outro.',
    'dt_lavratura': 'Data em que o auto foi lavrado, segundo o texto.',
    'gravidade': 'leve, grave ou gravissima, só quando o texto classifica.',
    'conduta': 'Resumo da infração cometida, segundo o texto.',
    'dt_constatacao': 'Data em que a infração foi constatada.',
    'hr_constatacao': 'Hora em que a infração foi constatada.',
    'autuado_nome': 'Nome do autuado como está no texto (para conferência).',
    'autuados': 'Autuados no CERBERUS, separados por "; ".',
    'autuados_documento': 'CPF/CNPJ válidos dos autuados, separados por "; ".',
    'qtd_autuados': 'Quantos autuados o auto tem no CERBERUS.',
    'endereco_autuado': 'Endereço do autuado como no texto, em uma linha.',
    'municipio_autuado': 'Município do endereço do autuado, segundo o texto.',
    'local_infracao': 'Onde a infração ocorreu, segundo o texto, em uma linha.',
    'municipio_infracao': 'Município do local da infração, segundo o texto.',
    'municipio_cerberus': 'Município do processo no CERBERUS.',
    'codigo_ibge': 'Código IBGE do município do processo no CERBERUS.',
    'area_hectare': 'Área atingida em hectares, segundo o texto.',
    'nro_lacre': 'Números dos lacres citados.',
    'especie_citada': 'Espécies da fauna ou da flora citadas.',
    'sistema_referencia_espacial': 'Datum citado no texto; as geometrias estão em '
    'SIRGAS 2000.',
    'pontos': 'Pontos do texto em SIRGAS 2000.',
    'poligonos': 'Áreas delimitadas no texto, um polígono por área, em SIRGAS 2000.',
    'fundamento_legal': 'Fundamento legal da penalidade, no CERBERUS.',
    'disposicao_infringida': 'Dispositivo legal infringido, no CERBERUS.',
    'num_procedimento_sei': 'Número do procedimento no SEI.',
    'link_sei': 'Link do procedimento no SEI.',
    'modelo': "Como o auto foi extraído: 'regex' ou 'regex+<modelo do LLM>'.",
    'erro_llm': 'Falha do LLM, se houve.',
    'alertas': 'Alertas para revisão (incoerências do texto, '
    'autuado_diferente_do_cerberus).',
    'extraido_em': 'Quando a extração foi gravada.',
}
NOTIFICACAO = 'Notificação descumprida que deu origem ao auto.'
AREA_RESTRICAO = 'Área com restrição legal de uso atingida (APP, UC, reserva legal).'
EXIGENCIA = 'Exigências ao autuado, com o prazo, separadas por "; ".'
# view do subtipo -> (nome do auto, colunas próprias)
SUBTIPOS = {
    'vw_auto_advertencia': (
        'advertência (AIAD)',
        {'nro_notificacao': NOTIFICACAO, 'exigencia': EXIGENCIA},
    ),
    'vw_auto_apreensao': (
        'apreensão (AIAP)',
        {
            'fiel_depositario': 'Fiel depositário dos bens.',
            'destinacao': 'O que foi ou deve ser feito com os bens.',
            'bem_apreendido': 'Bens apreendidos com a quantidade, separados por "; ".',
            'qtd_bem_apreendido': 'Quantos bens foram apreendidos.',
            'valor_avaliado_total': 'Soma dos valores avaliados dos bens, em reais.',
        },
    ),
    'vw_auto_destruicao_fornos': (
        'destruição de fornos (AIDF)',
        {
            'qtd_fornos': 'Quantidade de fornos destruídos.',
            'tipo_forno': 'Tipo do forno.',
            'capacidade_por_forno': 'Capacidade de cada forno, em metros de carvão.',
            'situacao_forno': 'ativo ou inativo.',
        },
    ),
    'vw_auto_demolicao': (
        'demolição (AIDM)',
        {
            'obra_demolida': 'Construções ou obras a demolir.',
            'area_restricao_legal_uso': AREA_RESTRICAO,
        },
    ),
    'vw_auto_destruicao_produtos': (
        'destruição ou inutilização de produtos (AIDP)',
        {
            'produto_destruido': 'Produtos destruídos com a quantidade, separados '
            'por "; ".',
            'qtd_produto_destruido': 'Quantos produtos foram destruídos.',
            'valor_avaliado_total': 'Soma dos valores avaliados dos produtos, em reais.',
        },
    ),
    'vw_auto_embargo': (
        'embargo (AIEM)',
        {
            'modalidade': 'temporario ou definitivo.',
            'objeto_embargado': 'Obra, atividade ou área embargada.',
            'area_restricao_legal_uso': AREA_RESTRICAO,
            'exigencia': EXIGENCIA,
        },
    ),
    'vw_auto_interdicao': (
        'interdição (AIIN)',
        {
            'modalidade': 'temporaria ou definitiva.',
            'atividade_interditada': 'Atividade, obra ou empreendimento interditado.',
            'excecao_interdicao': 'O que continua permitido apesar da interdição.',
            'condicao': 'O que encerra a interdição.',
        },
    ),
    'vw_auto_multa': (
        'multa (AIMU)',
        {
            'valor_multa': 'Valor da multa em reais; na diária, o valor por dia.',
            'tipo_multa': 'simples ou diaria.',
            'reincidente': 'Se o texto diz que o autuado é reincidente.',
            'nro_notificacao': NOTIFICACAO,
        },
    ),
}


def _literal(texto: str | None) -> str:
    return 'NULL' if texto is None else "'" + texto.replace("'", "''") + "'"


def comentar_views(apagar: bool = False) -> None:
    """COMMENT ON nas views e nas colunas; com ``apagar``, volta tudo a NULL."""
    views = {VIEW_BASE: (COMENTARIO_DAS_VIEWS[VIEW_BASE], {})}
    for view, (nome, colunas) in SUBTIPOS.items():
        views[view] = (
            f'Um auto de {nome} por linha: as colunas de {VIEW_BASE} mais os campos '
            'próprios do tipo.',
            colunas,
        )
    # exec_driver_sql: o texto vai como está (sem tratar ":" como parâmetro)
    conexao = op.get_bind()
    for view, (comentario, proprias) in views.items():
        alvo = f'auto_infracao.{view}'
        conexao.exec_driver_sql(
            f'COMMENT ON VIEW {alvo} IS {_literal(None if apagar else comentario)}'
        )
        for coluna, texto in {**COLUNAS_DA_BASE, **proprias}.items():
            conexao.exec_driver_sql(
                f'COMMENT ON COLUMN {alvo}.{coluna} '
                f'IS {_literal(None if apagar else texto)}'
            )


# --------------------------------------------------------------------------- migração


def upgrade() -> None:
    comentar_views()
    # ### commands auto generated by Alembic - please adjust! ###
    op.alter_column('auto_advertencia', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_advertencia', 'nro_notificacao',
               existing_type=sa.TEXT(),
               comment='Notificação descumprida que deu origem ao auto (AAAA-NNNNNN/TEC/NOT-NNNN).',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_advertencia',
        'Campos próprios do auto de advertência (AIAD); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_apreensao', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_apreensao', 'fiel_depositario',
               existing_type=sa.TEXT(),
               comment='Quem ficou como fiel depositário dos bens, como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_apreensao', 'destinacao',
               existing_type=sa.TEXT(),
               comment='O que foi ou deve ser feito com os bens (ex.: doação; soltura; encaminhado ao CETAS).',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_apreensao',
        'Campos próprios do auto de apreensão (AIAP); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_demolicao', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_demolicao', 'obra_demolida',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Cada construção ou obra a demolir, como no texto.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('auto_demolicao', 'area_restricao_legal_uso',
               existing_type=sa.TEXT(),
               comment='Área com restrição legal de uso atingida (APP, unidade de conservação, reserva legal), como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_demolicao',
        'Campos próprios do auto de demolição (AIDM); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_destruicao_fornos', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'qtd_fornos',
               existing_type=sa.INTEGER(),
               comment='Quantidade de fornos destruídos.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'tipo_forno',
               existing_type=sa.TEXT(),
               comment='Tipo do forno (ex.: iglu; rabo-quente).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'capacidade_por_forno',
               existing_type=sa.NUMERIC(),
               comment='Capacidade de cada forno, em metros de carvão.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'situacao_forno',
               existing_type=sa.TEXT(),
               comment='ativo ou inativo, se o texto diz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_destruicao_fornos',
        'Campos próprios do auto de destruição de fornos para produção de carvão vegetal (AIDF); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_destruicao_produtos', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_destruicao_produtos',
        'Campos próprios do auto de destruição ou inutilização de produtos (AIDP); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_embargo', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_embargo', 'modalidade',
               existing_type=sa.TEXT(),
               comment='temporario ou definitivo, se o texto diz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_embargo', 'objeto_embargado',
               existing_type=sa.TEXT(),
               comment='Obra, atividade ou área embargada.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_embargo', 'area_restricao_legal_uso',
               existing_type=sa.TEXT(),
               comment='Área com restrição legal de uso atingida (APP, unidade de conservação, reserva legal), como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_embargo',
        'Campos próprios do auto de embargo (AIEM); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_infracao', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave do auto (a mesma nas tabelas dos subtipos).',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'extracao_id',
               existing_type=sa.BIGINT(),
               comment='Extração de onde o auto veio (extracao).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'orgao_autuante',
               existing_type=sa.TEXT(),
               comment='Órgão que aplica a penalidade, como no texto: CRA, IMA, INEMA, CEPRAM ou outro.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'dt_lavratura',
               existing_type=sa.DATE(),
               comment='Data em que o auto foi lavrado (a do início do texto); não é a da constatação.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'conduta',
               existing_type=sa.TEXT(),
               comment='Resumo da infração cometida (o que vem depois de "por" ou "pelo").',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'local_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Onde a infração ocorreu (endereco); nulo se o texto não diz ou se foi constatada na sede ou no sistema do órgão.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'dt_constatacao',
               existing_type=sa.DATE(),
               comment='Data em que a infração foi constatada.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'hr_constatacao',
               existing_type=postgresql.TIME(),
               comment='Hora em que a infração foi constatada.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'area_hectare',
               existing_type=sa.NUMERIC(),
               comment='Área atingida em hectares, se o texto informa.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'gravidade',
               existing_type=sa.TEXT(),
               comment='leve, grave ou gravissima, só quando o texto classifica a infração.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'nro_lacre',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Números dos lacres citados.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'especie_citada',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Espécies da fauna ou da flora citadas, como no texto.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'endereco_autuado_id',
               existing_type=sa.BIGINT(),
               comment='Endereço do autuado como no texto (endereco); nulo se o texto não traz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'pontos',
               existing_type=Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment='Pontos do texto (local de constatação, fornos, referências) em SIRGAS 2000, convertidos do datum citado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'poligonos',
               existing_type=Geometry(geometry_type='MULTIPOLYGON', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment='Áreas delimitadas por vértices no texto, um polígono por área, em SIRGAS 2000.',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_infracao',
        'Parte comum dos autos, lida do texto. Os campos de cada tipo ficam na tabela do subtipo (auto_multa, auto_interdicao...), com a mesma chave; para consultar, use as views vw_auto_*.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_interdicao', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'modalidade',
               existing_type=sa.TEXT(),
               comment='temporaria ou definitiva, se o texto diz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'atividade_interditada',
               existing_type=sa.TEXT(),
               comment='Atividade, obra ou empreendimento interditado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'excecao_interdicao',
               existing_type=sa.TEXT(),
               comment='O que continua permitido apesar da interdição (ex.: uso humano e dessedentação animal).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'condicao',
               existing_type=sa.TEXT(),
               comment='O que encerra a interdição (ex.: obtenção da licença).',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_interdicao',
        'Campos próprios do auto de interdição (AIIN); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('auto_multa', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'valor_multa',
               existing_type=sa.NUMERIC(precision=14, scale=2),
               comment='Valor da multa em reais; na multa diária, o valor por dia.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'tipo_multa',
               existing_type=sa.TEXT(),
               comment='simples ou diaria.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'reincidente',
               existing_type=sa.BOOLEAN(),
               comment='Se o texto diz que o autuado é reincidente.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'nro_notificacao',
               existing_type=sa.TEXT(),
               comment='Notificação descumprida que deu origem ao auto (AAAA-NNNNNN/TEC/NOT-NNNN).',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'auto_multa',
        'Campos próprios do auto de multa (AIMU); a parte comum está em auto_infracao, com a mesma chave.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('autuado', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('autuado', 'pessoa_id',
               existing_type=sa.BIGINT(),
               comment='Pessoa autuada (pessoa).',
               existing_nullable=False,
               schema='auto_infracao')
    op.create_table_comment(
        'autuado',
        'Pessoas autuadas em cada auto, como no CERBERUS (PROCESSO_CLIENTE com gerador_acao falso). Escrita por sincronizar_autuados.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('bem_produto_autuado', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave do item; a ordem do texto.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao) a que a linha pertence; apagada com ele.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'descricao',
               existing_type=sa.TEXT(),
               comment='O que é o item, sem a quantidade (ex.: carvão vegetal; motosserra STIHL 051).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'quantidade',
               existing_type=sa.NUMERIC(),
               comment='Quantidade do item.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'unidade',
               existing_type=sa.TEXT(),
               comment='Unidade da quantidade como no texto (ex.: st; m³; kg).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'valor_avaliado',
               existing_type=sa.NUMERIC(precision=14, scale=2),
               comment='Valor em reais em que o item foi avaliado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'identificacao',
               existing_type=sa.TEXT(),
               comment='Placa, chassi, Renavam ou número de série, como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'bem_produto_autuado',
        'Bens apreendidos (AIAP) e produtos destruídos (AIDP), na ordem do texto (id).',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('coordenada_extraida', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave do par; a ordem do texto.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao) a que a linha pertence; apagada com ele.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'latitude',
               existing_type=sa.TEXT(),
               comment='Latitude como no texto (em UTM, o Y ou norte).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'longitude',
               existing_type=sa.TEXT(),
               comment='Longitude como no texto (em UTM, o X ou leste).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'fuso_utm',
               existing_type=sa.TEXT(),
               comment='Fuso UTM, quando o par está em UTM e o texto informa (ex.: 24L).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'tipo',
               existing_type=sa.TEXT(),
               comment='vertice (delimita uma área) ou ponto (local de constatação, referência).',
               existing_nullable=False,
               schema='auto_infracao')
    op.create_table_comment(
        'coordenada_extraida',
        'Pares de coordenadas como estão no texto do auto, na ordem do id. Os válidos viram pontos e poligonos do auto.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('endereco', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave do endereço.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('endereco', 'localidade',
               existing_type=sa.TEXT(),
               comment='Fazenda, sítio, povoado, assentamento, distrito ou "zona rural", como no texto; não é o município.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'logradouro',
               existing_type=sa.TEXT(),
               comment='Rua, avenida ou travessa, sem o número.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'numero',
               existing_type=sa.TEXT(),
               comment='Número do endereço (ex.: 123; s/n).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'complemento',
               existing_type=sa.TEXT(),
               comment='Complemento (ex.: galpão 2; lote 5).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'bairro',
               existing_type=sa.TEXT(),
               comment='Bairro.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'rodovia',
               existing_type=sa.TEXT(),
               comment='Rodovia e km (ex.: BA 459, km 65).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'cep',
               existing_type=sa.TEXT(),
               comment='CEP.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'municipio',
               existing_type=sa.TEXT(),
               comment='Município, sem a UF (ex.: Pilão Arcado).',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'endereco',
        'Endereços citados no texto de um auto: o do autuado e o local da infração. Apagados com o auto.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('exigencia', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave da exigência; a ordem do texto.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('exigencia', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment='Auto (auto_infracao) a que a linha pertence; apagada com ele.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('exigencia', 'descricao',
               existing_type=sa.TEXT(),
               comment='O que o autuado deve fazer, como no texto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('exigencia', 'prazo_dias',
               existing_type=sa.INTEGER(),
               comment='Prazo em dias para cumprir a medida (0 = imediato).',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'exigencia',
        'Medidas que o autuado deve cumprir (advertência e embargo), na ordem do texto (id).',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('extracao', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave da extração.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('extracao', 'campos_regex',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Campos lidos pela regex (não pedidos ao LLM).',
               existing_comment='Campos lidos pela regex.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('extracao', 'erro_llm',
               existing_type=sa.TEXT(),
               comment='Falha do LLM (Ollama fora do ar, JSON fora do esquema); nulo se ele respondeu ou não foi chamado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('extracao', 'alertas',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Alertas para revisão: incoerências do texto (lavratura distante da formação, constatação depois da lavratura) e autuado_diferente_do_cerberus.',
               existing_comment='Incoerências do texto para revisão.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('extracao', 'extraido_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Quando a extração foi gravada.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='auto_infracao')
    op.create_table_comment(
        'extracao',
        'Controle de cada extração do texto de um auto do silver (regex e, se chamado, LLM). Uma por auto; apagá-la apaga o auto extraído.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('pessoa', 'id',
               existing_type=sa.BIGINT(),
               comment='Chave da pessoa.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.alter_column('pessoa', 'tipo_documento',
               existing_type=sa.TEXT(),
               comment='CPF ou CNPJ; nulo se o cliente não tem documento válido.',
               existing_nullable=True,
               schema='auto_infracao')
    op.create_table_comment(
        'pessoa',
        'Pessoas autuadas, do cadastro de clientes do CERBERUS. Única pelo CPF/CNPJ válido; sem documento válido, uma por cliente.',
        existing_comment=None,
        schema='auto_infracao'
    )
    op.alter_column('tipo_ato', 'id',
               existing_type=sa.INTEGER(),
               comment='Chave do tipo.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=2147483647, cycle=False, cache=1),
               schema='dominio')
    op.alter_column('tipo_ato', 'nome',
               existing_type=sa.TEXT(),
               comment='Nome do tipo (ex.: Auto de Infração de Multa).',
               existing_nullable=False,
               schema='dominio')
    op.alter_column('tipo_ato', 'sigla',
               existing_type=sa.TEXT(),
               comment='Sigla do tipo (ex.: AIMU); escolhe a tabela do subtipo do auto.',
               existing_nullable=True,
               schema='dominio')
    op.create_table_comment(
        'tipo_ato',
        'Tipos de ato; no CERBERUS, os tipos de processo dos autos (TIPO_PROCESSO), vindos do ETL.',
        existing_comment=None,
        schema='dominio'
    )
    op.alter_column('auto_infracao', 'processo_id',
               existing_type=sa.TEXT(),
               comment='Chave do processo no CERBERUS (PROCESSO).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao', 'numero',
               existing_type=sa.TEXT(),
               comment='Número do auto (ex.: 2023-001073/TEC/AIMU-0081).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'sigla_tipo',
               existing_type=sa.TEXT(),
               comment='Sigla do tipo de processo (ex.: AIMU, AIIN).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao', 'tipo_auto',
               existing_type=sa.TEXT(),
               comment='Nome do tipo de processo (ex.: Auto de Infração de Multa).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao', 'data_formacao',
               existing_type=postgresql.TIMESTAMP(),
               comment='Data de formação do processo no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'descricao',
               existing_type=sa.TEXT(),
               comment='Descrição livre do processo no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'uf',
               existing_type=sa.TEXT(),
               comment='UF do processo; BA quando o CERBERUS não informa.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'municipio_id',
               existing_type=sa.TEXT(),
               comment='Código do município no CERBERUS (MUNICIPIO).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'municipio',
               existing_type=sa.TEXT(),
               comment='Município do processo no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'codigo_ibge',
               existing_type=sa.TEXT(),
               comment='Código IBGE do município; nulo se o CERBERUS traz 0.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'num_procedimento_sei',
               existing_type=sa.TEXT(),
               comment='Número do procedimento no SEI, só os dígitos.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'numero_sei',
               existing_type=sa.TEXT(),
               comment='Número do procedimento no SEI, formatado (000.0000.0000.0000000-00).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'link_sei',
               existing_type=sa.TEXT(),
               comment='Link do procedimento no SEI.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'documento_sei_id',
               existing_type=sa.TEXT(),
               comment='Documento SEI mais recente do tipo auto de infração.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'qtd_documentos_sei',
               existing_type=sa.INTEGER(),
               comment='Quantos documentos SEI o processo tem.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'emitido',
               existing_type=sa.BOOLEAN(),
               comment='Se o auto foi emitido (AUTO_INFRACAO.emitido).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'fundamento_legal',
               existing_type=sa.TEXT(),
               comment='Fundamento legal da penalidade, como no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'disposicao_infringida',
               existing_type=sa.TEXT(),
               comment='Dispositivo legal infringido, como no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'texto_auto_infracao',
               existing_type=sa.TEXT(),
               comment='Texto do auto, de onde a extração (regex + LLM) lê os campos do esquema auto_infracao.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'qtd_pontos',
               existing_type=sa.INTEGER(),
               comment='Quantos pontos válidos (auto_infracao_coordenada) formam geom.',
               existing_nullable=False,
               existing_server_default=sa.text('0'),
               schema='silver')
    op.alter_column('auto_infracao', 'geom',
               existing_type=Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment='Pontos válidos do auto em SIRGAS 2000; nulo sem coordenada válida.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('auto_infracao', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.create_table_comment(
        'auto_infracao',
        'Autos de infração do CERBERUS (PROCESSO dos 8 tipos de auto, não excluídos, com AUTO_INFRACAO, MUNICIPIO e PROCESSO_SEI), como o ETL carrega. Um registro por auto.',
        existing_comment=None,
        schema='silver'
    )
    op.alter_column('auto_infracao_coordenada', 'coordenadas_id',
               existing_type=sa.TEXT(),
               comment='Chave do ponto no CERBERUS (COORDENADAS).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'processo_id',
               existing_type=sa.TEXT(),
               comment='Auto do ponto (auto_infracao).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'latitude_origem',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment='Latitude como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'longitude_origem',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment='Longitude como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'latitude',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment='Latitude dentro da Bahia (original ou corrigida); nula se inválida.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'longitude',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment='Longitude dentro da Bahia (original ou corrigida); nula se inválida.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'situacao',
               existing_type=sa.TEXT(),
               comment='original (já estava na Bahia), corrigida (sinal trocado, separador decimal perdido ou lat/long invertidas) ou invalida (sem conserto).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'geom',
               existing_type=Geometry(geometry_type='POINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment='O ponto em SIRGAS 2000; nulo se inválido.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.create_table_comment(
        'auto_infracao_coordenada',
        'Pontos dos autos na tabela COORDENADAS do CERBERUS, com o valor original e o corrigido.',
        existing_comment=None,
        schema='silver'
    )
    op.alter_column('cliente', 'cliente_id',
               existing_type=sa.TEXT(),
               comment='Chave do cliente no CERBERUS (CLIENTE).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('cliente', 'cpf',
               existing_type=sa.TEXT(),
               comment='CPF como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'cnpj',
               existing_type=sa.TEXT(),
               comment='CNPJ como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'rg',
               existing_type=sa.TEXT(),
               comment='RG como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'denunciante',
               existing_type=sa.TEXT(),
               comment='1 se o cliente está marcado como denunciante; 0 ou nulo se não.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'excluido',
               existing_type=sa.BOOLEAN(),
               comment='Se o cliente está marcado como excluído no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('cliente', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.create_table_comment(
        'cliente',
        'Clientes do CERBERUS (CLIENTE) ligados a algum auto: os autuados e o gerador dos processos. CPF/CNPJ como estão, sem validação.',
        existing_comment=None,
        schema='silver'
    )
    op.alter_column('etl_execucao', 'id',
               existing_type=sa.BIGINT(),
               comment='Número da carga.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='silver')
    op.alter_column('etl_execucao', 'processo',
               existing_type=sa.TEXT(),
               comment='O que foi carregado (autos_infracao).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'inicio',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Início da execução (antes da extração).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'fim',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Fim da execução (gravação desta linha).',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('etl_execucao', 'lidos',
               existing_type=sa.INTEGER(),
               comment='Autos lidos do CERBERUS.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'inseridos',
               existing_type=sa.INTEGER(),
               comment='Autos novos no silver.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'atualizados',
               existing_type=sa.INTEGER(),
               comment='Autos que já existiam e mudaram.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'removidos',
               existing_type=sa.INTEGER(),
               comment='Autos que sumiram do CERBERUS e foram apagados.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'detalhes',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment='Resumo da carga: autos, coordenadas, clientes e vínculos.',
               existing_nullable=True,
               schema='silver')
    op.create_table_comment(
        'etl_execucao',
        'Histórico das execuções do ETL, uma linha por carga.',
        existing_comment=None,
        schema='silver'
    )
    op.alter_column('processo_cliente', 'processo_id',
               existing_type=sa.TEXT(),
               comment='Auto (auto_infracao).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('processo_cliente', 'cliente_id',
               existing_type=sa.TEXT(),
               comment='Cliente ligado ao auto (cliente).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('processo_cliente', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('processo_cliente', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.create_table_comment(
        'processo_cliente',
        'Vínculos dos autos com os clientes (PROCESSO_CLIENTE). Num auto, gerador_acao falso é o autuado; verdadeiro, quem gerou o processo (o "CRA").',
        existing_comment=None,
        schema='silver'
    )
    # ### end Alembic commands ###


def downgrade() -> None:
    comentar_views(apagar=True)
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_table_comment(
        'processo_cliente',
        existing_comment='Vínculos dos autos com os clientes (PROCESSO_CLIENTE). Num auto, gerador_acao falso é o autuado; verdadeiro, quem gerou o processo (o "CRA").',
        schema='silver'
    )
    op.alter_column('processo_cliente', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('processo_cliente', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('processo_cliente', 'cliente_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Cliente ligado ao auto (cliente).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('processo_cliente', 'processo_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Auto (auto_infracao).',
               existing_nullable=False,
               schema='silver')
    op.drop_table_comment(
        'etl_execucao',
        existing_comment='Histórico das execuções do ETL, uma linha por carga.',
        schema='silver'
    )
    op.alter_column('etl_execucao', 'detalhes',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               comment=None,
               existing_comment='Resumo da carga: autos, coordenadas, clientes e vínculos.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('etl_execucao', 'removidos',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Autos que sumiram do CERBERUS e foram apagados.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'atualizados',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Autos que já existiam e mudaram.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'inseridos',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Autos novos no silver.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'lidos',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Autos lidos do CERBERUS.',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'fim',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Fim da execução (gravação desta linha).',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('etl_execucao', 'inicio',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Início da execução (antes da extração).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'processo',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='O que foi carregado (autos_infracao).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('etl_execucao', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Número da carga.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='silver')
    op.drop_table_comment(
        'cliente',
        existing_comment='Clientes do CERBERUS (CLIENTE) ligados a algum auto: os autuados e o gerador dos processos. CPF/CNPJ como estão, sem validação.',
        schema='silver'
    )
    op.alter_column('cliente', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('cliente', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('cliente', 'excluido',
               existing_type=sa.BOOLEAN(),
               comment=None,
               existing_comment='Se o cliente está marcado como excluído no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'denunciante',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='1 se o cliente está marcado como denunciante; 0 ou nulo se não.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'rg',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='RG como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'cnpj',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='CNPJ como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'cpf',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='CPF como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('cliente', 'cliente_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Chave do cliente no CERBERUS (CLIENTE).',
               existing_nullable=False,
               schema='silver')
    op.drop_table_comment(
        'auto_infracao_coordenada',
        existing_comment='Pontos dos autos na tabela COORDENADAS do CERBERUS, com o valor original e o corrigido.',
        schema='silver'
    )
    op.alter_column('auto_infracao_coordenada', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'geom',
               existing_type=Geometry(geometry_type='POINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment=None,
               existing_comment='O ponto em SIRGAS 2000; nulo se inválido.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'situacao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='original (já estava na Bahia), corrigida (sinal trocado, separador decimal perdido ou lat/long invertidas) ou invalida (sem conserto).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'longitude',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment=None,
               existing_comment='Longitude dentro da Bahia (original ou corrigida); nula se inválida.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'latitude',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment=None,
               existing_comment='Latitude dentro da Bahia (original ou corrigida); nula se inválida.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'longitude_origem',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment=None,
               existing_comment='Longitude como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'latitude_origem',
               existing_type=sa.DOUBLE_PRECISION(precision=53),
               comment=None,
               existing_comment='Latitude como está no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'processo_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Auto do ponto (auto_infracao).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao_coordenada', 'coordenadas_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Chave do ponto no CERBERUS (COORDENADAS).',
               existing_nullable=False,
               schema='silver')
    op.drop_table_comment(
        'auto_infracao',
        existing_comment='Autos de infração do CERBERUS (PROCESSO dos 8 tipos de auto, não excluídos, com AUTO_INFRACAO, MUNICIPIO e PROCESSO_SEI), como o ETL carrega. Um registro por auto.',
        schema='silver'
    )
    op.alter_column('auto_infracao', 'atualizado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Última vez que o ETL mudou algum valor da linha.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('auto_infracao', 'carregado_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Quando a linha entrou no silver pela primeira vez.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='silver')
    op.alter_column('auto_infracao', 'geom',
               existing_type=Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment=None,
               existing_comment='Pontos válidos do auto em SIRGAS 2000; nulo sem coordenada válida.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'qtd_pontos',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Quantos pontos válidos (auto_infracao_coordenada) formam geom.',
               existing_nullable=False,
               existing_server_default=sa.text('0'),
               schema='silver')
    op.alter_column('auto_infracao', 'texto_auto_infracao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Texto do auto, de onde a extração (regex + LLM) lê os campos do esquema auto_infracao.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'disposicao_infringida',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Dispositivo legal infringido, como no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'fundamento_legal',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Fundamento legal da penalidade, como no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'emitido',
               existing_type=sa.BOOLEAN(),
               comment=None,
               existing_comment='Se o auto foi emitido (AUTO_INFRACAO.emitido).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'qtd_documentos_sei',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Quantos documentos SEI o processo tem.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'documento_sei_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Documento SEI mais recente do tipo auto de infração.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'link_sei',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Link do procedimento no SEI.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'numero_sei',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Número do procedimento no SEI, formatado (000.0000.0000.0000000-00).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'num_procedimento_sei',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Número do procedimento no SEI, só os dígitos.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'codigo_ibge',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Código IBGE do município; nulo se o CERBERUS traz 0.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'municipio',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Município do processo no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'municipio_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Código do município no CERBERUS (MUNICIPIO).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'uf',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='UF do processo; BA quando o CERBERUS não informa.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'descricao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Descrição livre do processo no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'data_formacao',
               existing_type=postgresql.TIMESTAMP(),
               comment=None,
               existing_comment='Data de formação do processo no CERBERUS.',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'tipo_auto',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Nome do tipo de processo (ex.: Auto de Infração de Multa).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao', 'sigla_tipo',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Sigla do tipo de processo (ex.: AIMU, AIIN).',
               existing_nullable=False,
               schema='silver')
    op.alter_column('auto_infracao', 'numero',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Número do auto (ex.: 2023-001073/TEC/AIMU-0081).',
               existing_nullable=True,
               schema='silver')
    op.alter_column('auto_infracao', 'processo_id',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Chave do processo no CERBERUS (PROCESSO).',
               existing_nullable=False,
               schema='silver')
    op.drop_table_comment(
        'tipo_ato',
        existing_comment='Tipos de ato; no CERBERUS, os tipos de processo dos autos (TIPO_PROCESSO), vindos do ETL.',
        schema='dominio'
    )
    op.alter_column('tipo_ato', 'sigla',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Sigla do tipo (ex.: AIMU); escolhe a tabela do subtipo do auto.',
               existing_nullable=True,
               schema='dominio')
    op.alter_column('tipo_ato', 'nome',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Nome do tipo (ex.: Auto de Infração de Multa).',
               existing_nullable=False,
               schema='dominio')
    op.alter_column('tipo_ato', 'id',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Chave do tipo.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=2147483647, cycle=False, cache=1),
               schema='dominio')
    op.drop_table_comment(
        'pessoa',
        existing_comment='Pessoas autuadas, do cadastro de clientes do CERBERUS. Única pelo CPF/CNPJ válido; sem documento válido, uma por cliente.',
        schema='auto_infracao'
    )
    op.alter_column('pessoa', 'tipo_documento',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='CPF ou CNPJ; nulo se o cliente não tem documento válido.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('pessoa', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave da pessoa.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'extracao',
        existing_comment='Controle de cada extração do texto de um auto do silver (regex e, se chamado, LLM). Uma por auto; apagá-la apaga o auto extraído.',
        schema='auto_infracao'
    )
    op.alter_column('extracao', 'extraido_em',
               existing_type=postgresql.TIMESTAMP(timezone=True),
               comment=None,
               existing_comment='Quando a extração foi gravada.',
               existing_nullable=False,
               existing_server_default=sa.text('now()'),
               schema='auto_infracao')
    op.alter_column('extracao', 'alertas',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Incoerências do texto para revisão.',
               existing_comment='Alertas para revisão: incoerências do texto (lavratura distante da formação, constatação depois da lavratura) e autuado_diferente_do_cerberus.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('extracao', 'erro_llm',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Falha do LLM (Ollama fora do ar, JSON fora do esquema); nulo se ele respondeu ou não foi chamado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('extracao', 'campos_regex',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment='Campos lidos pela regex.',
               existing_comment='Campos lidos pela regex (não pedidos ao LLM).',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('extracao', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave da extração.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'exigencia',
        existing_comment='Medidas que o autuado deve cumprir (advertência e embargo), na ordem do texto (id).',
        schema='auto_infracao'
    )
    op.alter_column('exigencia', 'prazo_dias',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Prazo em dias para cumprir a medida (0 = imediato).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('exigencia', 'descricao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='O que o autuado deve fazer, como no texto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('exigencia', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao) a que a linha pertence; apagada com ele.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('exigencia', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave da exigência; a ordem do texto.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'endereco',
        existing_comment='Endereços citados no texto de um auto: o do autuado e o local da infração. Apagados com o auto.',
        schema='auto_infracao'
    )
    op.alter_column('endereco', 'municipio',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Município, sem a UF (ex.: Pilão Arcado).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'cep',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='CEP.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'rodovia',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Rodovia e km (ex.: BA 459, km 65).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'bairro',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Bairro.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'complemento',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Complemento (ex.: galpão 2; lote 5).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'numero',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Número do endereço (ex.: 123; s/n).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'logradouro',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Rua, avenida ou travessa, sem o número.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'localidade',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Fazenda, sítio, povoado, assentamento, distrito ou "zona rural", como no texto; não é o município.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('endereco', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave do endereço.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'coordenada_extraida',
        existing_comment='Pares de coordenadas como estão no texto do auto, na ordem do id. Os válidos viram pontos e poligonos do auto.',
        schema='auto_infracao'
    )
    op.alter_column('coordenada_extraida', 'tipo',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='vertice (delimita uma área) ou ponto (local de constatação, referência).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'fuso_utm',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Fuso UTM, quando o par está em UTM e o texto informa (ex.: 24L).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'longitude',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Longitude como no texto (em UTM, o X ou leste).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'latitude',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Latitude como no texto (em UTM, o Y ou norte).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao) a que a linha pertence; apagada com ele.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('coordenada_extraida', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave do par; a ordem do texto.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'bem_produto_autuado',
        existing_comment='Bens apreendidos (AIAP) e produtos destruídos (AIDP), na ordem do texto (id).',
        schema='auto_infracao'
    )
    op.alter_column('bem_produto_autuado', 'identificacao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Placa, chassi, Renavam ou número de série, como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'valor_avaliado',
               existing_type=sa.NUMERIC(precision=14, scale=2),
               comment=None,
               existing_comment='Valor em reais em que o item foi avaliado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'unidade',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Unidade da quantidade como no texto (ex.: st; m³; kg).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'quantidade',
               existing_type=sa.NUMERIC(),
               comment=None,
               existing_comment='Quantidade do item.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'descricao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='O que é o item, sem a quantidade (ex.: carvão vegetal; motosserra STIHL 051).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao) a que a linha pertence; apagada com ele.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('bem_produto_autuado', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave do item; a ordem do texto.',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'autuado',
        existing_comment='Pessoas autuadas em cada auto, como no CERBERUS (PROCESSO_CLIENTE com gerador_acao falso). Escrita por sincronizar_autuados.',
        schema='auto_infracao'
    )
    op.alter_column('autuado', 'pessoa_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Pessoa autuada (pessoa).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('autuado', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao).',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_multa',
        existing_comment='Campos próprios do auto de multa (AIMU); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_multa', 'nro_notificacao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Notificação descumprida que deu origem ao auto (AAAA-NNNNNN/TEC/NOT-NNNN).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'reincidente',
               existing_type=sa.BOOLEAN(),
               comment=None,
               existing_comment='Se o texto diz que o autuado é reincidente.',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'tipo_multa',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='simples ou diaria.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'valor_multa',
               existing_type=sa.NUMERIC(precision=14, scale=2),
               comment=None,
               existing_comment='Valor da multa em reais; na multa diária, o valor por dia.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_multa', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_interdicao',
        existing_comment='Campos próprios do auto de interdição (AIIN); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_interdicao', 'condicao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='O que encerra a interdição (ex.: obtenção da licença).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'excecao_interdicao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='O que continua permitido apesar da interdição (ex.: uso humano e dessedentação animal).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'atividade_interditada',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Atividade, obra ou empreendimento interditado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'modalidade',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='temporaria ou definitiva, se o texto diz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_interdicao', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_infracao',
        existing_comment='Parte comum dos autos, lida do texto. Os campos de cada tipo ficam na tabela do subtipo (auto_multa, auto_interdicao...), com a mesma chave; para consultar, use as views vw_auto_*.',
        schema='auto_infracao'
    )
    op.alter_column('auto_infracao', 'poligonos',
               existing_type=Geometry(geometry_type='MULTIPOLYGON', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment=None,
               existing_comment='Áreas delimitadas por vértices no texto, um polígono por área, em SIRGAS 2000.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'pontos',
               existing_type=Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True),
               comment=None,
               existing_comment='Pontos do texto (local de constatação, fornos, referências) em SIRGAS 2000, convertidos do datum citado.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'endereco_autuado_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Endereço do autuado como no texto (endereco); nulo se o texto não traz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'especie_citada',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment=None,
               existing_comment='Espécies da fauna ou da flora citadas, como no texto.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'nro_lacre',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment=None,
               existing_comment='Números dos lacres citados.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'gravidade',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='leve, grave ou gravissima, só quando o texto classifica a infração.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'area_hectare',
               existing_type=sa.NUMERIC(),
               comment=None,
               existing_comment='Área atingida em hectares, se o texto informa.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'hr_constatacao',
               existing_type=postgresql.TIME(),
               comment=None,
               existing_comment='Hora em que a infração foi constatada.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'dt_constatacao',
               existing_type=sa.DATE(),
               comment=None,
               existing_comment='Data em que a infração foi constatada.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'local_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Onde a infração ocorreu (endereco); nulo se o texto não diz ou se foi constatada na sede ou no sistema do órgão.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'conduta',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Resumo da infração cometida (o que vem depois de "por" ou "pelo").',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'dt_lavratura',
               existing_type=sa.DATE(),
               comment=None,
               existing_comment='Data em que o auto foi lavrado (a do início do texto); não é a da constatação.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'orgao_autuante',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Órgão que aplica a penalidade, como no texto: CRA, IMA, INEMA, CEPRAM ou outro.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'extracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Extração de onde o auto veio (extracao).',
               existing_nullable=False,
               schema='auto_infracao')
    op.alter_column('auto_infracao', 'id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Chave do auto (a mesma nas tabelas dos subtipos).',
               existing_nullable=False,
               existing_server_default=sa.Identity(always=True, start=1, increment=1, minvalue=1, maxvalue=9223372036854775807, cycle=False, cache=1),
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_embargo',
        existing_comment='Campos próprios do auto de embargo (AIEM); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_embargo', 'area_restricao_legal_uso',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Área com restrição legal de uso atingida (APP, unidade de conservação, reserva legal), como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_embargo', 'objeto_embargado',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Obra, atividade ou área embargada.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_embargo', 'modalidade',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='temporario ou definitivo, se o texto diz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_embargo', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_destruicao_produtos',
        existing_comment='Campos próprios do auto de destruição ou inutilização de produtos (AIDP); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_destruicao_produtos', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_destruicao_fornos',
        existing_comment='Campos próprios do auto de destruição de fornos para produção de carvão vegetal (AIDF); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_destruicao_fornos', 'situacao_forno',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='ativo ou inativo, se o texto diz.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'capacidade_por_forno',
               existing_type=sa.NUMERIC(),
               comment=None,
               existing_comment='Capacidade de cada forno, em metros de carvão.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'tipo_forno',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Tipo do forno (ex.: iglu; rabo-quente).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'qtd_fornos',
               existing_type=sa.INTEGER(),
               comment=None,
               existing_comment='Quantidade de fornos destruídos.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_destruicao_fornos', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_demolicao',
        existing_comment='Campos próprios do auto de demolição (AIDM); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_demolicao', 'area_restricao_legal_uso',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Área com restrição legal de uso atingida (APP, unidade de conservação, reserva legal), como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_demolicao', 'obra_demolida',
               existing_type=postgresql.ARRAY(sa.TEXT()),
               comment=None,
               existing_comment='Cada construção ou obra a demolir, como no texto.',
               existing_nullable=False,
               existing_server_default=sa.text("'{}'::text[]"),
               schema='auto_infracao')
    op.alter_column('auto_demolicao', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_apreensao',
        existing_comment='Campos próprios do auto de apreensão (AIAP); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_apreensao', 'destinacao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='O que foi ou deve ser feito com os bens (ex.: doação; soltura; encaminhado ao CETAS).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_apreensao', 'fiel_depositario',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Quem ficou como fiel depositário dos bens, como no texto.',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_apreensao', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    op.drop_table_comment(
        'auto_advertencia',
        existing_comment='Campos próprios do auto de advertência (AIAD); a parte comum está em auto_infracao, com a mesma chave.',
        schema='auto_infracao'
    )
    op.alter_column('auto_advertencia', 'nro_notificacao',
               existing_type=sa.TEXT(),
               comment=None,
               existing_comment='Notificação descumprida que deu origem ao auto (AAAA-NNNNNN/TEC/NOT-NNNN).',
               existing_nullable=True,
               schema='auto_infracao')
    op.alter_column('auto_advertencia', 'auto_infracao_id',
               existing_type=sa.BIGINT(),
               comment=None,
               existing_comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
               existing_nullable=False,
               schema='auto_infracao')
    # ### end Alembic commands ###
