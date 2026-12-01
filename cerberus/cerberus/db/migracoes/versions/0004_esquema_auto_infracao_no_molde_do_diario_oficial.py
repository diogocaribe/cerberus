"""esquema auto_infracao no molde do diario_oficial; silver fica só com o ETL

O que a extração lê do ``texto_auto_infracao`` sai do ``silver`` (que fica só com os
dados brutos do ETL: ``auto_infracao``, ``auto_infracao_coordenada``, ``etl_execucao``)
e vai para o esquema ``auto_infracao``, organizado como o do projeto ``diario_oficial``:

- ``tipo_auto``: domínio dos tipos de auto (sigla, nome, tabela do subtipo);
- ``extracao``: o controle de cada extração (modelo, md5, origem dos campos, alertas),
  uma por auto do ``silver``;
- ``auto_infracao`` (comum) e uma tabela por subtipo (``auto_advertencia``,
  ``auto_apreensao``, ``auto_destruicao_fornos``, ``auto_demolicao``,
  ``auto_destruicao_produtos``, ``auto_embargo``, ``auto_interdicao``, ``auto_multa``),
  herança joined-table com PK = FK;
- ``pessoa`` (única por CPF/CNPJ; sem documento, uma por auto) e ``endereco`` (do
  autuado e do local da infração), no lugar das colunas ``autuado_*`` e ``local_*``;
- ``coordenada_extraida``, ``exigencia`` e ``bem_produto_autuado``: as listas, sem a
  coluna ``ordem`` (a ordem do texto é a do ``id``); o bem perde a ``situacao``, que é
  o subtipo do auto;
- o trigger ``after_delete_apagar_endereco_e_pessoa_do_auto``;
- as views ``vw_auto_infracao`` e ``vw_auto_<subtipo>``, uma linha por auto, com os
  dados do processo no CERBERUS.

As extrações já gravadas são copiadas (e voltam no downgrade).

Revisão: 0004
Anterior: 0003
Criada em: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision: str = '0004'
down_revision: str | Sequence[str] | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ESQUEMA = 'auto_infracao'
ANTIGA = 'silver.auto_infracao_extracao'

# sigla -> (nome, tabela do subtipo, sufixo da tabela antiga, colunas próprias)
SUBTIPOS = {
    'AIAD': (
        'Auto de Infração de Advertência',
        'auto_advertencia',
        'advertencia',
        ['nro_notificacao'],
    ),
    'AIAP': (
        'Auto de Infração de Apreensão',
        'auto_apreensao',
        'apreensao',
        ['fiel_depositario', 'destinacao'],
    ),
    'AIDF': (
        'Auto de Infração de Destruição de Fornos para Produção de Carvão Vegetal',
        'auto_destruicao_fornos',
        'destruicao_fornos',
        ['qtd_fornos', 'tipo_forno', 'capacidade_por_forno', 'situacao_forno'],
    ),
    'AIDM': (
        'Auto de Infração de Demolição',
        'auto_demolicao',
        'demolicao',
        ['obra_demolida', 'area_restricao_legal_uso'],
    ),
    'AIDP': (
        'Auto de Infração de Destruição ou Inutilização de Produtos',
        'auto_destruicao_produtos',
        'destruicao_produtos',
        [],
    ),
    'AIEM': (
        'Auto de Infração de Embargo',
        'auto_embargo',
        'embargo',
        ['modalidade', 'objeto_embargado', 'area_restricao_legal_uso'],
    ),
    'AIIN': (
        'Auto de Infração de Interdição',
        'auto_interdicao',
        'interdicao',
        ['modalidade', 'atividade_interditada', 'excecao_interdicao', 'condicao'],
    ),
    'AIMU': (
        'Auto de Infração de Multa',
        'auto_multa',
        'multa',
        ['valor_multa', 'tipo_multa', 'reincidente', 'nro_notificacao'],
    ),
}
CAMPOS_ENDERECO = (
    'localidade',
    'logradouro',
    'numero',
    'complemento',
    'bairro',
    'rodovia',
    'cep',
    'municipio',
)
# colunas que passam iguais de silver.auto_infracao_extracao para auto_infracao
COLUNAS_DO_AUTO = (
    'sigla_tipo',
    'orgao_autuante',
    'dt_lavratura',
    'conduta',
    'dt_constatacao',
    'hr_constatacao',
    'sistema_referencia_espacial',
    'area_hectare',
    'gravidade',
    'nro_lacre',
    'especie_citada',
    'autuado_nome',
    'pontos',
    'poligonos',
)
COLUNAS_DA_EXTRACAO = (
    'processo_id',
    'sigla_tipo',
    'modelo',
    'texto_md5',
    'resposta',
    'campos_regex',
    'campos_llm',
    'erro_llm',
    'alertas',
    'extraido_em',
)
# id do auto novo pelo processo_id da extração antiga
AUTO_DO_PROCESSO = f"""
    (SELECT x.processo_id, a.id
       FROM {ESQUEMA}.extracao x
       JOIN {ESQUEMA}.auto_infracao a ON a.extracao_id = x.id)"""


def _lista(colunas, prefixo: str = '') -> str:
    return ', '.join(f'{prefixo}{c}' for c in colunas)


# --------------------------------------------------------------------------- trigger

TRIGGER = f"""
    CREATE FUNCTION {ESQUEMA}.apagar_endereco_e_pessoa_do_auto()
    RETURNS TRIGGER AS $$
    BEGIN
        DELETE FROM {ESQUEMA}.endereco e
         WHERE e.id IN (OLD.local_infracao_id, OLD.endereco_autuado_id);
        -- sem documento, a pessoa é só deste auto
        DELETE FROM {ESQUEMA}.pessoa p
         WHERE p.id = OLD.autuado_pessoa_id AND p.nro_documento IS NULL;
        RETURN OLD;
    END;
    $$ LANGUAGE plpgsql;

    CREATE TRIGGER after_delete_apagar_endereco_e_pessoa_do_auto
    AFTER DELETE ON {ESQUEMA}.auto_infracao
    FOR EACH ROW
    EXECUTE FUNCTION {ESQUEMA}.apagar_endereco_e_pessoa_do_auto();
"""


# --------------------------------------------------------------------------- views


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


VW_AUTO_INFRACAO = f"""
    CREATE VIEW {ESQUEMA}.vw_auto_infracao AS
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
    FROM {ESQUEMA}.auto_infracao a
    JOIN {ESQUEMA}.extracao x ON a.extracao_id = x.id
    JOIN {ESQUEMA}.tipo_auto t ON a.sigla_tipo = t.sigla
    JOIN silver.auto_infracao s ON x.processo_id = s.processo_id
    LEFT JOIN {ESQUEMA}.pessoa pe ON a.autuado_pessoa_id = pe.id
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

# tabela do subtipo -> colunas próprias na view (depois das de vw_auto_infracao)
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


def _criar_views() -> None:
    op.execute(sa.text(VW_AUTO_INFRACAO))
    for tabela, colunas in COLUNAS_DAS_VIEWS.items():
        op.execute(
            sa.text(f"""
            CREATE VIEW {ESQUEMA}.vw_{tabela} AS
            SELECT
                v.*,{colunas}
            FROM {ESQUEMA}.vw_auto_infracao v
            JOIN {ESQUEMA}.{tabela} s ON s.auto_infracao_id = v.id;
        """)
        )


def _apagar_views() -> None:
    for tabela in COLUNAS_DAS_VIEWS:
        op.execute(sa.text(f'DROP VIEW IF EXISTS {ESQUEMA}.vw_{tabela}'))
    op.execute(sa.text(f'DROP VIEW IF EXISTS {ESQUEMA}.vw_auto_infracao'))


# --------------------------------------------------------------------------- dados


def _copiar_do_silver() -> None:
    """As extrações de ``silver.auto_infracao_extracao*`` no esquema novo."""
    op.execute(
        sa.text(
            f'INSERT INTO {ESQUEMA}.tipo_auto (sigla, nome, tabela) VALUES '
            + ', '.join(
                f"('{sigla}', '{nome}', '{tabela}')"
                for sigla, (nome, tabela, _, _) in SUBTIPOS.items()
            )
        )
    )
    op.execute(
        sa.text(f"""
        INSERT INTO {ESQUEMA}.extracao ({_lista(COLUNAS_DA_EXTRACAO)})
        SELECT {_lista(COLUNAS_DA_EXTRACAO)}
          FROM {ANTIGA}
         ORDER BY extraido_em, processo_id
    """)
    )
    # pessoa com documento: uma só, com o nome da primeira extração
    op.execute(
        sa.text(f"""
        INSERT INTO {ESQUEMA}.pessoa (nome, tipo_documento, nro_documento)
        SELECT DISTINCT ON (autuado_tipo_documento, autuado_nro_documento)
               autuado_nome, autuado_tipo_documento, autuado_nro_documento
          FROM {ANTIGA}
         WHERE autuado_nome IS NOT NULL AND autuado_nro_documento IS NOT NULL
         ORDER BY autuado_tipo_documento, autuado_nro_documento,
                  extraido_em, processo_id
    """)
    )
    # auto a auto: pessoa sem documento e endereços são do próprio auto
    local = _lista(CAMPOS_ENDERECO, 'r.local_')
    autuado = _lista(CAMPOS_ENDERECO, 'r.autuado_')
    op.execute(
        sa.text(f"""
        DO $$
        DECLARE
            r record;
            v_pessoa bigint;
            v_local bigint;
            v_endereco bigint;
        BEGIN
            FOR r IN
                SELECT e.*, x.id AS extracao_id
                  FROM {ANTIGA} e
                  JOIN {ESQUEMA}.extracao x USING (processo_id)
                 ORDER BY x.id
            LOOP
                v_pessoa := NULL;
                v_local := NULL;
                v_endereco := NULL;
                IF r.autuado_nome IS NOT NULL THEN
                    IF r.autuado_nro_documento IS NOT NULL THEN
                        SELECT p.id INTO v_pessoa
                          FROM {ESQUEMA}.pessoa p
                         WHERE p.tipo_documento IS NOT DISTINCT FROM
                               r.autuado_tipo_documento
                           AND p.nro_documento = r.autuado_nro_documento;
                    ELSE
                        INSERT INTO {ESQUEMA}.pessoa (nome, tipo_documento)
                        VALUES (r.autuado_nome, r.autuado_tipo_documento)
                        RETURNING id INTO v_pessoa;
                    END IF;
                    IF num_nonnulls({autuado}) > 0 THEN
                        INSERT INTO {ESQUEMA}.endereco ({_lista(CAMPOS_ENDERECO)})
                        VALUES ({autuado})
                        RETURNING id INTO v_endereco;
                    END IF;
                END IF;
                IF num_nonnulls({local}) > 0 THEN
                    INSERT INTO {ESQUEMA}.endereco ({_lista(CAMPOS_ENDERECO)})
                    VALUES ({local})
                    RETURNING id INTO v_local;
                END IF;
                INSERT INTO {ESQUEMA}.auto_infracao (
                    extracao_id, {_lista(COLUNAS_DO_AUTO)},
                    autuado_pessoa_id, endereco_autuado_id, local_infracao_id
                ) VALUES (
                    r.extracao_id, {_lista(COLUNAS_DO_AUTO, 'r.')},
                    v_pessoa, v_endereco, v_local
                );
            END LOOP;
        END $$
    """)
    )
    for _, tabela, sufixo, colunas in SUBTIPOS.values():
        op.execute(
            sa.text(f"""
            INSERT INTO {ESQUEMA}.{tabela} ({_lista(['auto_infracao_id', *colunas])})
            SELECT {_lista(['m.id', *(f's.{c}' for c in colunas)])}
              FROM {ANTIGA}_{sufixo} s
              JOIN {AUTO_DO_PROCESSO} m USING (processo_id)
        """)
        )
    # listas: a ordem do texto passa a ser a do id
    filhas = {
        'coordenada_extraida': (
            'coordenada',
            ['latitude', 'longitude', 'fuso_utm', 'tipo', 'area'],
        ),
        'exigencia': ('exigencia', ['descricao', 'prazo_dias']),
        'bem_produto_autuado': (
            'bem',
            ['descricao', 'quantidade', 'unidade', 'valor_avaliado', 'identificacao'],
        ),
    }
    for tabela, (sufixo, colunas) in filhas.items():
        op.execute(
            sa.text(f"""
            INSERT INTO {ESQUEMA}.{tabela} ({_lista(['auto_infracao_id', *colunas])})
            SELECT {_lista(['m.id', *(f'f.{c}' for c in colunas)])}
              FROM {ANTIGA}_{sufixo} f
              JOIN {AUTO_DO_PROCESSO} m USING (processo_id)
             ORDER BY m.id, f.ordem
        """)
        )


def _copiar_para_o_silver() -> None:
    """O caminho de volta de ``_copiar_do_silver`` (downgrade)."""
    colunas_auto = [c for c in COLUNAS_DO_AUTO if c != 'sigla_tipo']
    destino = [
        *COLUNAS_DA_EXTRACAO,
        *colunas_auto,
        'autuado_tipo_documento',
        'autuado_nro_documento',
        *(f'local_{c}' for c in CAMPOS_ENDERECO),
        *(f'autuado_{c}' for c in CAMPOS_ENDERECO),
    ]
    origem = [
        *(f'x.{c}' for c in COLUNAS_DA_EXTRACAO),
        *(f'a.{c}' for c in colunas_auto),
        'pe.tipo_documento',
        'pe.nro_documento',
        *(f'li.{c}' for c in CAMPOS_ENDERECO),
        *(f'ea.{c}' for c in CAMPOS_ENDERECO),
    ]
    op.execute(
        sa.text(f"""
        INSERT INTO {ANTIGA} ({_lista(destino)})
        SELECT {_lista(origem)}
          FROM {ESQUEMA}.auto_infracao a
          JOIN {ESQUEMA}.extracao x ON a.extracao_id = x.id
          LEFT JOIN {ESQUEMA}.pessoa pe ON a.autuado_pessoa_id = pe.id
          LEFT JOIN {ESQUEMA}.endereco ea ON a.endereco_autuado_id = ea.id
          LEFT JOIN {ESQUEMA}.endereco li ON a.local_infracao_id = li.id
    """)
    )
    processo = f"""
        (SELECT a.id, x.processo_id, a.sigla_tipo
           FROM {ESQUEMA}.auto_infracao a
           JOIN {ESQUEMA}.extracao x ON a.extracao_id = x.id)"""
    for _, tabela, sufixo, colunas in SUBTIPOS.values():
        op.execute(
            sa.text(f"""
            INSERT INTO {ANTIGA}_{sufixo} ({_lista(['processo_id', *colunas])})
            SELECT {_lista(['m.processo_id', *(f's.{c}' for c in colunas)])}
              FROM {ESQUEMA}.{tabela} s
              JOIN {processo} m ON m.id = s.auto_infracao_id
        """)
        )
    filhas = {
        'coordenada': (
            'coordenada_extraida',
            ['latitude', 'longitude', 'fuso_utm', 'tipo', 'area'],
            [],
        ),
        'exigencia': ('exigencia', ['descricao', 'prazo_dias'], []),
        'bem': (
            'bem_produto_autuado',
            ['descricao', 'quantidade', 'unidade', 'valor_avaliado', 'identificacao'],
            [
                (
                    'situacao',
                    "CASE m.sigla_tipo WHEN 'AIAP' THEN 'apreendido' "
                    "ELSE 'destruido' END",
                )
            ],
        ),
    }
    for sufixo, (tabela, colunas, extras) in filhas.items():
        destino = ['processo_id', 'ordem', *colunas, *(nome for nome, _ in extras)]
        origem = [
            'm.processo_id',
            'row_number() OVER (PARTITION BY f.auto_infracao_id ORDER BY f.id)',
            *(f'f.{c}' for c in colunas),
            *(expressao for _, expressao in extras),
        ]
        op.execute(
            sa.text(f"""
            INSERT INTO {ANTIGA}_{sufixo} ({_lista(destino)})
            SELECT {_lista(origem)}
              FROM {ESQUEMA}.{tabela} f
              JOIN {processo} m ON m.id = f.auto_infracao_id
        """)
        )


def _apagar_tabelas_antigas() -> None:
    sufixos = [sufixo for _, _, sufixo, _ in SUBTIPOS.values()]
    for sufixo in [*sufixos, 'coordenada', 'exigencia', 'bem']:
        op.drop_table(f'auto_infracao_extracao_{sufixo}', schema='silver')
    op.drop_table('auto_infracao_extracao', schema='silver')


# --------------------------------------------------------------------------- DDL


def _criar_tabelas_novas() -> None:
    op.create_table('endereco',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('localidade', sa.Text(), nullable=True),
    sa.Column('logradouro', sa.Text(), nullable=True),
    sa.Column('numero', sa.Text(), nullable=True),
    sa.Column('complemento', sa.Text(), nullable=True),
    sa.Column('bairro', sa.Text(), nullable=True),
    sa.Column('rodovia', sa.Text(), nullable=True),
    sa.Column('cep', sa.Text(), nullable=True),
    sa.Column('municipio', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('endereco_pkey')),
    schema='auto_infracao'
    )
    op.create_index(op.f('endereco_municipio_idx'), 'endereco', ['municipio'], unique=False, schema='auto_infracao')
    op.create_table('pessoa',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('nome', sa.Text(), nullable=False, comment='Nome da primeira vez em que a pessoa apareceu.'),
    sa.Column('tipo_documento', sa.Text(), nullable=True),
    sa.Column('nro_documento', sa.Text(), nullable=True, comment='Só os dígitos, para CPF e CNPJ.'),
    sa.CheckConstraint("tipo_documento IN ('CPF', 'CNPJ', 'RG')", name=op.f('pessoa_tipo_documento')),
    sa.PrimaryKeyConstraint('id', name=op.f('pessoa_pkey')),
    schema='auto_infracao'
    )
    op.create_index('pessoa_documento_key', 'pessoa', ['tipo_documento', 'nro_documento'], unique=True, schema='auto_infracao', postgresql_where=sa.text('nro_documento IS NOT NULL'))
    op.create_table('tipo_auto',
    sa.Column('sigla', sa.Text(), nullable=False),
    sa.Column('nome', sa.Text(), nullable=False),
    sa.Column('tabela', sa.Text(), nullable=False, comment='Tabela do subtipo neste esquema.'),
    sa.PrimaryKeyConstraint('sigla', name=op.f('tipo_auto_pkey')),
    sa.UniqueConstraint('nome', name=op.f('tipo_auto_nome_key')),
    sa.UniqueConstraint('tabela', name=op.f('tipo_auto_tabela_key')),
    schema='auto_infracao'
    )
    op.create_table('extracao',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('processo_id', sa.Text(), nullable=False, comment='Auto de silver.auto_infracao de onde veio o texto.'),
    sa.Column('sigla_tipo', sa.Text(), nullable=False, comment='Esquema usado.'),
    sa.Column('modelo', sa.Text(), nullable=False, comment="'regex' (LLM não chamado ou falhou) ou 'regex+<modelo do LLM>'."),
    sa.Column('texto_md5', sa.Text(), nullable=False, comment='md5 do texto extraído: extrai de novo se o texto mudar.'),
    sa.Column('resposta', postgresql.JSONB(astext_type=sa.Text()), nullable=False, comment='O auto validado (model_dump), com pontos e poligonos.'),
    sa.Column('campos_regex', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False, comment='Campos lidos pela regex.'),
    sa.Column('campos_llm', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False, comment='Campos pedidos ao LLM.'),
    sa.Column('erro_llm', sa.Text(), nullable=True),
    sa.Column('alertas', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False, comment='Incoerências do texto para revisão.'),
    sa.Column('extraido_em', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao.processo_id'], name=op.f('extracao_processo_id_fkey'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sigla_tipo'], ['auto_infracao.tipo_auto.sigla'], name=op.f('extracao_sigla_tipo_fkey')),
    sa.PrimaryKeyConstraint('id', name=op.f('extracao_pkey')),
    sa.UniqueConstraint('processo_id', name=op.f('extracao_processo_id_key')),
    schema='auto_infracao'
    )
    op.create_index(op.f('extracao_modelo_idx'), 'extracao', ['modelo'], unique=False, schema='auto_infracao')
    op.create_table('auto_infracao',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('extracao_id', sa.BigInteger(), nullable=False),
    sa.Column('sigla_tipo', sa.Text(), nullable=False, comment='Tipo do auto; a tabela do subtipo está em tipo_auto.tabela.'),
    sa.Column('orgao_autuante', sa.Text(), nullable=True),
    sa.Column('dt_lavratura', sa.Date(), nullable=True),
    sa.Column('conduta', sa.Text(), nullable=True),
    sa.Column('local_infracao_id', sa.BigInteger(), nullable=True),
    sa.Column('dt_constatacao', sa.Date(), nullable=True),
    sa.Column('hr_constatacao', sa.Time(), nullable=True),
    sa.Column('sistema_referencia_espacial', sa.Text(), nullable=True, comment='Datum citado no texto; as geometrias estão em SIRGAS 2000.'),
    sa.Column('area_hectare', sa.Numeric(), nullable=True),
    sa.Column('gravidade', sa.Text(), nullable=True),
    sa.Column('nro_lacre', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('especie_citada', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('autuado_pessoa_id', sa.BigInteger(), nullable=True, comment='Pessoa autuada, única pelo CPF/CNPJ; sem documento, uma por auto.'),
    sa.Column('autuado_nome', sa.Text(), nullable=True, comment='Nome do autuado como está neste auto.'),
    sa.Column('endereco_autuado_id', sa.BigInteger(), nullable=True),
    sa.Column('pontos', Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('poligonos', Geometry(geometry_type='MULTIPOLYGON', srid=4674, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.CheckConstraint("gravidade IN ('leve', 'grave', 'gravissima')", name=op.f('auto_infracao_gravidade')),
    sa.CheckConstraint("orgao_autuante IN ('CRA', 'IMA', 'INEMA', 'CEPRAM', 'outro')", name=op.f('auto_infracao_orgao_autuante')),
    sa.CheckConstraint('area_hectare >= 0', name=op.f('auto_infracao_area_hectare')),
    sa.CheckConstraint('autuado_nome IS NOT NULL OR num_nonnulls(autuado_pessoa_id, endereco_autuado_id) = 0', name=op.f('auto_infracao_autuado_com_nome')),
    sa.ForeignKeyConstraint(['autuado_pessoa_id'], ['auto_infracao.pessoa.id'], name=op.f('auto_infracao_autuado_pessoa_id_fkey'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['endereco_autuado_id'], ['auto_infracao.endereco.id'], name=op.f('auto_infracao_endereco_autuado_id_fkey'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['extracao_id'], ['auto_infracao.extracao.id'], name=op.f('auto_infracao_extracao_id_fkey'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['local_infracao_id'], ['auto_infracao.endereco.id'], name=op.f('auto_infracao_local_infracao_id_fkey'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['sigla_tipo'], ['auto_infracao.tipo_auto.sigla'], name=op.f('auto_infracao_sigla_tipo_fkey')),
    sa.PrimaryKeyConstraint('id', name=op.f('auto_infracao_pkey')),
    sa.UniqueConstraint('extracao_id', name=op.f('auto_infracao_extracao_id_key')),
    schema='auto_infracao'
    )
    op.create_index(op.f('auto_infracao_autuado_pessoa_id_idx'), 'auto_infracao', ['autuado_pessoa_id'], unique=False, schema='auto_infracao')
    op.create_index(op.f('auto_infracao_dt_lavratura_idx'), 'auto_infracao', ['dt_lavratura'], unique=False, schema='auto_infracao')
    op.create_index('auto_infracao_poligonos_idx', 'auto_infracao', ['poligonos'], unique=False, schema='auto_infracao', postgresql_using='gist')
    op.create_index('auto_infracao_pontos_idx', 'auto_infracao', ['pontos'], unique=False, schema='auto_infracao', postgresql_using='gist')
    op.create_index(op.f('auto_infracao_sigla_tipo_idx'), 'auto_infracao', ['sigla_tipo'], unique=False, schema='auto_infracao')
    op.create_table('auto_advertencia',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('nro_notificacao', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_advertencia_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_advertencia_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_apreensao',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('fiel_depositario', sa.Text(), nullable=True),
    sa.Column('destinacao', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_apreensao_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_apreensao_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_demolicao',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('obra_demolida', sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    sa.Column('area_restricao_legal_uso', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_demolicao_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_demolicao_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_destruicao_fornos',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('qtd_fornos', sa.Integer(), nullable=True),
    sa.Column('tipo_forno', sa.Text(), nullable=True),
    sa.Column('capacidade_por_forno', sa.Numeric(), nullable=True),
    sa.Column('situacao_forno', sa.Text(), nullable=True),
    sa.CheckConstraint("situacao_forno IN ('ativo', 'inativo')", name=op.f('auto_destruicao_fornos_situacao_forno')),
    sa.CheckConstraint('capacidade_por_forno >= 0', name=op.f('auto_destruicao_fornos_capacidade_por_forno')),
    sa.CheckConstraint('qtd_fornos >= 0', name=op.f('auto_destruicao_fornos_qtd_fornos')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_destruicao_fornos_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_destruicao_fornos_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_destruicao_produtos',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_destruicao_produtos_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_destruicao_produtos_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_embargo',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('modalidade', sa.Text(), nullable=True),
    sa.Column('objeto_embargado', sa.Text(), nullable=True),
    sa.Column('area_restricao_legal_uso', sa.Text(), nullable=True),
    sa.CheckConstraint("modalidade IN ('temporario', 'definitivo')", name=op.f('auto_embargo_modalidade')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_embargo_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_embargo_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_interdicao',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('modalidade', sa.Text(), nullable=True),
    sa.Column('atividade_interditada', sa.Text(), nullable=True),
    sa.Column('excecao_interdicao', sa.Text(), nullable=True),
    sa.Column('condicao', sa.Text(), nullable=True),
    sa.CheckConstraint("modalidade IN ('temporaria', 'definitiva')", name=op.f('auto_interdicao_modalidade')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_interdicao_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_interdicao_pkey')),
    schema='auto_infracao'
    )
    op.create_table('auto_multa',
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('valor_multa', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('tipo_multa', sa.Text(), nullable=True),
    sa.Column('reincidente', sa.Boolean(), nullable=False),
    sa.Column('nro_notificacao', sa.Text(), nullable=True),
    sa.CheckConstraint("tipo_multa IN ('simples', 'diaria')", name=op.f('auto_multa_tipo_multa')),
    sa.CheckConstraint('valor_multa >= 0', name=op.f('auto_multa_valor_multa')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('auto_multa_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('auto_infracao_id', name=op.f('auto_multa_pkey')),
    schema='auto_infracao'
    )
    op.create_table('bem_produto_autuado',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('descricao', sa.Text(), nullable=False),
    sa.Column('quantidade', sa.Numeric(), nullable=True),
    sa.Column('unidade', sa.Text(), nullable=True),
    sa.Column('valor_avaliado', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('identificacao', sa.Text(), nullable=True),
    sa.CheckConstraint('quantidade >= 0', name=op.f('bem_produto_autuado_quantidade')),
    sa.CheckConstraint('valor_avaliado >= 0', name=op.f('bem_produto_autuado_valor_avaliado')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('bem_produto_autuado_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('bem_produto_autuado_pkey')),
    schema='auto_infracao'
    )
    op.create_index(op.f('bem_produto_autuado_auto_infracao_id_idx'), 'bem_produto_autuado', ['auto_infracao_id'], unique=False, schema='auto_infracao')
    op.create_table('coordenada_extraida',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('latitude', sa.Text(), nullable=False),
    sa.Column('longitude', sa.Text(), nullable=False),
    sa.Column('fuso_utm', sa.Text(), nullable=True),
    sa.Column('tipo', sa.Text(), nullable=False),
    sa.Column('area', sa.Integer(), nullable=True, comment='Área (polígono) do vértice, de 1 em diante.'),
    sa.CheckConstraint("tipo IN ('ponto', 'vertice')", name=op.f('coordenada_extraida_tipo')),
    sa.CheckConstraint('area >= 1', name=op.f('coordenada_extraida_area')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('coordenada_extraida_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('coordenada_extraida_pkey')),
    schema='auto_infracao'
    )
    op.create_index(op.f('coordenada_extraida_auto_infracao_id_idx'), 'coordenada_extraida', ['auto_infracao_id'], unique=False, schema='auto_infracao')
    op.create_table('exigencia',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=True), nullable=False),
    sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
    sa.Column('descricao', sa.Text(), nullable=False),
    sa.Column('prazo_dias', sa.Integer(), nullable=True),
    sa.CheckConstraint('prazo_dias >= 0', name=op.f('exigencia_prazo_dias')),
    sa.ForeignKeyConstraint(['auto_infracao_id'], ['auto_infracao.auto_infracao.id'], name=op.f('exigencia_auto_infracao_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('exigencia_pkey')),
    schema='auto_infracao'
    )
    op.create_index(op.f('exigencia_auto_infracao_id_idx'), 'exigencia', ['auto_infracao_id'], unique=False, schema='auto_infracao')

def _apagar_tabelas_novas() -> None:
    op.drop_index(op.f('exigencia_auto_infracao_id_idx'), table_name='exigencia', schema='auto_infracao')
    op.drop_table('exigencia', schema='auto_infracao')
    op.drop_index(op.f('coordenada_extraida_auto_infracao_id_idx'), table_name='coordenada_extraida', schema='auto_infracao')
    op.drop_table('coordenada_extraida', schema='auto_infracao')
    op.drop_index(op.f('bem_produto_autuado_auto_infracao_id_idx'), table_name='bem_produto_autuado', schema='auto_infracao')
    op.drop_table('bem_produto_autuado', schema='auto_infracao')
    op.drop_table('auto_multa', schema='auto_infracao')
    op.drop_table('auto_interdicao', schema='auto_infracao')
    op.drop_table('auto_embargo', schema='auto_infracao')
    op.drop_table('auto_destruicao_produtos', schema='auto_infracao')
    op.drop_table('auto_destruicao_fornos', schema='auto_infracao')
    op.drop_table('auto_demolicao', schema='auto_infracao')
    op.drop_table('auto_apreensao', schema='auto_infracao')
    op.drop_table('auto_advertencia', schema='auto_infracao')
    op.drop_index(op.f('auto_infracao_sigla_tipo_idx'), table_name='auto_infracao', schema='auto_infracao')
    op.drop_index('auto_infracao_pontos_idx', table_name='auto_infracao', schema='auto_infracao', postgresql_using='gist')
    op.drop_index('auto_infracao_poligonos_idx', table_name='auto_infracao', schema='auto_infracao', postgresql_using='gist')
    op.drop_index(op.f('auto_infracao_dt_lavratura_idx'), table_name='auto_infracao', schema='auto_infracao')
    op.drop_index(op.f('auto_infracao_autuado_pessoa_id_idx'), table_name='auto_infracao', schema='auto_infracao')
    op.drop_table('auto_infracao', schema='auto_infracao')
    op.drop_index(op.f('extracao_modelo_idx'), table_name='extracao', schema='auto_infracao')
    op.drop_table('extracao', schema='auto_infracao')
    op.drop_table('tipo_auto', schema='auto_infracao')
    op.drop_index('pessoa_documento_key', table_name='pessoa', schema='auto_infracao', postgresql_where=sa.text('nro_documento IS NOT NULL'))
    op.drop_table('pessoa', schema='auto_infracao')
    op.drop_index(op.f('endereco_municipio_idx'), table_name='endereco', schema='auto_infracao')
    op.drop_table('endereco', schema='auto_infracao')

def _criar_tabelas_antigas() -> None:
    """As tabelas de ``silver.auto_infracao_extracao*`` como estavam na 0003."""
    op.create_table('auto_infracao_extracao',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('sigla_tipo', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('orgao_autuante', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('dt_lavratura', sa.DATE(), autoincrement=False, nullable=True),
    sa.Column('conduta', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_localidade', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_logradouro', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_numero', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_complemento', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_bairro', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_rodovia', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_cep', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('local_municipio', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('dt_constatacao', sa.DATE(), autoincrement=False, nullable=True),
    sa.Column('hr_constatacao', postgresql.TIME(), autoincrement=False, nullable=True),
    sa.Column('sistema_referencia_espacial', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('area_hectare', sa.NUMERIC(), autoincrement=False, nullable=True),
    sa.Column('gravidade', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('nro_lacre', postgresql.ARRAY(sa.TEXT()), server_default=sa.text("'{}'::text[]"), autoincrement=False, nullable=False),
    sa.Column('especie_citada', postgresql.ARRAY(sa.TEXT()), server_default=sa.text("'{}'::text[]"), autoincrement=False, nullable=False),
    sa.Column('autuado_nome', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_tipo_documento', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_nro_documento', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_localidade', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_logradouro', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_numero', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_complemento', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_bairro', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_rodovia', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_cep', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('autuado_municipio', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('pontos', Geometry(geometry_type='MULTIPOINT', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True), autoincrement=False, nullable=True),
    sa.Column('poligonos', Geometry(geometry_type='MULTIPOLYGON', srid=4674, dimension=2, from_text='ST_GeomFromEWKT', name='geometry', _spatial_index_reflected=True), autoincrement=False, nullable=True),
    sa.Column('modelo', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('texto_md5', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('resposta', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False),
    sa.Column('campos_regex', postgresql.ARRAY(sa.TEXT()), server_default=sa.text("'{}'::text[]"), autoincrement=False, nullable=False),
    sa.Column('campos_llm', postgresql.ARRAY(sa.TEXT()), server_default=sa.text("'{}'::text[]"), autoincrement=False, nullable=False),
    sa.Column('erro_llm', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('alertas', postgresql.ARRAY(sa.TEXT()), server_default=sa.text("'{}'::text[]"), autoincrement=False, nullable=False),
    sa.Column('extraido_em', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), autoincrement=False, nullable=False),
    sa.Column('carregado_em', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), autoincrement=False, nullable=False),
    sa.Column('atualizado_em', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), autoincrement=False, nullable=False),
    sa.CheckConstraint("autuado_tipo_documento = ANY (ARRAY['CPF'::text, 'CNPJ'::text, 'RG'::text])", name=op.f('auto_infracao_extracao_autuado_tipo_documento')),
    sa.CheckConstraint("gravidade = ANY (ARRAY['leve'::text, 'grave'::text, 'gravissima'::text])", name=op.f('auto_infracao_extracao_gravidade')),
    sa.CheckConstraint("orgao_autuante = ANY (ARRAY['CRA'::text, 'IMA'::text, 'INEMA'::text, 'CEPRAM'::text, 'outro'::text])", name=op.f('auto_infracao_extracao_orgao_autuante')),
    sa.CheckConstraint("sigla_tipo = ANY (ARRAY['AIAD'::text, 'AIAP'::text, 'AIDF'::text, 'AIDM'::text, 'AIDP'::text, 'AIEM'::text, 'AIIN'::text, 'AIMU'::text])", name=op.f('auto_infracao_extracao_sigla_tipo')),
    sa.CheckConstraint('area_hectare >= 0::numeric', name=op.f('auto_infracao_extracao_area_hectare')),
    sa.CheckConstraint('autuado_nome IS NOT NULL OR num_nonnulls(autuado_tipo_documento, autuado_nro_documento, autuado_localidade, autuado_logradouro, autuado_numero, autuado_complemento, autuado_bairro, autuado_rodovia, autuado_cep, autuado_municipio) = 0', name=op.f('auto_infracao_extracao_autuado_com_nome')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao.processo_id'], name=op.f('auto_infracao_extracao_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_pkey')),
    schema='silver'
    )
    op.create_index(op.f('auto_infracao_extracao_sigla_tipo_idx'), 'auto_infracao_extracao', ['sigla_tipo'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_pontos_idx'), 'auto_infracao_extracao', ['pontos'], unique=False, schema='silver', postgresql_using='gist')
    op.create_index(op.f('auto_infracao_extracao_poligonos_idx'), 'auto_infracao_extracao', ['poligonos'], unique=False, schema='silver', postgresql_using='gist')
    op.create_index(op.f('auto_infracao_extracao_modelo_idx'), 'auto_infracao_extracao', ['modelo'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_local_municipio_idx'), 'auto_infracao_extracao', ['local_municipio'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_dt_lavratura_idx'), 'auto_infracao_extracao', ['dt_lavratura'], unique=False, schema='silver')
    op.create_index(op.f('auto_infracao_extracao_autuado_nro_documento_idx'), 'auto_infracao_extracao', ['autuado_nro_documento'], unique=False, schema='silver')
    op.create_table('auto_infracao_extracao_multa',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('valor_multa', sa.NUMERIC(precision=14, scale=2), autoincrement=False, nullable=True),
    sa.Column('tipo_multa', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('reincidente', sa.BOOLEAN(), autoincrement=False, nullable=False),
    sa.Column('nro_notificacao', sa.TEXT(), autoincrement=False, nullable=True),
    sa.CheckConstraint("tipo_multa = ANY (ARRAY['simples'::text, 'diaria'::text])", name=op.f('auto_infracao_extracao_multa_tipo_multa')),
    sa.CheckConstraint('valor_multa >= 0::numeric', name=op.f('auto_infracao_extracao_multa_valor_multa')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_multa_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_multa_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_coordenada',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('ordem', sa.INTEGER(), autoincrement=False, nullable=False),
    sa.Column('latitude', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('longitude', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('fuso_utm', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('tipo', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('area', sa.INTEGER(), autoincrement=False, nullable=True),
    sa.CheckConstraint("tipo = ANY (ARRAY['ponto'::text, 'vertice'::text])", name=op.f('auto_infracao_extracao_coordenada_tipo')),
    sa.CheckConstraint('area IS NULL OR area >= 1', name=op.f('auto_infracao_extracao_coordenada_area')),
    sa.CheckConstraint('ordem >= 1', name=op.f('auto_infracao_extracao_coordenada_ordem')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_coordenada_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', 'ordem', name=op.f('auto_infracao_extracao_coordenada_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_exigencia',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('ordem', sa.INTEGER(), autoincrement=False, nullable=False),
    sa.Column('descricao', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('prazo_dias', sa.INTEGER(), autoincrement=False, nullable=True),
    sa.CheckConstraint('ordem >= 1', name=op.f('auto_infracao_extracao_exigencia_ordem')),
    sa.CheckConstraint('prazo_dias >= 0', name=op.f('auto_infracao_extracao_exigencia_prazo_dias')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_exigencia_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', 'ordem', name=op.f('auto_infracao_extracao_exigencia_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_advertencia',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('nro_notificacao', sa.TEXT(), autoincrement=False, nullable=True),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_advertencia_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_advertencia_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_demolicao',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('obra_demolida', postgresql.ARRAY(sa.TEXT()), server_default=sa.text("'{}'::text[]"), autoincrement=False, nullable=False),
    sa.Column('area_restricao_legal_uso', sa.TEXT(), autoincrement=False, nullable=True),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_demolicao_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_demolicao_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_interdicao',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('modalidade', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('atividade_interditada', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('excecao_interdicao', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('condicao', sa.TEXT(), autoincrement=False, nullable=True),
    sa.CheckConstraint("modalidade = ANY (ARRAY['temporaria'::text, 'definitiva'::text])", name=op.f('auto_infracao_extracao_interdicao_modalidade')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_interdicao_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_interdicao_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_destruicao_fornos',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('qtd_fornos', sa.INTEGER(), autoincrement=False, nullable=True),
    sa.Column('tipo_forno', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('capacidade_por_forno', sa.NUMERIC(), autoincrement=False, nullable=True),
    sa.Column('situacao_forno', sa.TEXT(), autoincrement=False, nullable=True),
    sa.CheckConstraint("situacao_forno = ANY (ARRAY['ativo'::text, 'inativo'::text])", name=op.f('auto_infracao_extracao_destruicao_fornos_situacao_forno')),
    sa.CheckConstraint('capacidade_por_forno >= 0::numeric', name=op.f('auto_infracao_extracao_destruicao_fornos_capacidade_por_forno')),
    sa.CheckConstraint('qtd_fornos >= 0', name=op.f('auto_infracao_extracao_destruicao_fornos_qtd_fornos')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_destruicao_fornos_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_destruicao_fornos_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_apreensao',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('fiel_depositario', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('destinacao', sa.TEXT(), autoincrement=False, nullable=True),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_apreensao_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_apreensao_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_bem',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('ordem', sa.INTEGER(), autoincrement=False, nullable=False),
    sa.Column('situacao', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('descricao', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('quantidade', sa.NUMERIC(), autoincrement=False, nullable=True),
    sa.Column('unidade', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('valor_avaliado', sa.NUMERIC(precision=14, scale=2), autoincrement=False, nullable=True),
    sa.Column('identificacao', sa.TEXT(), autoincrement=False, nullable=True),
    sa.CheckConstraint("situacao = ANY (ARRAY['apreendido'::text, 'destruido'::text])", name=op.f('auto_infracao_extracao_bem_situacao')),
    sa.CheckConstraint('ordem >= 1', name=op.f('auto_infracao_extracao_bem_ordem')),
    sa.CheckConstraint('quantidade >= 0::numeric', name=op.f('auto_infracao_extracao_bem_quantidade')),
    sa.CheckConstraint('valor_avaliado >= 0::numeric', name=op.f('auto_infracao_extracao_bem_valor_avaliado')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_bem_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', 'ordem', name=op.f('auto_infracao_extracao_bem_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_embargo',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.Column('modalidade', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('objeto_embargado', sa.TEXT(), autoincrement=False, nullable=True),
    sa.Column('area_restricao_legal_uso', sa.TEXT(), autoincrement=False, nullable=True),
    sa.CheckConstraint("modalidade = ANY (ARRAY['temporario'::text, 'definitivo'::text])", name=op.f('auto_infracao_extracao_embargo_modalidade')),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_embargo_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_embargo_pkey')),
    schema='silver'
    )
    op.create_table('auto_infracao_extracao_destruicao_produtos',
    sa.Column('processo_id', sa.TEXT(), autoincrement=False, nullable=False),
    sa.ForeignKeyConstraint(['processo_id'], ['silver.auto_infracao_extracao.processo_id'], name=op.f('auto_infracao_extracao_destruicao_produtos_processo_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('processo_id', name=op.f('auto_infracao_extracao_destruicao_produtos_pkey')),
    schema='silver'
    )

# --------------------------------------------------------------------------- migração


def upgrade() -> None:
    op.execute(sa.text(f'CREATE SCHEMA {ESQUEMA}'))
    _criar_tabelas_novas()
    _copiar_do_silver()
    _apagar_tabelas_antigas()
    op.execute(sa.text(TRIGGER))
    _criar_views()


def downgrade() -> None:
    _apagar_views()
    op.execute(
        sa.text(
            'DROP TRIGGER after_delete_apagar_endereco_e_pessoa_do_auto '
            f'ON {ESQUEMA}.auto_infracao'
        )
    )
    op.execute(sa.text(f'DROP FUNCTION {ESQUEMA}.apagar_endereco_e_pessoa_do_auto()'))
    _criar_tabelas_antigas()
    _copiar_para_o_silver()
    _apagar_tabelas_novas()
    op.execute(sa.text(f'DROP SCHEMA {ESQUEMA}'))
