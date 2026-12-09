"""views vw_auto_* sem o controle da extração, qtd_autuados e codigo_ibge

As views ``vw_auto_*`` são para quem consulta os autos e deixam de trazer:

- o controle da extração: ``modelo`` (como o auto foi extraído, com o nome do modelo
  do LLM), ``erro_llm`` (a falha do LLM), ``alertas`` e ``extraido_em``. Continuam na
  tabela ``auto_infracao.extracao``;
- ``qtd_autuados`` (os autuados continuam em ``autuados`` e ``autuados_documento``);
- ``codigo_ibge`` (continua em ``silver.auto_infracao``).

E ``data_formacao`` passa a se chamar ``dt_formacao``, como as outras datas
(``dt_lavratura``, ``dt_constatacao``); em ``silver.auto_infracao`` o nome não muda.

Postgres não tira coluna de view com ``CREATE OR REPLACE``: as views são apagadas e
criadas de novo (as dos subtipos dependem de ``vw_auto_infracao``) e, como perdem os
comentários, são comentadas de novo (os textos da 0007, com o ``alertas`` da 0008).

Revisão: 0009
Anterior: 0008
Criada em: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0009'
down_revision: str | Sequence[str] | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ESQUEMA = 'auto_infracao'


def _sql(texto: str) -> None:
    op.execute(sa.text(texto))


# --------------------------------------------------------------------------- views
# como na 0006, a não ser pelas colunas de controle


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


def _vw_auto_infracao(completa: bool) -> str:
    """A view base; ``completa`` é a da 0006 (com as colunas que a 0009 tira)."""
    qtd_autuados = (
        '\n        coalesce(au.qtd_autuados, 0) AS qtd_autuados,' if completa else ''
    )
    codigo_ibge = '\n        s.codigo_ibge,' if completa else ''
    formacao = 'data_formacao' if completa else 'dt_formacao'
    controle = (
        ',\n        x.modelo,\n        x.erro_llm,\n        x.alertas,\n        x.extraido_em'
        if completa
        else ''
    )
    return f"""
    CREATE VIEW {ESQUEMA}.vw_auto_infracao AS
    SELECT
        a.id,
        x.processo_id,
        s.numero,
        a.sigla_tipo,
        t.nome AS tipo_auto,
        s.data_formacao AS {formacao},
        a.orgao_autuante,
        a.dt_lavratura,
        a.gravidade,
        a.conduta,
        a.dt_constatacao,
        a.hr_constatacao,
        a.autuado_nome,
        au.autuados,
        au.autuados_documento,{qtd_autuados}
        {_endereco_em_texto('ea')} AS endereco_autuado,
        ea.municipio AS municipio_autuado,
        {_endereco_em_texto('li')} AS local_infracao,
        li.municipio AS municipio_infracao,
        s.municipio AS municipio_cerberus,{codigo_ibge}
        a.area_hectare,
        a.nro_lacre,
        a.especie_citada,
        a.sistema_referencia_espacial,
        a.pontos,
        a.poligonos,
        s.fundamento_legal,
        s.disposicao_infringida,
        s.num_procedimento_sei,
        s.link_sei{controle}
    FROM {ESQUEMA}.auto_infracao a
    JOIN {ESQUEMA}.extracao x ON a.extracao_id = x.id
    JOIN dominio.tipo_ato t ON a.tipo_ato_id = t.id
    JOIN silver.auto_infracao s ON x.processo_id = s.processo_id
    LEFT JOIN LATERAL (
        SELECT string_agg(pe.nome, '; ' ORDER BY pe.id) AS autuados,
               string_agg(pe.tipo_documento || ' ' || pe.nro_documento, '; '
                          ORDER BY pe.id) AS autuados_documento,
               count(*) AS qtd_autuados
          FROM {ESQUEMA}.autuado aa
          JOIN {ESQUEMA}.pessoa pe ON pe.id = aa.pessoa_id
         WHERE aa.auto_infracao_id = a.id
    ) au ON true
    LEFT JOIN {ESQUEMA}.endereco ea ON a.endereco_autuado_id = ea.id
    LEFT JOIN {ESQUEMA}.endereco li ON a.local_infracao_id = li.id;
"""


def _bens_em_texto(nome: str) -> str:
    """Bens/produtos do auto juntos em texto, a quantidade de itens e o valor."""
    item = (
        "concat_ws(' ', b.descricao, "
        "'(' || NULLIF(concat_ws(' ', trim_scale(b.quantidade), b.unidade), '') || ')')"
    )
    return f"""
        (SELECT string_agg({item}, '; ' ORDER BY b.id)
           FROM {ESQUEMA}.bem_produto_autuado b
          WHERE b.auto_infracao_id = v.id) AS {nome},
        (SELECT count(*)
           FROM {ESQUEMA}.bem_produto_autuado b
          WHERE b.auto_infracao_id = v.id) AS qtd_{nome},
        (SELECT sum(b.valor_avaliado)
           FROM {ESQUEMA}.bem_produto_autuado b
          WHERE b.auto_infracao_id = v.id) AS valor_avaliado_total"""


EXIGENCIAS_EM_TEXTO = f"""
        (SELECT string_agg(
                    e.descricao || coalesce(' (' || e.prazo_dias || ' dias)', ''),
                    '; ' ORDER BY e.id)
           FROM {ESQUEMA}.exigencia e
          WHERE e.auto_infracao_id = v.id) AS exigencia"""

# tabela do subtipo -> colunas próprias na view
COLUNAS_DAS_VIEWS = {
    'auto_advertencia': f"""
        s.nro_notificacao,{EXIGENCIAS_EM_TEXTO}""",
    'auto_apreensao': f"""
        s.fiel_depositario,
        s.destinacao,{_bens_em_texto('bem_apreendido')}""",
    'auto_destruicao_fornos': """
        s.qtd_fornos,
        s.tipo_forno,
        s.capacidade_por_forno,
        s.situacao_forno""",
    'auto_demolicao': """
        s.obra_demolida,
        s.area_restricao_legal_uso""",
    'auto_destruicao_produtos': _bens_em_texto('produto_destruido').lstrip(),
    'auto_embargo': f"""
        s.modalidade,
        s.objeto_embargado,
        s.area_restricao_legal_uso,{EXIGENCIAS_EM_TEXTO}""",
    'auto_interdicao': """
        s.modalidade,
        s.atividade_interditada,
        s.excecao_interdicao,
        s.condicao""",
    'auto_multa': """
        s.valor_multa,
        s.tipo_multa,
        s.reincidente,
        s.nro_notificacao""",
}


def _criar_views(completa: bool) -> None:
    _sql(_vw_auto_infracao(completa))
    for tabela, colunas in COLUNAS_DAS_VIEWS.items():
        _sql(f"""
            CREATE VIEW {ESQUEMA}.vw_{tabela} AS
            SELECT
                v.*,{colunas}
            FROM {ESQUEMA}.vw_auto_infracao v
            JOIN {ESQUEMA}.{tabela} s ON s.auto_infracao_id = v.id;
        """)


def _apagar_views() -> None:
    for tabela in COLUNAS_DAS_VIEWS:
        _sql(f'DROP VIEW {ESQUEMA}.vw_{tabela}')
    _sql(f'DROP VIEW {ESQUEMA}.vw_auto_infracao')


# --------------------------------------------------------------------------- comentários
# os textos da 0007, com o de alertas da 0008

VIEW_BASE = 'vw_auto_infracao'
COMENTARIO_DA_BASE = (
    'Um auto por linha: a parte comum lida do texto, os autuados do '
    'CERBERUS, endereços em texto, geometrias e os dados do processo no CERBERUS. '
    'As vw_auto_<subtipo> acrescentam os campos de cada tipo.'
)
COMENTARIO_DA_BASE_0007 = (
    'Um auto por linha: a parte comum lida do texto, os autuados do '
    'CERBERUS, endereços em texto, geometrias, os dados do processo no CERBERUS e o '
    'controle da extração. As vw_auto_<subtipo> acrescentam os campos de cada tipo.'
)
COLUNAS_DA_BASE = {
    'id': 'Chave do auto (auto_infracao.id).',
    'processo_id': 'Chave do processo no CERBERUS.',
    'numero': 'Número do auto (ex.: 2023-001073/TEC/AIMU-0081).',
    'sigla_tipo': 'Sigla do tipo de auto (ex.: AIMU).',
    'tipo_auto': 'Nome do tipo de auto (dominio.tipo_ato).',
    'dt_formacao': 'Data de formação do processo no CERBERUS.',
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
    'endereco_autuado': 'Endereço do autuado como no texto, em uma linha.',
    'municipio_autuado': 'Município do endereço do autuado, segundo o texto.',
    'local_infracao': 'Onde a infração ocorreu, segundo o texto, em uma linha.',
    'municipio_infracao': 'Município do local da infração, segundo o texto.',
    'municipio_cerberus': 'Município do processo no CERBERUS.',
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
}
# as que a 0009 tira (para o downgrade)
COLUNAS_TIRADAS = {
    'qtd_autuados': 'Quantos autuados o auto tem no CERBERUS.',
    'codigo_ibge': 'Código IBGE do município do processo no CERBERUS.',
    'modelo': "Como o auto foi extraído: 'regex' ou 'regex+<modelo do LLM>'.",
    'erro_llm': 'Falha do LLM, se houve.',
    'alertas': 'Alertas para revisão (incoerências do texto, vertices_reordenados, '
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


def _literal(texto: str) -> str:
    return "'" + texto.replace("'", "''") + "'"


def _comentar_views(comentario_da_base: str, colunas_da_base: dict[str, str]) -> None:
    views = {VIEW_BASE: (comentario_da_base, {})}
    for view, (nome, colunas) in SUBTIPOS.items():
        views[view] = (
            f'Um auto de {nome} por linha: as colunas de {VIEW_BASE} mais os campos '
            'próprios do tipo.',
            colunas,
        )
    # exec_driver_sql: o texto vai como está (sem tratar ":" como parâmetro)
    conexao = op.get_bind()
    for view, (comentario, proprias) in views.items():
        alvo = f'{ESQUEMA}.{view}'
        conexao.exec_driver_sql(f'COMMENT ON VIEW {alvo} IS {_literal(comentario)}')
        for coluna, texto in {**colunas_da_base, **proprias}.items():
            conexao.exec_driver_sql(
                f'COMMENT ON COLUMN {alvo}.{coluna} IS {_literal(texto)}'
            )


# --------------------------------------------------------------------------- migração


def upgrade() -> None:
    _apagar_views()
    _criar_views(completa=False)
    _comentar_views(COMENTARIO_DA_BASE, COLUNAS_DA_BASE)


def downgrade() -> None:
    _apagar_views()
    _criar_views(completa=True)
    colunas = {
        ('data_formacao' if coluna == 'dt_formacao' else coluna): texto
        for coluna, texto in COLUNAS_DA_BASE.items()
    }
    _comentar_views(COMENTARIO_DA_BASE_0007, {**colunas, **COLUNAS_TIRADAS})
