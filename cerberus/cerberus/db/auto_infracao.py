"""Esquema ``auto_infracao``: os autos estruturados a partir do ``texto_auto_infracao``.

As tabelas espelham os esquemas Pydantic de ``cerberus.extracao.modelo_comum`` e
``modelo_auto_infracao``: cada campo tem uma coluna com o mesmo nome, cada objeto
aninhado é uma tabela ligada por FK, cada lista de objetos é uma tabela filha e cada
lista de textos é um ``text[]``. A herança também é a mesma: cada subtipo
(``AutoMulta``, ``AutoInterdicao``...) estende ``AutoInfracao``, em tabelas ligadas
pela chave primária (joined-table, discriminada por ``sigla_tipo``). Quem converte o
objeto Pydantic nestas entidades é ``cerberus.extracao.gravacao_auto_infracao``.

- O tipo do auto vem do domínio ``dominio.tipo_ato`` (``cerberus.db.dominio``):
  ``tipo_ato_id`` e a ``sigla_tipo``, que escolhe a tabela do subtipo.
- ``Extracao``: uma extração do texto de um auto de ``silver.auto_infracao``, com o
  controle (modelo, md5 do texto, origem de cada campo, erro do LLM, alertas).
  Apagar a extração apaga, em cascata, o auto extraído dela; apagar o auto em
  ``silver`` (sumiu da origem) apaga a extração.
- ``Pessoa`` e ``Autuado``: os autuados vêm do CERBERUS (``silver.processo_cliente``
  com ``gerador_acao`` falso e ``silver.cliente``), não do texto; um auto pode ter
  mais de um. A pessoa é única pelo CPF/CNPJ válido (só dígitos, dígitos verificadores
  conferidos); sem documento válido, uma por cliente do CERBERUS. Quem monta as duas
  é a função ``auto_infracao.sincronizar_autuados``, chamada a cada extração gravada e
  ao fim do ETL. O nome que o texto traz fica em ``autuado_nome``; se ele não bater
  com o do CERBERUS, a extração ganha o alerta ``autuado_diferente_do_cerberus``.
- ``Endereco``: endereço do autuado (como no texto) ou local da infração, sempre de um
  auto. Apagar o auto apaga os endereços dele (trigger
  ``after_delete_apagar_endereco_do_auto``).
- ``CoordenadaExtraida``: os pares de coordenadas como estão no texto. Os válidos
  viram ``pontos`` e ``poligonos`` (um por ``area``) do auto, em SIRGAS 2000.
- ``Exigencia``: medida que o autuado deve cumprir (advertência e embargo).
- ``BemProdutoAutuado``: bem apreendido (AIAP) ou produto destruído (AIDP).

Para consultar, use as views (``vw_auto_infracao`` e ``vw_auto_<subtipo>``), uma linha
por auto, com os dados do processo no CERBERUS.
"""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

import cerberus.db.dominio  # noqa: F401  alvo da FK de auto_infracao.tipo_ato_id
from cerberus.db.base import AUTO_INFRACAO, DOMINIO, SILVER, SRID, Base

ESQUEMA = AUTO_INFRACAO
ORGAOS = ('CRA', 'IMA', 'INEMA', 'CEPRAM', 'outro')
GRAVIDADES = ('leve', 'grave', 'gravissima')
ORIGENS_DO_FUSO = (
    'texto',
    'coordenada_em_graus',
    'municipio_infracao',
    'municipio_cerberus',
    'limite_da_bahia',
)
TIPOS_DOCUMENTO = ('CPF', 'CNPJ')


def _em(coluna: str, valores: tuple[str, ...]) -> str:
    """Expressão SQL ``coluna IN (...)`` para um CHECK."""
    return f'{coluna} IN ({", ".join(repr(v) for v in valores)})'


def _id(comentario: str = 'Chave da linha.') -> Mapped[int]:
    return mapped_column(
        BigInteger, Identity(always=True), primary_key=True, comment=comentario
    )


def _texto(comentario: str) -> Mapped[str | None]:
    return mapped_column(Text, comment=comentario)


def _lista_de_texto(comentario: str) -> Mapped[list[str]]:
    return mapped_column(ARRAY(Text), server_default=text("'{}'"), comment=comentario)


def _do_auto(
    comentario: str = 'Auto (auto_infracao) a que a linha pertence; apagada com ele.',
) -> Mapped[int]:
    """FK de uma tabela filha para o auto (apagada com ele)."""
    return mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.auto_infracao.id', ondelete='CASCADE'),
        index=True,
        comment=comentario,
    )


# --------------------------------------------------------------------------- controle


class Extracao(Base):
    """Extração do texto de um auto do ``silver``: regex e, se chamado, o LLM."""

    __tablename__ = 'extracao'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Controle de cada extração do texto de um auto do silver '
            '(regex e, se chamado, LLM). Uma por auto; apagá-la '
            'apaga o auto extraído.'
        ),
    }

    id: Mapped[int] = _id('Chave da extração.')
    processo_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(f'{SILVER}.auto_infracao.processo_id', ondelete='CASCADE'),
        unique=True,
        comment='Auto de silver.auto_infracao de onde veio o texto.',
    )
    sigla_tipo: Mapped[str] = mapped_column(
        Text, comment='Sigla de dominio.tipo_ato da extração (esquema usado).'
    )
    modelo: Mapped[str] = mapped_column(
        Text,
        index=True,
        comment="'regex' (LLM não chamado ou falhou) ou 'regex+<modelo do LLM>'.",
    )
    texto_md5: Mapped[str] = mapped_column(
        Text, comment='md5 do texto extraído: extrai de novo se o texto mudar.'
    )
    resposta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, comment='O auto validado (model_dump), com pontos e poligonos.'
    )
    campos_regex: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        server_default=text("'{}'"),
        comment='Campos lidos pela regex (não pedidos ao LLM).',
    )
    campos_llm: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'"), comment='Campos pedidos ao LLM.'
    )
    erro_llm: Mapped[str | None] = _texto(
        (
            'Falha do LLM (Ollama fora do ar, JSON fora do esquema); '
            'nulo se ele respondeu ou não foi chamado.'
        )
    )
    alertas: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        server_default=text("'{}'"),
        comment=(
            'Alertas para revisão: incoerências do texto (lavratura distante da '
            'formação, constatação depois da lavratura, vertices_reordenados) e '
            'autuado_diferente_do_cerberus.'
        ),
    )
    extraido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        comment='Quando a extração foi gravada.',
    )

    auto: Mapped['AutoInfracao'] = relationship(
        back_populates='extracao',
        cascade='all, delete-orphan',
        passive_deletes=True,
    )


# --------------------------------------------------------------------------- pessoa


class Pessoa(Base):
    """Pessoa física ou jurídica autuada, vinda do cadastro de clientes do CERBERUS.

    Única pelo documento válido; sem ele, uma por ``cliente_id``."""

    __tablename__ = 'pessoa'
    __table_args__ = (
        CheckConstraint(_em('tipo_documento', TIPOS_DOCUMENTO), name='tipo_documento'),
        CheckConstraint(
            '(tipo_documento IS NULL) = (nro_documento IS NULL)',
            name='documento_completo',
        ),
        CheckConstraint(
            "nro_documento ~ CASE tipo_documento WHEN 'CPF' THEN '^[0-9]{11}$' "
            "ELSE '^[0-9]{14}$' END",
            name='nro_documento',
        ),
        Index(
            'pessoa_documento_key',
            'tipo_documento',
            'nro_documento',
            unique=True,
            postgresql_where=text('nro_documento IS NOT NULL'),
        ),
        Index(
            'pessoa_cliente_sem_documento_key',
            'cliente_id',
            unique=True,
            postgresql_where=text('nro_documento IS NULL'),
        ),
        {
            'schema': ESQUEMA,
            'comment': 'Pessoas autuadas, do cadastro de clientes do CERBERUS. Única '
            'pelo CPF/CNPJ válido; sem documento válido, uma por cliente.',
        },
    )

    id: Mapped[int] = _id('Chave da pessoa.')
    nome: Mapped[str] = mapped_column(
        Text, comment='Nome no CERBERUS da primeira vez em que a pessoa apareceu.'
    )
    tipo_documento: Mapped[str | None] = _texto(
        ('CPF ou CNPJ; nulo se o cliente não tem documento válido.')
    )
    nro_documento: Mapped[str | None] = mapped_column(
        Text, comment='Só os dígitos; só CPF/CNPJ com os dígitos verificadores certos.'
    )
    cliente_id: Mapped[str] = mapped_column(
        Text,
        comment='Cliente do CERBERUS de origem (o primeiro, se o documento se repete).',
    )


class Autuado(Base):
    """Pessoa autuada num auto, como no CERBERUS (um auto pode ter mais de uma)."""

    __tablename__ = 'autuado'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Pessoas autuadas em cada auto, como no CERBERUS '
            '(PROCESSO_CLIENTE com gerador_acao falso). Escrita por '
            'sincronizar_autuados.'
        ),
    }

    auto_infracao_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.auto_infracao.id', ondelete='CASCADE'),
        primary_key=True,
        comment='Auto (auto_infracao).',
    )
    # RESTRICT: a pessoa com documento pode estar em vários autos
    pessoa_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.pessoa.id', ondelete='RESTRICT'),
        primary_key=True,
        index=True,
        comment='Pessoa autuada (pessoa).',
    )


class Endereco(Base):
    """Lugar citado num auto: endereço urbano ou localidade rural."""

    __tablename__ = 'endereco'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Endereços citados no texto de um auto: o do autuado e o '
            'local da infração. Apagados com o auto.'
        ),
    }

    id: Mapped[int] = _id('Chave do endereço.')
    localidade: Mapped[str | None] = _texto(
        (
            'Fazenda, sítio, povoado, assentamento, distrito ou '
            '"zona rural", como no texto; não é o município.'
        )
    )
    logradouro: Mapped[str | None] = _texto('Rua, avenida ou travessa, sem o número.')
    numero: Mapped[str | None] = _texto('Número do endereço (ex.: 123; s/n).')
    complemento: Mapped[str | None] = _texto('Complemento (ex.: galpão 2; lote 5).')
    bairro: Mapped[str | None] = _texto('Bairro.')
    rodovia: Mapped[str | None] = _texto('Rodovia e km (ex.: BA 459, km 65).')
    cep: Mapped[str | None] = _texto('CEP.')
    municipio: Mapped[str | None] = mapped_column(
        Text, index=True, comment='Município, sem a UF (ex.: Pilão Arcado).'
    )


# --------------------------------------------------------------------------- auto


class AutoInfracao(Base):
    """Atributos comuns a qualquer auto de infração; o tipo fica em ``sigla_tipo``."""

    __tablename__ = 'auto_infracao'
    __table_args__ = (
        CheckConstraint(_em('orgao_autuante', ORGAOS), name='orgao_autuante'),
        CheckConstraint(_em('gravidade', GRAVIDADES), name='gravidade'),
        CheckConstraint('area_hectare >= 0', name='area_hectare'),
        CheckConstraint('fuso_utm IN (23, 24)', name='fuso_utm'),
        CheckConstraint(_em('fuso_utm_origem', ORIGENS_DO_FUSO), name='fuso_utm_origem'),
        # fuso e origem andam juntos; o sistema só é inferido com fuso
        CheckConstraint(
            '(fuso_utm IS NULL) = (fuso_utm_origem IS NULL)', name='fuso_utm_com_origem'
        ),
        CheckConstraint(
            'NOT sistema_referencia_inferido OR fuso_utm IS NOT NULL',
            name='sistema_inferido_com_fuso',
        ),
        # o modelo descarta o autuado sem nome: sem nome, sem endereço
        CheckConstraint(
            'autuado_nome IS NOT NULL OR endereco_autuado_id IS NULL',
            name='autuado_com_nome',
        ),
        # o par vem do domínio: a sigla (que escolhe o subtipo) não diverge do tipo
        ForeignKeyConstraint(
            ['tipo_ato_id', 'sigla_tipo'],
            [f'{DOMINIO}.tipo_ato.id', f'{DOMINIO}.tipo_ato.sigla'],
            name='auto_infracao_tipo_ato_fkey',
        ),
        Index('auto_infracao_pontos_idx', 'pontos', postgresql_using='gist'),
        Index('auto_infracao_poligonos_idx', 'poligonos', postgresql_using='gist'),
        {
            'schema': ESQUEMA,
            'comment': 'Parte comum dos autos, lida do texto. Os campos de cada tipo '
            'ficam na tabela do subtipo (auto_multa, auto_interdicao...), com a mesma '
            'chave; para consultar, use as views vw_auto_*.',
        },
    )

    id: Mapped[int] = _id('Chave do auto (a mesma nas tabelas dos subtipos).')
    extracao_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.extracao.id', ondelete='CASCADE'),
        unique=True,
        comment='Extração de onde o auto veio (extracao).',
    )
    tipo_ato_id: Mapped[int] = mapped_column(
        Integer, index=True, comment='Tipo do auto em dominio.tipo_ato.'
    )
    sigla_tipo: Mapped[str] = mapped_column(
        Text,
        index=True,
        comment='Sigla de dominio.tipo_ato; escolhe a tabela do subtipo.',
    )
    orgao_autuante: Mapped[str | None] = _texto(
        (
            'Órgão que aplica a penalidade, como no texto: CRA, IMA, '
            'INEMA, CEPRAM ou outro.'
        )
    )
    dt_lavratura: Mapped[date | None] = mapped_column(
        index=True,
        comment=(
            'Data em que o auto foi lavrado (a do início do texto); '
            'não é a da constatação.'
        ),
    )
    conduta: Mapped[str | None] = _texto(
        ('Resumo da infração cometida (o que vem depois de "por" ou "pelo").')
    )
    local_infracao_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.endereco.id', ondelete='SET NULL'),
        comment=(
            'Onde a infração ocorreu (endereco); nulo se o texto não '
            'diz ou se foi constatada na sede ou no sistema do '
            'órgão.'
        ),
    )
    dt_constatacao: Mapped[date | None] = mapped_column(
        comment='Data em que a infração foi constatada.'
    )
    hr_constatacao: Mapped[time | None] = mapped_column(
        comment='Hora em que a infração foi constatada.'
    )
    sistema_referencia_espacial: Mapped[str | None] = mapped_column(
        Text,
        comment=(
            'Datum citado no texto (ou inferido, ver sistema_referencia_inferido); '
            'as geometrias estão em SIRGAS 2000.'
        ),
    )
    sistema_referencia_inferido: Mapped[bool] = mapped_column(
        server_default=text('false'),
        comment=(
            'O texto tem coordenada UTM e não informa o sistema de referência: '
            'sistema_referencia_espacial foi inferido (SIRGAS 2000, no fuso '
            'estimado, ver fuso_utm_origem).'
        ),
    )
    fuso_utm: Mapped[int | None] = mapped_column(
        comment='Fuso UTM usado para converter os pares UTM (23 ou 24); nulo sem UTM.'
    )
    fuso_utm_origem: Mapped[str | None] = _texto(
        (
            'De onde veio fuso_utm: texto, coordenada_em_graus (par em graus do mesmo '
            'auto), municipio_infracao (município do local, no texto), '
            'municipio_cerberus (município do processo) ou limite_da_bahia (único '
            'fuso em que os pares caem na Bahia).'
        )
    )
    area_hectare: Mapped[Decimal | None] = mapped_column(
        Numeric, comment='Área atingida em hectares, se o texto informa.'
    )
    gravidade: Mapped[str | None] = _texto(
        ('leve, grave ou gravissima, só quando o texto classifica a infração.')
    )
    nro_lacre: Mapped[list[str]] = _lista_de_texto('Números dos lacres citados.')
    especie_citada: Mapped[list[str]] = _lista_de_texto(
        'Espécies da fauna ou da flora citadas, como no texto.'
    )
    autuado_nome: Mapped[str | None] = mapped_column(
        Text,
        comment='Nome do autuado como está no texto; os autuados estão em autuado.',
    )
    endereco_autuado_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.endereco.id', ondelete='SET NULL'),
        comment=(
            'Endereço do autuado como no texto (endereco); nulo se o texto não traz.'
        ),
    )
    pontos = mapped_column(
        Geometry('MULTIPOINT', srid=SRID, spatial_index=False),
        comment=(
            'Pontos do texto (local de constatação, fornos, '
            'referências) em SIRGAS 2000, convertidos do datum '
            'citado.'
        ),
    )
    poligonos = mapped_column(
        Geometry('MULTIPOLYGON', srid=SRID, spatial_index=False),
        comment=(
            'Áreas delimitadas por vértices no texto, um polígono '
            'por área, em SIRGAS 2000.'
        ),
    )

    extracao: Mapped[Extracao] = relationship(back_populates='auto')
    # escrito pela função sincronizar_autuados, não pela ORM
    autuados: Mapped[list[Pessoa]] = relationship(
        secondary=lambda: Autuado.__table__, viewonly=True, order_by=Pessoa.id
    )
    local_infracao: Mapped[Endereco | None] = relationship(
        foreign_keys=[local_infracao_id]
    )
    endereco_autuado: Mapped[Endereco | None] = relationship(
        foreign_keys=[endereco_autuado_id]
    )
    coordenada: Mapped[list['CoordenadaExtraida']] = relationship(
        cascade='all, delete-orphan',
        passive_deletes=True,
        order_by='CoordenadaExtraida.id',
    )

    # sem identidade própria: todo auto é de um subtipo
    __mapper_args__ = {'polymorphic_on': 'sigla_tipo'}


def _chave_do_auto() -> Mapped[int]:
    """PK do subtipo: a mesma do ``auto_infracao`` (herança joined-table)."""
    return mapped_column(
        BigInteger,
        ForeignKey(f'{ESQUEMA}.auto_infracao.id', ondelete='CASCADE'),
        primary_key=True,
        comment='Auto (auto_infracao.id): a mesma chave da parte comum do auto.',
    )


def _exigencias() -> Mapped[list['Exigencia']]:
    return relationship(
        cascade='all, delete-orphan', passive_deletes=True, order_by='Exigencia.id'
    )


def _bens() -> Mapped[list['BemProdutoAutuado']]:
    return relationship(
        cascade='all, delete-orphan',
        passive_deletes=True,
        order_by='BemProdutoAutuado.id',
    )


class AutoAdvertencia(AutoInfracao):
    """Auto de infração de advertência (AIAD)."""

    __tablename__ = 'auto_advertencia'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Campos próprios do auto de advertência (AIAD); a parte '
            'comum está em auto_infracao, com a mesma chave.'
        ),
    }
    __mapper_args__ = {'polymorphic_identity': 'AIAD'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    nro_notificacao: Mapped[str | None] = _texto(
        ('Notificação descumprida que deu origem ao auto (AAAA-NNNNNN/TEC/NOT-NNNN).')
    )

    exigencia: Mapped[list['Exigencia']] = _exigencias()


class AutoApreensao(AutoInfracao):
    """Auto de infração de apreensão (AIAP)."""

    __tablename__ = 'auto_apreensao'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Campos próprios do auto de apreensão (AIAP); a parte '
            'comum está em auto_infracao, com a mesma chave.'
        ),
    }
    __mapper_args__ = {'polymorphic_identity': 'AIAP'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    fiel_depositario: Mapped[str | None] = _texto(
        ('Quem ficou como fiel depositário dos bens, como no texto.')
    )
    destinacao: Mapped[str | None] = _texto(
        (
            'O que foi ou deve ser feito com os bens (ex.: doação; '
            'soltura; encaminhado ao CETAS).'
        )
    )

    bem_apreendido: Mapped[list['BemProdutoAutuado']] = _bens()


class AutoDestruicaoFornos(AutoInfracao):
    """Auto de destruição de fornos para produção de carvão vegetal (AIDF)."""

    __tablename__ = 'auto_destruicao_fornos'
    __table_args__ = (
        CheckConstraint('qtd_fornos >= 0', name='qtd_fornos'),
        CheckConstraint('capacidade_por_forno >= 0', name='capacidade_por_forno'),
        CheckConstraint(
            _em('situacao_forno', ('ativo', 'inativo')), name='situacao_forno'
        ),
        {
            'schema': ESQUEMA,
            'comment': (
                'Campos próprios do auto de destruição de fornos para '
                'produção de carvão vegetal (AIDF); a parte comum está '
                'em auto_infracao, com a mesma chave.'
            ),
        },
    )
    __mapper_args__ = {'polymorphic_identity': 'AIDF'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    qtd_fornos: Mapped[int | None] = mapped_column(
        comment='Quantidade de fornos destruídos.'
    )
    tipo_forno: Mapped[str | None] = _texto('Tipo do forno (ex.: iglu; rabo-quente).')
    capacidade_por_forno: Mapped[Decimal | None] = mapped_column(
        Numeric, comment='Capacidade de cada forno, em metros de carvão.'
    )
    situacao_forno: Mapped[str | None] = _texto('ativo ou inativo, se o texto diz.')


class AutoDemolicao(AutoInfracao):
    """Auto de infração de demolição (AIDM)."""

    __tablename__ = 'auto_demolicao'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Campos próprios do auto de demolição (AIDM); a parte '
            'comum está em auto_infracao, com a mesma chave.'
        ),
    }
    __mapper_args__ = {'polymorphic_identity': 'AIDM'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    obra_demolida: Mapped[list[str]] = _lista_de_texto(
        'Cada construção ou obra a demolir, como no texto.'
    )
    area_restricao_legal_uso: Mapped[str | None] = _texto(
        (
            'Área com restrição legal de uso atingida (APP, unidade '
            'de conservação, reserva legal), como no texto.'
        )
    )


class AutoDestruicaoProdutos(AutoInfracao):
    """Auto de destruição ou inutilização de produtos (AIDP).

    Sem colunas próprias: a tabela marca o subtipo, como as demais."""

    __tablename__ = 'auto_destruicao_produtos'
    __table_args__ = {
        'schema': ESQUEMA,
        'comment': (
            'Campos próprios do auto de destruição ou inutilização '
            'de produtos (AIDP); a parte comum está em '
            'auto_infracao, com a mesma chave.'
        ),
    }
    __mapper_args__ = {'polymorphic_identity': 'AIDP'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()

    produto_destruido: Mapped[list['BemProdutoAutuado']] = _bens()


class AutoEmbargo(AutoInfracao):
    """Auto de infração de embargo (AIEM)."""

    __tablename__ = 'auto_embargo'
    __table_args__ = (
        CheckConstraint(
            _em('modalidade', ('temporario', 'definitivo')), name='modalidade'
        ),
        {
            'schema': ESQUEMA,
            'comment': (
                'Campos próprios do auto de embargo (AIEM); a parte '
                'comum está em auto_infracao, com a mesma chave.'
            ),
        },
    )
    __mapper_args__ = {'polymorphic_identity': 'AIEM'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    modalidade: Mapped[str | None] = _texto('temporario ou definitivo, se o texto diz.')
    objeto_embargado: Mapped[str | None] = _texto('Obra, atividade ou área embargada.')
    area_restricao_legal_uso: Mapped[str | None] = _texto(
        (
            'Área com restrição legal de uso atingida (APP, unidade '
            'de conservação, reserva legal), como no texto.'
        )
    )

    exigencia: Mapped[list['Exigencia']] = _exigencias()


class AutoInterdicao(AutoInfracao):
    """Auto de infração de interdição (AIIN)."""

    __tablename__ = 'auto_interdicao'
    __table_args__ = (
        CheckConstraint(
            _em('modalidade', ('temporaria', 'definitiva')), name='modalidade'
        ),
        {
            'schema': ESQUEMA,
            'comment': (
                'Campos próprios do auto de interdição (AIIN); a parte '
                'comum está em auto_infracao, com a mesma chave.'
            ),
        },
    )
    __mapper_args__ = {'polymorphic_identity': 'AIIN'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    modalidade: Mapped[str | None] = _texto('temporaria ou definitiva, se o texto diz.')
    atividade_interditada: Mapped[str | None] = _texto(
        'Atividade, obra ou empreendimento interditado.'
    )
    excecao_interdicao: Mapped[str | None] = _texto(
        (
            'O que continua permitido apesar da interdição (ex.: uso '
            'humano e dessedentação animal).'
        )
    )
    condicao: Mapped[str | None] = _texto(
        'O que encerra a interdição (ex.: obtenção da licença).'
    )


class AutoMulta(AutoInfracao):
    """Auto de infração de multa (AIMU)."""

    __tablename__ = 'auto_multa'
    __table_args__ = (
        CheckConstraint('valor_multa >= 0', name='valor_multa'),
        CheckConstraint(_em('tipo_multa', ('simples', 'diaria')), name='tipo_multa'),
        {
            'schema': ESQUEMA,
            'comment': (
                'Campos próprios do auto de multa (AIMU); a parte comum '
                'está em auto_infracao, com a mesma chave.'
            ),
        },
    )
    __mapper_args__ = {'polymorphic_identity': 'AIMU'}

    auto_infracao_id: Mapped[int] = _chave_do_auto()
    valor_multa: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2),
        comment=('Valor da multa em reais; na multa diária, o valor por dia.'),
    )
    tipo_multa: Mapped[str | None] = _texto('simples ou diaria.')
    reincidente: Mapped[bool] = mapped_column(
        comment='Se o texto diz que o autuado é reincidente.'
    )
    nro_notificacao: Mapped[str | None] = _texto(
        ('Notificação descumprida que deu origem ao auto (AAAA-NNNNNN/TEC/NOT-NNNN).')
    )


# Entidade de cada sigla, como ESQUEMA_POR_SIGLA para os esquemas Pydantic.
ENTIDADE_POR_SIGLA: dict[str, type[AutoInfracao]] = {
    entidade.__mapper_args__['polymorphic_identity']: entidade
    for entidade in AutoInfracao.__subclasses__()
}


# --------------------------------------------------------------------------- filhas


class CoordenadaExtraida(Base):
    """Par de coordenadas de um auto, como está no texto."""

    __tablename__ = 'coordenada_extraida'
    __table_args__ = (
        CheckConstraint(_em('tipo', ('ponto', 'vertice')), name='tipo'),
        CheckConstraint('area >= 1', name='area'),
        {
            'schema': ESQUEMA,
            'comment': 'Pares de coordenadas como estão no texto do auto, na '
            'ordem do id. Os válidos viram pontos e poligonos do auto.',
        },
    )

    id: Mapped[int] = _id('Chave do par; a ordem do texto.')
    auto_infracao_id: Mapped[int] = _do_auto()
    latitude: Mapped[str] = mapped_column(
        Text, comment='Latitude como no texto (em UTM, o Y ou norte).'
    )
    longitude: Mapped[str] = mapped_column(
        Text, comment='Longitude como no texto (em UTM, o X ou leste).'
    )
    fuso_utm: Mapped[str | None] = _texto(
        ('Fuso UTM, quando o par está em UTM e o texto informa (ex.: 24L).')
    )
    tipo: Mapped[str] = mapped_column(
        Text,
        comment=(
            'vertice (delimita uma área) ou ponto (local de constatação, referência).'
        ),
    )
    area: Mapped[int | None] = mapped_column(
        comment='Área (polígono) do vértice, de 1 em diante.'
    )


class Exigencia(Base):
    """Medida que o autuado deve cumprir (advertência e embargo)."""

    __tablename__ = 'exigencia'
    __table_args__ = (
        CheckConstraint('prazo_dias >= 0', name='prazo_dias'),
        {
            'schema': ESQUEMA,
            'comment': 'Medidas que o autuado deve cumprir (advertência e embargo), '
            'na ordem do texto (id).',
        },
    )

    id: Mapped[int] = _id('Chave da exigência; a ordem do texto.')
    auto_infracao_id: Mapped[int] = _do_auto()
    descricao: Mapped[str] = mapped_column(
        Text, comment='O que o autuado deve fazer, como no texto.'
    )
    prazo_dias: Mapped[int | None] = mapped_column(
        comment='Prazo em dias para cumprir a medida (0 = imediato).'
    )


class BemProdutoAutuado(Base):
    """Bem ou produto de um auto: apreendido (AIAP) ou destruído (AIDP)."""

    __tablename__ = 'bem_produto_autuado'
    __table_args__ = (
        CheckConstraint('quantidade >= 0', name='quantidade'),
        CheckConstraint('valor_avaliado >= 0', name='valor_avaliado'),
        {
            'schema': ESQUEMA,
            'comment': 'Bens apreendidos (AIAP) e produtos destruídos (AIDP), na '
            'ordem do texto (id).',
        },
    )

    id: Mapped[int] = _id('Chave do item; a ordem do texto.')
    auto_infracao_id: Mapped[int] = _do_auto()
    descricao: Mapped[str] = mapped_column(
        Text,
        comment=(
            'O que é o item, sem a quantidade (ex.: carvão vegetal; '
            'motosserra STIHL 051).'
        ),
    )
    quantidade: Mapped[Decimal | None] = mapped_column(
        Numeric, comment='Quantidade do item.'
    )
    unidade: Mapped[str | None] = _texto(
        'Unidade da quantidade como no texto (ex.: st; m³; kg).'
    )
    valor_avaliado: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2), comment='Valor em reais em que o item foi avaliado.'
    )
    identificacao: Mapped[str | None] = _texto(
        ('Placa, chassi, Renavam ou número de série, como no texto.')
    )
