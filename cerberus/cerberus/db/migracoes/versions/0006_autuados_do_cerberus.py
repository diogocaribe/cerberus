"""autuados do CERBERUS: silver.cliente, silver.processo_cliente e auto_infracao.autuado

O autuado deixa de vir do texto (LLM) e passa a vir do cadastro do CERBERUS:

- ``silver.cliente`` (``CLIENTE``) e ``silver.processo_cliente`` (``PROCESSO_CLIENTE``),
  carregadas pelo ETL como estão. Num auto, ``gerador_acao`` falso é o autuado;
  verdadeiro, quem gerou o processo (o cliente "CRA").
- ``auto_infracao.autuado`` liga o auto às pessoas autuadas (um auto pode ter mais de
  uma) e substitui ``auto_infracao.autuado_pessoa_id``.
- ``auto_infracao.pessoa`` passa a ser montada do ``silver.cliente``: única pelo
  CPF/CNPJ válido (só dígitos, dígitos verificadores conferidos); sem documento
  válido, uma por ``cliente_id``. As pessoas lidas pelo LLM são apagadas (continuam em
  ``extracao.resposta``).
- ``auto_infracao.sincronizar_autuados(processo_id)`` monta pessoas e vínculos e grava o
  alerta ``autuado_diferente_do_cerberus`` quando o nome que o texto traz
  (``autuado_nome``) não bate com o de nenhum autuado do CERBERUS. É chamada pela
  gravação de cada extração e, com NULL (todos), ao fim do ETL.
- Os triggers: apagar o auto apaga os endereços dele; apagar o último vínculo de uma
  pessoa apaga a pessoa.
- As views trocam ``autuado_tipo_documento``/``autuado_nro_documento`` por
  ``autuados``, ``autuados_documento`` e ``qtd_autuados`` (do CERBERUS);
  ``autuado_nome`` continua sendo o nome do texto.

Os "nomes" de autuado que só remetem ao cabeçalho ("null", "pessoa acima
identificada"...) são apagados, com o endereço do autuado. O downgrade refaz a pessoa
a partir do autuado lido pelo LLM (``extracao.resposta``).

Revisão: 0006
Anterior: 0005
Criada em: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0006'
down_revision: str | Sequence[str] | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ESQUEMA = 'auto_infracao'
ALERTA = 'autuado_diferente_do_cerberus'
# como modelo_auto_infracao.NAO_E_NOME, na data desta migração
NAO_E_NOME = (
    r'^(null|none)$|supra|acima\s+identificad|^respons[aá]vel\s+identificad'
    r'|^(o\s+|a\s+)?autuad[oa]$'
)


def _sql(texto: str) -> None:
    op.execute(sa.text(texto))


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


# autuado na vw_auto_infracao: (colunas, junção)
AUTUADO_DO_CERBERUS = (
    """
        a.autuado_nome,
        au.autuados,
        au.autuados_documento,
        coalesce(au.qtd_autuados, 0) AS qtd_autuados,""",
    f"""
    LEFT JOIN LATERAL (
        SELECT string_agg(pe.nome, '; ' ORDER BY pe.id) AS autuados,
               string_agg(pe.tipo_documento || ' ' || pe.nro_documento, '; '
                          ORDER BY pe.id) AS autuados_documento,
               count(*) AS qtd_autuados
          FROM {ESQUEMA}.autuado aa
          JOIN {ESQUEMA}.pessoa pe ON pe.id = aa.pessoa_id
         WHERE aa.auto_infracao_id = a.id
    ) au ON true""",
)
AUTUADO_DO_TEXTO = (  # como na 0004/0005
    """
        a.autuado_nome,
        pe.tipo_documento AS autuado_tipo_documento,
        pe.nro_documento AS autuado_nro_documento,""",
    f"""
    LEFT JOIN {ESQUEMA}.pessoa pe ON a.autuado_pessoa_id = pe.id""",
)


def _vw_auto_infracao(autuado: tuple[str, str]) -> str:
    colunas, juncao = autuado
    return f"""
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
        a.hr_constatacao,{colunas}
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
    JOIN dominio.tipo_ato t ON a.tipo_ato_id = t.id
    JOIN silver.auto_infracao s ON x.processo_id = s.processo_id{juncao}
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

# tabela do subtipo -> colunas próprias na view (as mesmas da 0004)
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


def _criar_views(autuado: tuple[str, str]) -> None:
    _sql(_vw_auto_infracao(autuado))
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


# --------------------------------------------------------------------------- funções

FUNCOES = f"""
CREATE FUNCTION {ESQUEMA}.cpf_valido(numero text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    soma int;
    digito int;
BEGIN
    IF numero IS NULL OR numero !~ '^[0-9]{{11}}$' OR numero ~ '^(.)\\1{{10}}$' THEN
        RETURN false;
    END IF;
    FOR n IN 9..10 LOOP
        soma := 0;
        FOR i IN 1..n LOOP
            soma := soma + substr(numero, i, 1)::int * (n + 2 - i);
        END LOOP;
        digito := (soma * 10) % 11 % 10;
        IF digito <> substr(numero, n + 1, 1)::int THEN
            RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END $$;

CREATE FUNCTION {ESQUEMA}.cnpj_valido(numero text) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    pesos int[] := '{{6,5,4,3,2,9,8,7,6,5,4,3,2}}';
    soma int;
    resto int;
BEGIN
    IF numero IS NULL OR numero !~ '^[0-9]{{14}}$' OR numero ~ '^(.)\\1{{13}}$' THEN
        RETURN false;
    END IF;
    FOR n IN 12..13 LOOP
        soma := 0;
        FOR i IN 1..n LOOP
            soma := soma + substr(numero, i, 1)::int * pesos[i + 13 - n];
        END LOOP;
        resto := soma % 11;
        IF (CASE WHEN resto < 2 THEN 0 ELSE 11 - resto END)
           <> substr(numero, n + 1, 1)::int THEN
            RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END $$;

-- palavras do nome, sem acento, em minúsculas e sem as que não identificam
CREATE FUNCTION {ESQUEMA}.palavras_do_nome(nome text) RETURNS text[]
LANGUAGE sql STABLE AS $$
    SELECT coalesce(array_agg(DISTINCT p), '{{}}')
      FROM regexp_split_to_table(
               lower(public.unaccent('public.unaccent', coalesce(nome, ''))),
               '[^a-z0-9]+') AS p
     WHERE length(p) >= 2
       AND p NOT IN ('de', 'da', 'do', 'das', 'dos', 'ltda', 'me', 'epp', 'eireli',
                     'sa', 'cia', 'sr', 'sra', 'empresa')
$$;

-- o mesmo nome: as palavras de um estão todas no outro, ou os dois são parecidos
-- (similaridade de trigramas >= 0,4: "DALLMAN" x "DALLMANN", "Curaçá" x "CURACA")
CREATE FUNCTION {ESQUEMA}.mesmo_nome(a text, b text) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT cardinality(pa) > 0 AND cardinality(pb) > 0
           AND (pa <@ pb OR pb <@ pa
                OR public.similarity(array_to_string(pa, ' '),
                                     array_to_string(pb, ' ')) >= 0.4)
      FROM (SELECT {ESQUEMA}.palavras_do_nome(a) AS pa,
                   {ESQUEMA}.palavras_do_nome(b) AS pb) AS p
$$;

-- autuados no CERBERUS dos autos extraídos (todos, ou só o de p_processo_id)
CREATE FUNCTION {ESQUEMA}.autuados_do_cerberus(p_processo_id text)
RETURNS TABLE (auto_infracao_id bigint, cliente_id text, nome text,
               tipo_documento text, nro_documento text)
LANGUAGE sql STABLE AS $$
    SELECT a.id,
           c.cliente_id,
           coalesce(nullif(btrim(c.cliente), ''), 'cliente ' || c.cliente_id),
           CASE WHEN {ESQUEMA}.cpf_valido(d.cpf) THEN 'CPF'
                WHEN {ESQUEMA}.cnpj_valido(d.cnpj) THEN 'CNPJ' END,
           CASE WHEN {ESQUEMA}.cpf_valido(d.cpf) THEN d.cpf
                WHEN {ESQUEMA}.cnpj_valido(d.cnpj) THEN d.cnpj END
      FROM {ESQUEMA}.extracao x
      JOIN {ESQUEMA}.auto_infracao a ON a.extracao_id = x.id
      JOIN silver.processo_cliente pc
        ON pc.processo_id = x.processo_id AND pc.gerador_acao IS FALSE
      JOIN silver.cliente c ON c.cliente_id = pc.cliente_id
     CROSS JOIN LATERAL (
           SELECT regexp_replace(coalesce(c.cpf, ''), '[^0-9]', '', 'g') AS cpf,
                  regexp_replace(coalesce(c.cnpj, ''), '[^0-9]', '', 'g') AS cnpj
     ) d
     WHERE p_processo_id IS NULL OR x.processo_id = p_processo_id
$$;

CREATE FUNCTION {ESQUEMA}.sincronizar_autuados(p_processo_id text DEFAULT NULL)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    -- refaz os vínculos do escopo (o trigger apaga a pessoa que fica sem vínculo)
    DELETE FROM {ESQUEMA}.autuado au
     USING {ESQUEMA}.auto_infracao a, {ESQUEMA}.extracao x
     WHERE au.auto_infracao_id = a.id AND a.extracao_id = x.id
       AND (p_processo_id IS NULL OR x.processo_id = p_processo_id);

    CREATE TEMP TABLE IF NOT EXISTS _autuado_do_cerberus (
        auto_infracao_id bigint, cliente_id text, nome text,
        tipo_documento text, nro_documento text
    ) ON COMMIT DROP;
    TRUNCATE _autuado_do_cerberus;
    INSERT INTO _autuado_do_cerberus
    SELECT * FROM {ESQUEMA}.autuados_do_cerberus(p_processo_id);

    -- pessoas novas: uma por documento (nome do primeiro cliente) e, sem
    -- documento válido, uma por cliente
    INSERT INTO {ESQUEMA}.pessoa (nome, tipo_documento, nro_documento, cliente_id)
    SELECT DISTINCT ON (d.tipo_documento, d.nro_documento)
           d.nome, d.tipo_documento, d.nro_documento, d.cliente_id
      FROM _autuado_do_cerberus d
     WHERE d.nro_documento IS NOT NULL
     ORDER BY d.tipo_documento, d.nro_documento, d.cliente_id
    ON CONFLICT (tipo_documento, nro_documento) WHERE nro_documento IS NOT NULL
    DO NOTHING;
    INSERT INTO {ESQUEMA}.pessoa (nome, cliente_id)
    SELECT DISTINCT ON (d.cliente_id) d.nome, d.cliente_id
      FROM _autuado_do_cerberus d
     WHERE d.nro_documento IS NULL
     ORDER BY d.cliente_id
    ON CONFLICT (cliente_id) WHERE nro_documento IS NULL DO NOTHING;

    INSERT INTO {ESQUEMA}.autuado (auto_infracao_id, pessoa_id)
    SELECT d.auto_infracao_id, pe.id
      FROM _autuado_do_cerberus d
      JOIN {ESQUEMA}.pessoa pe
        ON pe.tipo_documento = d.tipo_documento AND pe.nro_documento = d.nro_documento
    UNION
    SELECT d.auto_infracao_id, pe.id
      FROM _autuado_do_cerberus d
      JOIN {ESQUEMA}.pessoa pe
        ON pe.cliente_id = d.cliente_id AND pe.nro_documento IS NULL
     WHERE d.nro_documento IS NULL;

    -- o nome do texto confere com o de algum autuado do CERBERUS?
    UPDATE {ESQUEMA}.extracao x
       SET alertas = n.alertas
      FROM (
          SELECT x2.id,
                 array_remove(x2.alertas, '{ALERTA}')
                 || CASE WHEN a.autuado_nome IS NOT NULL
                          AND EXISTS (SELECT 1 FROM _autuado_do_cerberus d
                                       WHERE d.auto_infracao_id = a.id)
                          AND NOT EXISTS (
                              SELECT 1 FROM _autuado_do_cerberus d
                               WHERE d.auto_infracao_id = a.id
                                 AND {ESQUEMA}.mesmo_nome(a.autuado_nome, d.nome))
                         THEN ARRAY['{ALERTA}'] ELSE '{{}}'::text[] END AS alertas
            FROM {ESQUEMA}.extracao x2
            JOIN {ESQUEMA}.auto_infracao a ON a.extracao_id = x2.id
           WHERE p_processo_id IS NULL OR x2.processo_id = p_processo_id
      ) n
     WHERE x.id = n.id AND x.alertas IS DISTINCT FROM n.alertas;
END $$;
"""
NOMES_DAS_FUNCOES = (
    'sincronizar_autuados(text)',
    'autuados_do_cerberus(text)',
    'mesmo_nome(text, text)',
    'palavras_do_nome(text)',
    'cnpj_valido(text)',
    'cpf_valido(text)',
)

TRIGGERS = f"""
CREATE FUNCTION {ESQUEMA}.apagar_endereco_do_auto() RETURNS trigger AS $$
BEGIN
    DELETE FROM {ESQUEMA}.endereco e
     WHERE e.id IN (OLD.local_infracao_id, OLD.endereco_autuado_id);
    RETURN OLD;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER after_delete_apagar_endereco_do_auto
AFTER DELETE ON {ESQUEMA}.auto_infracao
FOR EACH ROW EXECUTE FUNCTION {ESQUEMA}.apagar_endereco_do_auto();

CREATE FUNCTION {ESQUEMA}.apagar_pessoa_sem_auto() RETURNS trigger AS $$
BEGIN
    DELETE FROM {ESQUEMA}.pessoa pe
     WHERE pe.id = OLD.pessoa_id
       AND NOT EXISTS (SELECT 1 FROM {ESQUEMA}.autuado au
                        WHERE au.pessoa_id = OLD.pessoa_id);
    RETURN OLD;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER after_delete_apagar_pessoa_sem_auto
AFTER DELETE ON {ESQUEMA}.autuado
FOR EACH ROW EXECUTE FUNCTION {ESQUEMA}.apagar_pessoa_sem_auto();
"""

TRIGGER_DA_0004 = f"""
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


# --------------------------------------------------------------------------- migração


def upgrade() -> None:
    _sql('CREATE EXTENSION IF NOT EXISTS unaccent')
    _sql('CREATE EXTENSION IF NOT EXISTS pg_trgm')

    op.create_table(
        'cliente',
        sa.Column('cliente_id', sa.Text(), nullable=False),
        sa.Column('cliente', sa.Text(), nullable=True, comment='Nome ou razão social.'),
        sa.Column('cpf', sa.Text(), nullable=True),
        sa.Column('cnpj', sa.Text(), nullable=True),
        sa.Column('rg', sa.Text(), nullable=True),
        sa.Column('denunciante', sa.Text(), nullable=True),
        sa.Column('excluido', sa.Boolean(), nullable=True),
        sa.Column(
            'carregado_em',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'atualizado_em',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint('cliente_id', name=op.f('cliente_pkey')),
        schema='silver',
    )
    op.create_table(
        'processo_cliente',
        sa.Column('processo_id', sa.Text(), nullable=False),
        sa.Column('cliente_id', sa.Text(), nullable=False),
        sa.Column(
            'gerador_acao',
            sa.Boolean(),
            nullable=True,
            comment='Verdadeiro: quem gerou o processo; falso: o autuado.',
        ),
        sa.Column(
            'carregado_em',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'atualizado_em',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['cliente_id'],
            ['silver.cliente.cliente_id'],
            name=op.f('processo_cliente_cliente_id_fkey'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['processo_id'],
            ['silver.auto_infracao.processo_id'],
            name=op.f('processo_cliente_processo_id_fkey'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint(
            'processo_id', 'cliente_id', name=op.f('processo_cliente_pkey')
        ),
        schema='silver',
    )
    op.create_index(
        op.f('processo_cliente_cliente_id_idx'),
        'processo_cliente',
        ['cliente_id'],
        schema='silver',
    )

    _apagar_views()
    _sql(
        f'DROP TRIGGER after_delete_apagar_endereco_e_pessoa_do_auto '
        f'ON {ESQUEMA}.auto_infracao'
    )
    _sql(f'DROP FUNCTION {ESQUEMA}.apagar_endereco_e_pessoa_do_auto()')

    # o auto deixa de apontar para a pessoa lida pelo LLM
    op.drop_constraint(
        'auto_infracao_autuado_com_nome', 'auto_infracao', schema=ESQUEMA
    )
    op.drop_index(
        'auto_infracao_autuado_pessoa_id_idx',
        table_name='auto_infracao',
        schema=ESQUEMA,
    )
    op.drop_constraint(
        'auto_infracao_autuado_pessoa_id_fkey', 'auto_infracao', schema=ESQUEMA
    )
    op.drop_column('auto_infracao', 'autuado_pessoa_id', schema=ESQUEMA)
    op.create_check_constraint(
        op.f('auto_infracao_autuado_com_nome'),
        'auto_infracao',
        'autuado_nome IS NOT NULL OR endereco_autuado_id IS NULL',
        schema=ESQUEMA,
    )
    op.alter_column(
        'auto_infracao',
        'autuado_nome',
        comment='Nome do autuado como está no texto; os autuados estão em autuado.',
        existing_comment='Nome do autuado como está neste auto.',
        existing_type=sa.Text(),
        existing_nullable=True,
        schema=ESQUEMA,
    )

    # "nomes" que o LLM devolveu e só remetem ao cabeçalho (ou "null"): sem autuado
    _sql(f"""
        WITH limpos AS (
            UPDATE {ESQUEMA}.auto_infracao a
               SET autuado_nome = NULL, endereco_autuado_id = NULL
              FROM {ESQUEMA}.auto_infracao antes
             WHERE antes.id = a.id AND a.autuado_nome ~* '{NAO_E_NOME}'
            RETURNING antes.endereco_autuado_id
        )
        DELETE FROM {ESQUEMA}.endereco e USING limpos l
         WHERE e.id = l.endereco_autuado_id
    """)

    # a pessoa passa a vir do CERBERUS
    _sql(f'DELETE FROM {ESQUEMA}.pessoa')
    op.drop_constraint('pessoa_tipo_documento', 'pessoa', schema=ESQUEMA)
    op.create_check_constraint(
        op.f('pessoa_tipo_documento'),
        'pessoa',
        "tipo_documento IN ('CPF', 'CNPJ')",
        schema=ESQUEMA,
    )
    op.create_check_constraint(
        op.f('pessoa_documento_completo'),
        'pessoa',
        '(tipo_documento IS NULL) = (nro_documento IS NULL)',
        schema=ESQUEMA,
    )
    op.create_check_constraint(
        op.f('pessoa_nro_documento'),
        'pessoa',
        "nro_documento ~ CASE tipo_documento WHEN 'CPF' THEN '^[0-9]{11}$' "
        "ELSE '^[0-9]{14}$' END",
        schema=ESQUEMA,
    )
    op.add_column(
        'pessoa',
        sa.Column(
            'cliente_id',
            sa.Text(),
            nullable=False,
            comment='Cliente do CERBERUS de origem (o primeiro, se o documento se '
            'repete).',
        ),
        schema=ESQUEMA,
    )
    op.alter_column(
        'pessoa',
        'nome',
        comment='Nome no CERBERUS da primeira vez em que a pessoa apareceu.',
        existing_comment='Nome da primeira vez em que a pessoa apareceu.',
        existing_type=sa.Text(),
        existing_nullable=False,
        schema=ESQUEMA,
    )
    op.alter_column(
        'pessoa',
        'nro_documento',
        comment='Só os dígitos; só CPF/CNPJ com os dígitos verificadores certos.',
        existing_comment='Só os dígitos, para CPF e CNPJ.',
        existing_type=sa.Text(),
        existing_nullable=True,
        schema=ESQUEMA,
    )
    op.create_index(
        'pessoa_cliente_sem_documento_key',
        'pessoa',
        ['cliente_id'],
        unique=True,
        schema=ESQUEMA,
        postgresql_where=sa.text('nro_documento IS NULL'),
    )

    op.create_table(
        'autuado',
        sa.Column('auto_infracao_id', sa.BigInteger(), nullable=False),
        sa.Column('pessoa_id', sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ['auto_infracao_id'],
            [f'{ESQUEMA}.auto_infracao.id'],
            name=op.f('autuado_auto_infracao_id_fkey'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['pessoa_id'],
            [f'{ESQUEMA}.pessoa.id'],
            name=op.f('autuado_pessoa_id_fkey'),
            ondelete='RESTRICT',
        ),
        sa.PrimaryKeyConstraint(
            'auto_infracao_id', 'pessoa_id', name=op.f('autuado_pkey')
        ),
        schema=ESQUEMA,
    )
    op.create_index(
        op.f('autuado_pessoa_id_idx'), 'autuado', ['pessoa_id'], schema=ESQUEMA
    )

    _sql(FUNCOES)
    _sql(TRIGGERS)
    _criar_views(AUTUADO_DO_CERBERUS)
    # sem efeito até o ETL carregar silver.cliente e silver.processo_cliente
    _sql(f'SELECT {ESQUEMA}.sincronizar_autuados(NULL)')


def downgrade() -> None:
    _apagar_views()
    _sql(f'DROP TRIGGER after_delete_apagar_pessoa_sem_auto ON {ESQUEMA}.autuado')
    _sql(f'DROP FUNCTION {ESQUEMA}.apagar_pessoa_sem_auto()')
    _sql(
        'DROP TRIGGER after_delete_apagar_endereco_do_auto '
        f'ON {ESQUEMA}.auto_infracao'
    )
    _sql(f'DROP FUNCTION {ESQUEMA}.apagar_endereco_do_auto()')
    for funcao in NOMES_DAS_FUNCOES:
        _sql(f'DROP FUNCTION {ESQUEMA}.{funcao}')
    _sql(
        f"UPDATE {ESQUEMA}.extracao SET alertas = array_remove(alertas, '{ALERTA}') "
        f"WHERE '{ALERTA}' = ANY (alertas)"
    )

    op.drop_table('autuado', schema=ESQUEMA)
    _sql(f'DELETE FROM {ESQUEMA}.pessoa')
    op.drop_index(
        'pessoa_cliente_sem_documento_key',
        table_name='pessoa',
        schema=ESQUEMA,
        postgresql_where=sa.text('nro_documento IS NULL'),
    )
    op.drop_column('pessoa', 'cliente_id', schema=ESQUEMA)
    op.drop_constraint('pessoa_nro_documento', 'pessoa', schema=ESQUEMA)
    op.drop_constraint('pessoa_documento_completo', 'pessoa', schema=ESQUEMA)
    op.drop_constraint('pessoa_tipo_documento', 'pessoa', schema=ESQUEMA)
    op.create_check_constraint(
        op.f('pessoa_tipo_documento'),
        'pessoa',
        "tipo_documento IN ('CPF', 'CNPJ', 'RG')",
        schema=ESQUEMA,
    )
    op.alter_column(
        'pessoa',
        'nome',
        comment='Nome da primeira vez em que a pessoa apareceu.',
        existing_comment='Nome no CERBERUS da primeira vez em que a pessoa apareceu.',
        existing_type=sa.Text(),
        existing_nullable=False,
        schema=ESQUEMA,
    )
    op.alter_column(
        'pessoa',
        'nro_documento',
        comment='Só os dígitos, para CPF e CNPJ.',
        existing_comment='Só os dígitos; só CPF/CNPJ com os dígitos verificadores '
        'certos.',
        existing_type=sa.Text(),
        existing_nullable=True,
        schema=ESQUEMA,
    )

    op.drop_constraint(
        'auto_infracao_autuado_com_nome', 'auto_infracao', schema=ESQUEMA
    )
    op.add_column(
        'auto_infracao',
        sa.Column(
            'autuado_pessoa_id',
            sa.BigInteger(),
            nullable=True,
            comment='Pessoa autuada, única pelo CPF/CNPJ; sem documento, uma por auto.',
        ),
        schema=ESQUEMA,
    )
    op.create_foreign_key(
        'auto_infracao_autuado_pessoa_id_fkey',
        'auto_infracao',
        'pessoa',
        ['autuado_pessoa_id'],
        ['id'],
        source_schema=ESQUEMA,
        referent_schema=ESQUEMA,
        ondelete='RESTRICT',
    )
    op.create_index(
        'auto_infracao_autuado_pessoa_id_idx',
        'auto_infracao',
        ['autuado_pessoa_id'],
        schema=ESQUEMA,
    )
    op.create_check_constraint(
        op.f('auto_infracao_autuado_com_nome'),
        'auto_infracao',
        'autuado_nome IS NOT NULL OR '
        'num_nonnulls(autuado_pessoa_id, endereco_autuado_id) = 0',
        schema=ESQUEMA,
    )
    op.alter_column(
        'auto_infracao',
        'autuado_nome',
        comment='Nome do autuado como está neste auto.',
        existing_comment='Nome do autuado como está no texto; os autuados estão em '
        'autuado.',
        existing_type=sa.Text(),
        existing_nullable=True,
        schema=ESQUEMA,
    )

    # a pessoa volta a ser a lida pelo LLM (guardada em extracao.resposta)
    _sql(f"""
        DO $$
        DECLARE
            r record;
            v_tipo text;
            v_nro text;
            v_pessoa bigint;
        BEGIN
            FOR r IN
                SELECT a.id, a.autuado_nome, x.resposta -> 'autuado' AS autuado
                  FROM {ESQUEMA}.auto_infracao a
                  JOIN {ESQUEMA}.extracao x ON x.id = a.extracao_id
                 WHERE a.autuado_nome IS NOT NULL
                 ORDER BY x.extraido_em, x.processo_id
            LOOP
                v_tipo := r.autuado ->> 'tipo_documento';
                v_nro := nullif(btrim(r.autuado ->> 'nro_documento'), '');
                IF v_tipo IN ('CPF', 'CNPJ') THEN
                    v_nro := nullif(regexp_replace(v_nro, '[^0-9]', '', 'g'), '');
                END IF;
                v_pessoa := NULL;
                IF v_nro IS NOT NULL THEN
                    SELECT p.id INTO v_pessoa FROM {ESQUEMA}.pessoa p
                     WHERE p.tipo_documento IS NOT DISTINCT FROM v_tipo
                       AND p.nro_documento = v_nro;
                END IF;
                IF v_pessoa IS NULL THEN
                    INSERT INTO {ESQUEMA}.pessoa (nome, tipo_documento, nro_documento)
                    VALUES (r.autuado_nome, v_tipo, v_nro)
                    RETURNING id INTO v_pessoa;
                END IF;
                UPDATE {ESQUEMA}.auto_infracao SET autuado_pessoa_id = v_pessoa
                 WHERE id = r.id;
            END LOOP;
        END $$
    """)

    _sql(TRIGGER_DA_0004)
    _criar_views(AUTUADO_DO_TEXTO)

    op.drop_index(
        op.f('processo_cliente_cliente_id_idx'),
        table_name='processo_cliente',
        schema='silver',
    )
    op.drop_table('processo_cliente', schema='silver')
    op.drop_table('cliente', schema='silver')
