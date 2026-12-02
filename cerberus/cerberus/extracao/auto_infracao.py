"""Extração do ``texto_auto_infracao``: regex nos campos mecânicos, LLM no resto.

Para cada auto:

1. ``regex_auto_infracao.extrair_pela_regex`` lê os campos que o texto escreve de forma
   mecânica (data de lavratura, órgão, constatação, datum, gravidade, lacre, modalidade,
   valor da multa, notificação). A regex só devolve o que acha com segurança.
2. O LLM recebe o esquema do subtipo (``esquema_do_auto``) reduzido aos campos que a
   regex não leu (``esquema_parcial``): conduta, local, autuado, coordenadas, espécies,
   exigências, bens etc., mais os campos mecânicos que a regex não achou naquele texto.
   O que a regex leu não é pedido ao modelo, então ele não tem como contradizê-la.
3. As duas respostas são juntadas e validadas no esquema completo, que normaliza os
   valores e calcula ``pontos`` e ``poligonos``.

Sem LLM (``chamar_llm=None``) ou se ele falhar, fica só a regex: os campos que ela não
leu vão vazios (null, lista vazia, ``False``) e o resultado sai com ``modelo='regex'``,
para ser extraído de novo quando o LLM estiver disponível.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from typing import get_origin

from pydantic import BaseModel, create_model

from cerberus.extracao import llm
from cerberus.extracao.modelo_auto_infracao import (
    AutoInfracao,
    esquema_do_auto,
    texto_extraivel,
)
from cerberus.extracao.normalizacao import normalizar_texto
from cerberus.extracao.regex_auto_infracao import extrair_pela_regex

MODELO_SO_REGEX = 'regex'

NOME_POR_SIGLA = {
    'AIAD': 'advertência',
    'AIAP': 'apreensão',
    'AIDF': 'destruição de fornos para produção de carvão vegetal',
    'AIDM': 'demolição',
    'AIDP': 'destruição ou inutilização de produtos',
    'AIEM': 'embargo',
    'AIIN': 'interdição',
    'AIMU': 'multa',
}

# A lavratura costuma ser no dia da formação do processo; mais de um ano de distância é,
# quase sempre, erro de digitação no ano do texto ("2001" no lugar de "2011").
DIAS_LAVRATURA_FORMACAO = 365

# Vértices de alguma área listados fora da ordem do contorno: o polígono foi montado na
# ordem de menor perímetro, deduzida, e não na do texto (ver ``ordenar_vertices``).
ALERTA_VERTICES_REORDENADOS = 'vertices_reordenados'

# (esquema parcial, instruções, texto) -> JSON do modelo, antes dos validadores
# (``dict``) ou já validado no esquema parcial (``BaseModel``, nos testes)
ChamadaLLM = Callable[[type[BaseModel], str, str], dict | BaseModel]


def instrucoes(sigla_tipo: str) -> str:
    """Mensagem de sistema do modelo para o subtipo."""
    regras = [
        'O texto é de um único auto. Use somente o que está escrito nele. Se uma '
        'informação não aparece, use null (ou lista vazia nos campos de lista). Não '
        'invente valores.',
        'Copie nomes, documentos, números e coordenadas exatamente como estão no texto.',
        'Datas sempre no formato AAAA-MM-DD, qualquer que seja a forma no texto: por '
        'extenso ("aos cinco dias do mês de agosto de 2010" -> 2010-08-05), com ano de '
        'dois dígitos (06.12.18 -> 2018-12-06) ou com erro de digitação (27/05/215 -> '
        '2015-05-27). Se não der para saber o dia, o mês ou o ano, use null.',
        'Em coordenada, copie todos os pares de coordenadas do texto, na ordem, sem '
        'pular nenhum: cada vértice de área (tipo vertice) e cada ponto (tipo ponto). '
        'Se o texto descreve mais de uma área ou poligonal ("ÁREA 1", "ÁREA 2"), '
        'numere os vértices de cada uma em area (1, 2, ...); com uma área só, area é '
        '1. Pares em UTM também entram, com o fuso em fuso_utm quando o texto o '
        'informa.',
        '"Supra identificado", "supracitado" e "o autuado" não são nomes: sem o nome '
        'escrito no texto, autuado é null.',
        'Responda somente com o JSON.',
    ]
    nome = NOME_POR_SIGLA.get(sigla_tipo, 'infração')
    return (
        f'Você extrai dados de um auto de infração de {nome} lavrado por órgão '
        'ambiental da Bahia (CRA, IMA, INEMA ou CEPRAM) e registrado no sistema '
        'CERBERUS.\n\nRegras:\n' + '\n'.join(f'- {regra}' for regra in regras)
    )


@lru_cache
def esquema_parcial(
    esquema: type[AutoInfracao], campos: frozenset[str]
) -> type[BaseModel]:
    """O esquema só com ``campos``, com as mesmas descrições, para pedir ao modelo.

    Os validadores do esquema completo não vêm junto (os dos modelos aninhados vêm): a
    resposta é validada no esquema completo depois de juntada à regex.
    """
    campos_do_esquema = {
        nome: (info.annotation, info)
        for nome, info in esquema.model_fields.items()
        if nome in campos
    }
    return create_model(
        f'{esquema.__name__}Parcial', __doc__=esquema.__doc__, **campos_do_esquema
    )


def _vazio(esquema: type[BaseModel], campo: str):
    """Valor de campo não achado: lista vazia, ``False`` ou ``None``."""
    anotacao = esquema.model_fields[campo].annotation
    if get_origin(anotacao) is list:
        return []
    if anotacao is bool:
        return False
    return None


@dataclass
class ResultadoExtracao:
    """O auto validado e de onde veio cada campo.

    - ``campos_regex``: campos lidos pela regex.
    - ``campos_llm``: campos pedidos ao LLM (vazio se ele não foi chamado ou falhou).
    - ``erro_llm``: a falha do LLM (Ollama fora do ar, JSON fora do esquema).
    - ``alertas``: incoerências do texto para revisão (ver ``alertas``) e campos que
      chegaram ao tamanho máximo, ``campo_no_limite:<campo>`` (ver ``campos_no_limite``).
    - ``modelo``: ``regex`` ou ``regex+<modelo do LLM>``.
    """

    auto: AutoInfracao
    campos_regex: list[str]
    campos_llm: list[str] = field(default_factory=list)
    erro_llm: str | None = None
    alertas: list[str] = field(default_factory=list)
    modelo: str = MODELO_SO_REGEX


def alertas(auto: AutoInfracao, data_formacao: date | None) -> list[str]:
    """Incoerências que o texto traz (erro de digitação), não da extração."""
    achados = []
    lavratura = auto.dt_lavratura and date.fromisoformat(auto.dt_lavratura)
    constatacao = auto.dt_constatacao and date.fromisoformat(auto.dt_constatacao)
    if (
        lavratura
        and data_formacao
        and abs((lavratura - data_formacao).days) > DIAS_LAVRATURA_FORMACAO
    ):
        achados.append('lavratura_distante_da_formacao')
    if lavratura and constatacao and constatacao > lavratura:
        achados.append('constatacao_depois_da_lavratura')
    if auto.areas_reordenadas():
        achados.append(ALERTA_VERTICES_REORDENADOS)
    return achados


def campos_no_limite(esquema_: type[BaseModel], dados: dict) -> list[str]:
    """Campos do JSON do modelo (antes dos validadores) que chegaram ao ``maxLength``.

    Chegar ao limite quase sempre é laço cortado pela gramática (ver
    ``modelo_comum._texto_ate``), então o valor está truncado e precisa de revisão.
    Devolve caminhos como ``local_infracao.municipio`` e ``especie_citada[]``.
    """
    esquema = esquema_.model_json_schema()
    definicoes = esquema.get('$defs', {})

    def opcoes(no: dict) -> list[dict]:
        if '$ref' in no:
            return opcoes(definicoes[no['$ref'].rsplit('/', 1)[-1]])
        if 'anyOf' in no:
            return [o for alternativa in no['anyOf'] for o in opcoes(alternativa)]
        return [no]

    achados = set()

    def visitar(no: dict, valor, caminho: str) -> None:
        alternativas = opcoes(no)
        if isinstance(valor, str):
            limites = [a['maxLength'] for a in alternativas if 'maxLength' in a]
            if any(len(valor) >= limite for limite in limites):
                achados.add(caminho)
        elif isinstance(valor, list):
            for itens in (a['items'] for a in alternativas if 'items' in a):
                for item in valor:
                    visitar(itens, item, f'{caminho}[]')
        elif isinstance(valor, dict):
            for propriedades in (a['properties'] for a in alternativas if 'properties' in a):
                for nome, subvalor in valor.items():
                    if nome in propriedades:
                        visitar(
                            propriedades[nome],
                            subvalor,
                            f'{caminho}.{nome}' if caminho else nome,
                        )

    visitar(esquema, dados, '')
    return sorted(achados)


def extrair_auto(
    texto: str | None,
    sigla_tipo: str,
    chamar_llm: ChamadaLLM | None = None,
    nome_modelo: str | None = None,
    data_formacao: date | None = None,
) -> ResultadoExtracao | None:
    """Extrai o auto do texto; ``None`` se o texto não tem o que extrair.

    ``chamar_llm`` recebe o esquema parcial, as instruções e o texto (ver
    ``chamada_ollama``); ``nome_modelo`` vai em ``ResultadoExtracao.modelo``.
    """
    if not texto_extraivel(texto):
        return None
    sigla = sigla_tipo.strip().upper()
    esquema = esquema_do_auto(sigla)
    normalizado = normalizar_texto(texto)

    pela_regex = extrair_pela_regex(normalizado, sigla)
    faltantes = frozenset(esquema.model_fields) - set(pela_regex)

    pelo_llm, campos_llm, erro_llm, no_limite = {}, [], None, []
    if chamar_llm is not None and faltantes:
        try:
            parcial = esquema_parcial(esquema, faltantes)
            bruto = chamar_llm(parcial, instrucoes(sigla), normalizado)
            if isinstance(bruto, BaseModel):
                bruto = bruto.model_dump()
            pelo_llm = parcial.model_validate(bruto).model_dump()
            campos_llm = sorted(faltantes)
            no_limite = campos_no_limite(parcial, bruto)
        except Exception as erro:  # Ollama fora do ar, saída fora do esquema
            erro_llm = repr(erro)

    dados = {campo: _vazio(esquema, campo) for campo in faltantes}
    dados |= {campo: valor for campo, valor in pelo_llm.items() if campo in faltantes}
    dados |= pela_regex
    auto = esquema.model_validate(dados)

    return ResultadoExtracao(
        auto=auto,
        campos_regex=sorted(pela_regex),
        campos_llm=campos_llm,
        erro_llm=erro_llm,
        alertas=alertas(auto, data_formacao)
        + [f'campo_no_limite:{campo}' for campo in no_limite],
        modelo=(
            f'{MODELO_SO_REGEX}+{nome_modelo or "llm"}'
            if campos_llm
            else MODELO_SO_REGEX
        ),
    )


def chamada_ollama(
    modelo: str = llm.MODELO_PADRAO, base_url: str = llm.BASE_URL_PADRAO, **parametros
) -> ChamadaLLM:
    """``ChamadaLLM`` com o Ollama, reaproveitando a cadeia de cada esquema parcial.

    Pode ser chamada de várias threads ao mesmo tempo (``--paralelo``).
    """
    cadeias = {}
    trava = threading.Lock()

    def chamar(esquema: type[BaseModel], instrucoes_: str, texto: str) -> dict:
        chave = (esquema, instrucoes_)
        with trava:
            if chave not in cadeias:
                cadeias[chave] = llm.criar_extrator(
                    esquema, instrucoes_, modelo=modelo, base_url=base_url, **parametros
                )
            cadeia = cadeias[chave]
        return cadeia.invoke({'trecho': texto})

    return chamar
