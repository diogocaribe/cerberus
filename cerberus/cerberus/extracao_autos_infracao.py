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

Se o Ollama falhar seguidamente (conexão ou servidor fora do ar), a execução para em vez
de gravar milhares de extrações só pela regex. Resposta do modelo cortada ou fora do
esquema não conta: o auto fica gravado com ``erro_llm`` e a extração segue.

Com o LLM, ``paralelo`` autos são enviados ao Ollama ao mesmo tempo
(``OLLAMA_PARALELO``, padrão 4). O
Ollama só os atende juntos se ``OLLAMA_NUM_PARALLEL`` for pelo menos esse número; com
4 vagas, a extração do ``qwen3:14b`` fica ~2,6 vezes mais rápida na mesma GPU. A
gravação continua na thread principal, na ordem em que os autos ficam prontos.
"""

import hashlib
import json
import logging
import time as relogio
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack, closing
from datetime import datetime
from typing import TypeVar

from sqlalchemy import create_engine, delete, func, inspect, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from cerberus.db import versionamento
from cerberus.db.auto_infracao import AutoInfracao as AutoGravado
from cerberus.db.auto_infracao import Extracao
from cerberus.db.dominio import TipoAto
from cerberus.db.silver import SilverAutoInfracao
from cerberus.extracao import llm
from cerberus.extracao.auto_infracao import (
    ALERTA_VERTICES_REORDENADOS,
    MODELO_SO_REGEX,
    chamada_ollama,
    extrair_auto,
)
from cerberus.extracao.gravacao_auto_infracao import para_extracao, para_geometria
from cerberus.extracao.modelo_auto_infracao import (
    TAMANHO_MINIMO_TEXTO,
    esquema_do_auto,
)
from cerberus.pg import get_pg_connection

log = logging.getLogger('cerberus.extracao')

FALHAS_SEGUIDAS_DO_LLM = 5
LOTE_SEM_LLM = 500

E = TypeVar('E')
S = TypeVar('S')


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
            SilverAutoInfracao.municipio,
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


def conforme_terminam(
    funcao: Callable[[E], S], itens: Iterable[E], paralelo: int
) -> Iterator[S]:
    """``map(funcao, itens)`` com até ``paralelo`` chamadas ao mesmo tempo, fora de ordem.

    Devolve cada resultado assim que fica pronto: um auto lento (o modelo em laço até o
    ``num_predict``) não deixa as outras vagas do Ollama ociosas esperando por ele.
    Mantém no máximo ``2 * paralelo`` itens pedidos à frente do que já foi consumido,
    para as vagas não ficarem ociosas enquanto a thread principal grava.
    Se quem consome parar (erro ou ``close``), os itens ainda não iniciados são
    cancelados e só os que estão em andamento terminam.
    """
    if paralelo <= 1:
        yield from map(funcao, itens)
        return
    with ThreadPoolExecutor(max_workers=paralelo) as pool:
        pendentes = set()
        try:
            for item in itens:
                pendentes.add(pool.submit(funcao, item))
                while len(pendentes) >= 2 * paralelo:
                    prontos, pendentes = wait(pendentes, return_when=FIRST_COMPLETED)
                    for futuro in prontos:
                        yield futuro.result()
            while pendentes:
                prontos, pendentes = wait(pendentes, return_when=FIRST_COMPLETED)
                for futuro in prontos:
                    yield futuro.result()
        finally:
            for futuro in pendentes:
                futuro.cancel()


def run(
    usar_llm: bool = True,
    modelo_llm: str = llm.MODELO_PADRAO,
    base_url: str = llm.BASE_URL_PADRAO,
    siglas: list[str] | None = None,
    limite: int | None = None,
    reextrair: bool = False,
    dry_run: bool = False,
    paralelo: int = llm.PARALELO_PADRAO,
) -> dict:
    modelo = f'{MODELO_SO_REGEX}+{modelo_llm}' if usar_llm else MODELO_SO_REGEX
    chamar_llm = chamada_ollama(modelo_llm, base_url) if usar_llm else None
    paralelo = max(paralelo, 1) if usar_llm else 1

    def extrair(linha) -> tuple:
        _, sigla, data_formacao, texto, municipio = linha
        return linha, extrair_auto(
            texto,
            sigla,
            chamar_llm,
            modelo_llm,
            data_formacao.date() if isinstance(data_formacao, datetime) else None,
            municipio,
        )

    engine = criar_engine()
    if not dry_run:
        garantir_tabelas()

    resumo = Counter()
    origem = Counter()
    falhas_seguidas = 0
    inicio = relogio.monotonic()
    with Session(engine) as sessao, ExitStack() as pilha:
        autos = autos_a_extrair(sessao, modelo, siglas, reextrair, limite)
        log.info(
            'autos a extrair: %d (modelo %s, paralelo %d)', len(autos), modelo, paralelo
        )
        # fechar o gerador (fim ou qualquer erro) cancela o que não foi ao Ollama
        extraidos = pilha.enter_context(closing(conforme_terminam(extrair, autos, paralelo)))
        for indice, (linha, resultado) in enumerate(extraidos, 1):
            processo_id, sigla, _, texto, _ = linha
            if resultado is None:
                resumo['sem_texto'] += 1
                continue
            resumo['extraidos'] += 1
            resumo['com_alerta'] += bool(resultado.alertas)
            origem.update(f'regex:{campo}' for campo in resultado.campos_regex)
            if resultado.erro_llm:
                resumo['erro_llm'] += 1
                log.warning('LLM falhou em %s: %s', processo_id, resultado.erro_llm)
            # Só erro de conexão/servidor conta: resposta cortada ou fora do esquema é
            # problema do auto, fica gravada com erro_llm e a extração segue. Se
            # contasse, os mesmos autos difíceis no início da fila derrubavam cada
            # reinício e a extração ficava presa neles.
            if resultado.falha_no_ollama:
                falhas_seguidas += 1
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


# ------------------------------------------------------------ recálculo das geometrias


# campos da resposta que saem das coordenadas e são refeitos pelo recálculo
CAMPOS_DAS_COORDENADAS = (
    'pontos',
    'poligonos',
    'sistema_referencia_espacial',
    'sistema_referencia_inferido',
    'fuso_utm',
    'fuso_utm_origem',
)
# valor dos campos novos numa resposta gravada antes deles: o mesmo que a migração 0010
# põe nas colunas (sem UTM, nada muda e a extração não é reescrita)
PADRAO_DOS_CAMPOS_NOVOS = {'sistema_referencia_inferido': False}


def recalcular_geometrias(dry_run: bool = False) -> dict:
    """Refaz a geometria e o sistema de referência das extrações gravadas, sem o LLM.

    Os pares que o modelo copiou do texto ficam em ``resposta['coordenada']``; daqui
    saem de novo, com as regras atuais do esquema, ``pontos``, ``poligonos``, o fuso
    dos pares UTM e o sistema de referência inferido (ex.: vértices fora da ordem do
    contorno, ver ``ordenar_vertices``; fuso pelo município, ver
    ``AutoInfracao._fuso_utm``). Atualiza essas colunas do auto, os mesmos campos no
    JSON ``resposta`` e o alerta ``vertices_reordenados``; os demais campos e alertas
    ficam como estão. Rodar de novo não muda nada.

    Só olha as extrações com coordenada ou já com o alerta. Rode com a extração
    parada: ela troca as linhas que este recálculo atualiza.
    """
    engine = criar_engine()
    if not dry_run:
        garantir_tabelas()
    resumo = Counter()
    with Session(engine) as sessao:
        extracoes = sessao.execute(
            select(
                Extracao.id, Extracao.processo_id, Extracao.sigla_tipo,
                Extracao.resposta, Extracao.alertas, SilverAutoInfracao.municipio,
            )
            .join(
                SilverAutoInfracao,
                SilverAutoInfracao.processo_id == Extracao.processo_id,
            )
            .where(
                (func.jsonb_array_length(Extracao.resposta['coordenada']) > 0)
                | Extracao.alertas.any(ALERTA_VERTICES_REORDENADOS)
            )
        ).all()
        log.info('extrações com coordenada: %d', len(extracoes))
        for id_, processo_id, sigla, resposta, alertas, municipio in extracoes:
            resumo['lidas'] += 1
            try:
                auto = esquema_do_auto(sigla).model_validate(
                    resposta, context={'municipio_cerberus': municipio}
                )
            except Exception as erro:  # resposta gravada por um esquema antigo
                resumo['erro'] += 1
                log.warning('%s não valida no esquema atual: %r', processo_id, erro)
                continue
            novos = auto.model_dump(mode='json', include=set(CAMPOS_DAS_COORDENADAS))
            reordenada = bool(auto.areas_reordenadas())
            novos_alertas = [a for a in alertas if a != ALERTA_VERTICES_REORDENADOS]
            if reordenada:
                novos_alertas.append(ALERTA_VERTICES_REORDENADOS)
            if (
                all(
                    novos[campo]
                    == resposta.get(campo, PADRAO_DOS_CAMPOS_NOVOS.get(campo))
                    for campo in novos
                )
                and novos_alertas == alertas
            ):
                continue
            resumo['alteradas'] += 1
            resumo['reordenadas'] += reordenada
            resumo['sistema_inferido'] += novos['sistema_referencia_inferido']
            log.info(
                '%s: recalculada (fuso %s por %s%s%s)',
                processo_id, novos['fuso_utm'], novos['fuso_utm_origem'],
                ', sistema inferido' if novos['sistema_referencia_inferido'] else '',
                ', vértices reordenados' if reordenada else '',
            )
            if dry_run:
                continue
            sessao.execute(
                update(AutoGravado)
                .where(AutoGravado.extracao_id == id_)
                .values(
                    novos
                    | {
                        'pontos': para_geometria(novos['pontos']),
                        'poligonos': para_geometria(novos['poligonos']),
                    }
                )
            )
            sessao.execute(
                update(Extracao)
                .where(Extracao.id == id_)
                .values(resposta=resposta | novos, alertas=novos_alertas)
            )
        if not dry_run:
            sessao.commit()
    log.info('resumo: %s', dict(resumo))
    return dict(resumo)
