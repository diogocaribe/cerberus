"""Extração do ``texto_auto_infracao`` dos autos carregados pelo ETL: regex + LLM.

    python -m cerberus.cli extrair                  # regex + LLM (Ollama)
    python -m cerberus.cli extrair --sem-llm        # só a regex (rápido)
    python -m cerberus.cli extrair --sigla AIMU --limite 50 --dry-run

Lê ``silver.auto_infracao`` (carregada por ``cerberus.etl_autos_infracao``), extrai cada
texto com ``cerberus.extracao.auto_infracao.extrair_auto`` e grava no esquema
``auto_infracao``: ``extracao`` (controle), ``auto_infracao`` e a tabela do subtipo
(``auto_multa``, ``auto_interdicao``...), com pessoa, endereços e as tabelas filhas
(``coordenada_extraida``, ``exigencia``, ``bem_produto_autuado``). A conversão fica em
``cerberus.extracao.gravacao_auto_infracao``.

Só extrai o que falta ou mudou: auto sem extração, texto com outro md5 ou, com o LLM,
extração feita por outro modelo (inclusive as feitas só pela regex). ``--sem-llm`` nunca
troca uma extração com LLM por uma só da regex. Grava auto a auto (com o LLM), então
interromper e rodar de novo continua de onde parou.

Se o LLM falhar seguidamente (Ollama fora do ar), a execução para em vez de gravar
milhares de extrações só pela regex.
"""

import hashlib
import json
import logging
import time as relogio
from collections import Counter
from datetime import datetime

from sqlalchemy import create_engine, delete, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from cerberus.db import versionamento
from cerberus.db.auto_infracao import Extracao
from cerberus.db.dominio import TipoAto
from cerberus.db.silver import SilverAutoInfracao
from cerberus.extracao import llm
from cerberus.extracao.auto_infracao import (
    MODELO_SO_REGEX,
    chamada_ollama,
    extrair_auto,
)
from cerberus.extracao.gravacao_auto_infracao import para_extracao
from cerberus.extracao.modelo_auto_infracao import TAMANHO_MINIMO_TEXTO
from cerberus.pg import get_pg_connection

log = logging.getLogger('cerberus.extracao')

FALHAS_SEGUIDAS_DO_LLM = 5
LOTE_SEM_LLM = 500


def md5_do_texto(texto: str) -> str:
    """O mesmo ``md5(texto)`` do Postgres, para comparar no SQL."""
    return hashlib.md5(texto.encode('utf-8')).hexdigest()


# --------------------------------------------------------------------------- banco


def criar_engine() -> Engine:
    return create_engine('postgresql+psycopg://', creator=get_pg_connection)


def garantir_tabelas() -> None:
    """Leva o banco à última migração (tabelas do ETL e da extração)."""
    versionamento.atualizar()


def autos_a_extrair(
    sessao: Session,
    modelo: str,
    siglas: list[str] | None,
    reextrair: bool,
    limite: int | None,
) -> list:
    """Autos sem extração, com texto mudado ou extraídos por outro modelo.

    Só com o LLM o modelo diferente conta: ``modelo == 'regex'`` não refaz o que já
    passou pelo LLM. Sem a tabela de extração (``--dry-run`` antes da primeira carga),
    todos os autos com texto.
    """
    texto = SilverAutoInfracao.texto_auto_infracao
    consulta = (
        select(
            SilverAutoInfracao.processo_id,
            SilverAutoInfracao.sigla_tipo,
            SilverAutoInfracao.data_formacao,
            texto,
        )
        .where(func.length(texto) >= TAMANHO_MINIMO_TEXTO)
        .order_by(
            SilverAutoInfracao.data_formacao.desc().nulls_last(),
            SilverAutoInfracao.processo_id,
        )
    )
    extracao = Extracao
    tabela_existe = inspect(sessao.connection()).has_table(
        extracao.__tablename__, schema=extracao.__table__.schema
    )
    if tabela_existe and not reextrair:
        desatualizada = extracao.processo_id.is_(None) | (
            extracao.texto_md5 != func.md5(texto)
        )
        if modelo != MODELO_SO_REGEX:
            desatualizada |= extracao.modelo != modelo
        consulta = consulta.outerjoin(
            extracao, extracao.processo_id == SilverAutoInfracao.processo_id
        ).where(desatualizada)
    if siglas:
        consulta = consulta.where(SilverAutoInfracao.sigla_tipo.in_(siglas))
    if limite:
        consulta = consulta.limit(limite)
    return list(sessao.execute(consulta))


def tipo_ato_id(sessao: Session, sigla: str) -> int:
    """O id de ``dominio.tipo_ato`` da sigla; erro se não houver um só."""
    return sessao.scalars(select(TipoAto.id).where(TipoAto.sigla == sigla)).one()


def gravar(sessao: Session, extracao: Extracao) -> None:
    """Troca a extração do auto: apaga a anterior (o auto, as filhas e os endereços
    saem em cascata) e grava a nova. O tipo do auto vem do domínio, pela sigla, e os
    autuados, do CERBERUS (``auto_infracao.sincronizar_autuados``), que também confere
    o nome do texto."""
    sessao.execute(delete(Extracao).where(Extracao.processo_id == extracao.processo_id))
    auto = extracao.auto
    auto.tipo_ato_id = tipo_ato_id(sessao, auto.sigla_tipo)
    sessao.add(extracao)
    sessao.flush()
    sessao.execute(
        text('SELECT auto_infracao.sincronizar_autuados(:processo_id)'),
        {'processo_id': extracao.processo_id},
    )


# --------------------------------------------------------------------------- execução


def run(
    usar_llm: bool = True,
    modelo_llm: str = llm.MODELO_PADRAO,
    base_url: str = llm.BASE_URL_PADRAO,
    siglas: list[str] | None = None,
    limite: int | None = None,
    reextrair: bool = False,
    dry_run: bool = False,
) -> dict:
    modelo = f'{MODELO_SO_REGEX}+{modelo_llm}' if usar_llm else MODELO_SO_REGEX
    chamar_llm = chamada_ollama(modelo_llm, base_url) if usar_llm else None
    engine = criar_engine()
    if not dry_run:
        garantir_tabelas()

    resumo = Counter()
    origem = Counter()
    falhas_seguidas = 0
    inicio = relogio.monotonic()
    with Session(engine) as sessao:
        autos = autos_a_extrair(sessao, modelo, siglas, reextrair, limite)
        log.info('autos a extrair: %d (modelo %s)', len(autos), modelo)
        for indice, (processo_id, sigla, data_formacao, texto) in enumerate(autos, 1):
            resultado = extrair_auto(
                texto,
                sigla,
                chamar_llm,
                modelo_llm,
                data_formacao.date() if isinstance(data_formacao, datetime) else None,
            )
            if resultado is None:
                resumo['sem_texto'] += 1
                continue
            resumo['extraidos'] += 1
            resumo['com_alerta'] += bool(resultado.alertas)
            origem.update(f'regex:{campo}' for campo in resultado.campos_regex)
            if resultado.erro_llm:
                resumo['erro_llm'] += 1
                falhas_seguidas += 1
                log.warning('LLM falhou em %s: %s', processo_id, resultado.erro_llm)
                if falhas_seguidas >= FALHAS_SEGUIDAS_DO_LLM:
                    sessao.rollback()
                    raise RuntimeError(
                        f'LLM falhou {falhas_seguidas} vezes seguidas ({base_url}, '
                        f'{modelo_llm}); extração interrompida'
                    )
            else:
                falhas_seguidas = 0

            extracao = para_extracao(
                processo_id, sigla, resultado, md5_do_texto(texto)
            )
            if dry_run:
                print(
                    json.dumps(
                        {
                            'processo_id': processo_id,
                            'sigla_tipo': sigla,
                            'modelo': resultado.modelo,
                            'campos_regex': resultado.campos_regex,
                            'alertas': resultado.alertas,
                            'erro_llm': resultado.erro_llm,
                            **resultado.auto.model_dump(mode='json'),
                        },
                        ensure_ascii=False,
                    )
                )
                continue
            gravar(sessao, extracao)
            if usar_llm or indice % LOTE_SEM_LLM == 0:
                sessao.commit()
            if indice % 100 == 0:
                decorrido = relogio.monotonic() - inicio
                log.info(
                    '%d/%d autos (%.1f/s) %s',
                    indice,
                    len(autos),
                    indice / decorrido,
                    dict(resumo),
                )
        if not dry_run:
            sessao.commit()

    resumo_final = {
        **resumo,
        'modelo': modelo,
        'campos_pela_regex': dict(origem.most_common()),
    }
    log.info('resumo: %s', json.dumps(resumo_final, ensure_ascii=False))
    return resumo_final
