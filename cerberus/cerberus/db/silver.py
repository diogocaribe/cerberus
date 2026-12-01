"""Esquema ``silver``: os dados brutos do CERBERUS, como o ETL
(``cerberus.etl_autos_infracao``) os carrega.

- ``auto_infracao``: um registro por auto;
- ``auto_infracao_coordenada``: os pontos da tabela ``COORDENADAS`` do CERBERUS, com o
  valor original e o corrigido;
- ``cliente``: os clientes (``CLIENTE``) ligados aos autos, com CPF/CNPJ como estão;
- ``processo_cliente``: o vínculo processo x cliente (``PROCESSO_CLIENTE``). Num auto,
  ``gerador_acao`` falso é o autuado; verdadeiro, quem gerou o processo (o "CRA");
- ``etl_execucao``: o histórico das execuções do ETL.

O ETL grava com SQL (COPY e upsert); os modelos descrevem o DDL para as migrações
(``cerberus.db.migracoes``), as chaves estrangeiras e as consultas da extração, que
grava o que lê do texto no esquema ``auto_infracao`` (``cerberus.db.auto_infracao``).
"""

from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cerberus.db.base import SILVER, SRID, Base


def _momento(comentario: str) -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment=comentario
    )


def _carregado_em() -> Mapped[datetime]:
    return _momento('Quando a linha entrou no silver pela primeira vez.')


def _atualizado_em() -> Mapped[datetime]:
    return _momento('Última vez que o ETL mudou algum valor da linha.')


class SilverAutoInfracao(Base):
    """Um auto do CERBERUS, com o texto e os pontos já corrigidos."""

    __tablename__ = 'auto_infracao'
    __table_args__ = (
        Index('auto_infracao_geom_idx', 'geom', postgresql_using='gist'),
        {
            'schema': SILVER,
            'comment': 'Autos de infração do CERBERUS (PROCESSO dos 8 tipos de auto, '
            'não excluídos, com AUTO_INFRACAO, MUNICIPIO e PROCESSO_SEI), como o ETL '
            'carrega. Um registro por auto.',
        },
    )

    processo_id: Mapped[str] = mapped_column(
        Text, primary_key=True, comment='Chave do processo no CERBERUS (PROCESSO).'
    )
    numero: Mapped[str | None] = mapped_column(
        Text, comment='Número do auto (ex.: 2023-001073/TEC/AIMU-0081).'
    )
    sigla_tipo: Mapped[str] = mapped_column(
        Text, index=True, comment='Sigla do tipo de processo (ex.: AIMU, AIIN).'
    )
    tipo_auto: Mapped[str] = mapped_column(
        Text, comment='Nome do tipo de processo (ex.: Auto de Infração de Multa).'
    )
    data_formacao: Mapped[datetime | None] = mapped_column(
        DateTime, index=True, comment='Data de formação do processo no CERBERUS.'
    )
    descricao: Mapped[str | None] = mapped_column(
        Text, comment='Descrição livre do processo no CERBERUS.'
    )
    uf: Mapped[str | None] = mapped_column(
        Text, comment='UF do processo; BA quando o CERBERUS não informa.'
    )
    municipio_id: Mapped[str | None] = mapped_column(
        Text, comment='Código do município no CERBERUS (MUNICIPIO).'
    )
    municipio: Mapped[str | None] = mapped_column(
        Text, comment='Município do processo no CERBERUS.'
    )
    codigo_ibge: Mapped[str | None] = mapped_column(
        Text, index=True, comment='Código IBGE do município; nulo se o CERBERUS traz 0.'
    )
    num_procedimento_sei: Mapped[str | None] = mapped_column(
        Text, comment='Número do procedimento no SEI, só os dígitos.'
    )
    numero_sei: Mapped[str | None] = mapped_column(
        Text,
        comment='Número do procedimento no SEI, formatado (000.0000.0000.0000000-00).',
    )
    link_sei: Mapped[str | None] = mapped_column(
        Text, comment='Link do procedimento no SEI.'
    )
    documento_sei_id: Mapped[str | None] = mapped_column(
        Text, comment='Documento SEI mais recente do tipo auto de infração.'
    )
    qtd_documentos_sei: Mapped[int | None] = mapped_column(
        Integer, comment='Quantos documentos SEI o processo tem.'
    )
    emitido: Mapped[bool | None] = mapped_column(
        comment='Se o auto foi emitido (AUTO_INFRACAO.emitido).'
    )
    fundamento_legal: Mapped[str | None] = mapped_column(
        Text, comment='Fundamento legal da penalidade, como no CERBERUS.'
    )
    disposicao_infringida: Mapped[str | None] = mapped_column(
        Text, comment='Dispositivo legal infringido, como no CERBERUS.'
    )
    texto_auto_infracao: Mapped[str | None] = mapped_column(
        Text,
        comment='Texto do auto, de onde a extração (regex + LLM) lê os campos do '
        'esquema auto_infracao.',
    )
    qtd_pontos: Mapped[int] = mapped_column(
        Integer,
        server_default='0',
        comment='Quantos pontos válidos (auto_infracao_coordenada) formam geom.',
    )
    geom = mapped_column(
        Geometry('MULTIPOINT', srid=SRID, spatial_index=False),
        comment='Pontos válidos do auto em SIRGAS 2000; nulo sem coordenada válida.',
    )
    carregado_em: Mapped[datetime] = _carregado_em()
    atualizado_em: Mapped[datetime] = _atualizado_em()


class SilverAutoInfracaoCoordenada(Base):
    """Ponto informado no CERBERUS. ``situacao``: ``original`` (já estava na Bahia),
    ``corrigida`` (sinal trocado, separador decimal perdido, lat/long invertidas) ou
    ``invalida`` (sem conserto; ``geom`` nulo)."""

    __tablename__ = 'auto_infracao_coordenada'
    __table_args__ = (
        CheckConstraint(
            "situacao IN ('original', 'corrigida', 'invalida')", name='situacao'
        ),
        Index('auto_infracao_coordenada_geom_idx', 'geom', postgresql_using='gist'),
        {
            'schema': SILVER,
            'comment': 'Pontos dos autos na tabela COORDENADAS do CERBERUS, com o '
            'valor original e o corrigido.',
        },
    )

    coordenadas_id: Mapped[str] = mapped_column(
        Text, primary_key=True, comment='Chave do ponto no CERBERUS (COORDENADAS).'
    )
    processo_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(f'{SILVER}.auto_infracao.processo_id', ondelete='CASCADE'),
        index=True,
        comment='Auto do ponto (auto_infracao).',
    )
    latitude_origem: Mapped[float | None] = mapped_column(
        Double, comment='Latitude como está no CERBERUS.'
    )
    longitude_origem: Mapped[float | None] = mapped_column(
        Double, comment='Longitude como está no CERBERUS.'
    )
    latitude: Mapped[float | None] = mapped_column(
        Double,
        comment='Latitude dentro da Bahia (original ou corrigida); nula se inválida.',
    )
    longitude: Mapped[float | None] = mapped_column(
        Double,
        comment='Longitude dentro da Bahia (original ou corrigida); nula se inválida.',
    )
    situacao: Mapped[str] = mapped_column(
        Text,
        comment='original (já estava na Bahia), corrigida (sinal trocado, separador '
        'decimal perdido ou lat/long invertidas) ou invalida (sem conserto).',
    )
    geom = mapped_column(
        Geometry('POINT', srid=SRID, spatial_index=False),
        comment='O ponto em SIRGAS 2000; nulo se inválido.',
    )
    carregado_em: Mapped[datetime] = _carregado_em()
    atualizado_em: Mapped[datetime] = _atualizado_em()


class SilverCliente(Base):
    """Cliente do CERBERUS (pessoa física ou jurídica) ligado a algum auto."""

    __tablename__ = 'cliente'
    __table_args__ = {
        'schema': SILVER,
        'comment': 'Clientes do CERBERUS (CLIENTE) ligados a algum auto: os autuados e '
        'o gerador dos processos. CPF/CNPJ como estão, sem validação.',
    }

    cliente_id: Mapped[str] = mapped_column(
        Text, primary_key=True, comment='Chave do cliente no CERBERUS (CLIENTE).'
    )
    cliente: Mapped[str | None] = mapped_column(Text, comment='Nome ou razão social.')
    cpf: Mapped[str | None] = mapped_column(Text, comment='CPF como está no CERBERUS.')
    cnpj: Mapped[str | None] = mapped_column(
        Text, comment='CNPJ como está no CERBERUS.'
    )
    rg: Mapped[str | None] = mapped_column(Text, comment='RG como está no CERBERUS.')
    denunciante: Mapped[str | None] = mapped_column(
        Text, comment='1 se o cliente está marcado como denunciante; 0 ou nulo se não.'
    )
    excluido: Mapped[bool | None] = mapped_column(
        Boolean, comment='Se o cliente está marcado como excluído no CERBERUS.'
    )
    carregado_em: Mapped[datetime] = _carregado_em()
    atualizado_em: Mapped[datetime] = _atualizado_em()


class SilverProcessoCliente(Base):
    """Vínculo de um auto com um cliente. ``gerador_acao`` falso: o autuado."""

    __tablename__ = 'processo_cliente'
    __table_args__ = {
        'schema': SILVER,
        'comment': 'Vínculos dos autos com os clientes (PROCESSO_CLIENTE). Num auto, '
        'gerador_acao falso é o autuado; verdadeiro, quem gerou o processo (o "CRA").',
    }

    processo_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(f'{SILVER}.auto_infracao.processo_id', ondelete='CASCADE'),
        primary_key=True,
        comment='Auto (auto_infracao).',
    )
    cliente_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(f'{SILVER}.cliente.cliente_id', ondelete='CASCADE'),
        primary_key=True,
        index=True,
        comment='Cliente ligado ao auto (cliente).',
    )
    gerador_acao: Mapped[bool | None] = mapped_column(
        Boolean, comment='Verdadeiro: quem gerou o processo; falso: o autuado.'
    )
    carregado_em: Mapped[datetime] = _carregado_em()
    atualizado_em: Mapped[datetime] = _atualizado_em()


class EtlExecucao(Base):
    """Uma execução do ETL: contagens e o resumo em ``detalhes``."""

    __tablename__ = 'etl_execucao'
    __table_args__ = {
        'schema': SILVER,
        'comment': 'Histórico das execuções do ETL, uma linha por carga.',
    }

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, comment='Número da carga.'
    )
    processo: Mapped[str] = mapped_column(
        Text, comment='O que foi carregado (autos_infracao).'
    )
    inicio: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), comment='Início da execução (antes da extração).'
    )
    fim: Mapped[datetime] = _momento('Fim da execução (gravação desta linha).')
    lidos: Mapped[int] = mapped_column(Integer, comment='Autos lidos do CERBERUS.')
    inseridos: Mapped[int] = mapped_column(Integer, comment='Autos novos no silver.')
    atualizados: Mapped[int] = mapped_column(
        Integer, comment='Autos que já existiam e mudaram.'
    )
    removidos: Mapped[int] = mapped_column(
        Integer, comment='Autos que sumiram do CERBERUS e foram apagados.'
    )
    detalhes = mapped_column(
        JSONB,
        comment='Resumo da carga: autos, coordenadas, clientes e vínculos.',
    )
