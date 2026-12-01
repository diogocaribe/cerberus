"""Esquema ``dominio``: tabelas de lookup, como no projeto ``diario_oficial``.

Preenchidas por migração. ``tipo_ato`` vem dos tipos de processo do CERBERUS que o ETL
carrega em ``silver.auto_infracao`` (``sigla_tipo`` e ``tipo_auto``).
"""

from sqlalchemy import Identity, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from cerberus.db.base import DOMINIO, Base


class TipoAto(Base):
    """Tipo de ato (no CERBERUS, o tipo de processo).

    Ex.: nome ``Auto de Infração de Multa``, sigla ``AIMU``. Como no DOE, a sigla
    não é única sozinha; o par (``id``, ``sigla``) é, para que a tabela que guarda os
    dois (``auto_infracao.auto_infracao``) não os deixe divergir.
    """

    __tablename__ = 'tipo_ato'
    __table_args__ = (
        UniqueConstraint('id', 'sigla', name='tipo_ato_id_sigla_key'),
        {
            'schema': DOMINIO,
            'comment': 'Tipos de ato; no CERBERUS, os tipos de processo dos autos '
            '(TIPO_PROCESSO), vindos do ETL.',
        },
    )

    id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True, comment='Chave do tipo.'
    )
    nome: Mapped[str] = mapped_column(
        Text, unique=True, comment='Nome do tipo (ex.: Auto de Infração de Multa).'
    )
    sigla: Mapped[str | None] = mapped_column(
        Text, comment='Sigla do tipo (ex.: AIMU); escolhe a tabela do subtipo do auto.'
    )
