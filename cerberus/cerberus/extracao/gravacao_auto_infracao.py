"""Converte o resultado de ``extrair_auto`` nas entidades do esquema ``auto_infracao``.

Cada campo do esquema Pydantic vai para a coluna de mesmo nome, com o tipo do banco
(``valor_da_coluna``); um campo sem coluna é erro (``CampoSemColuna``), para o JSON e
o banco não divergirem. Os objetos aninhados viram entidades ligadas por FK:

- ``autuado`` vira ``autuado_nome`` e ``endereco_autuado`` do auto. A pessoa autuada
  (com CPF/CNPJ) não vem do texto, e sim do CERBERUS: quem grava chama
  ``auto_infracao.sincronizar_autuados`` depois de gravar o auto;
- ``local_infracao`` vira ``Endereco`` (nada, se veio vazio);
- ``coordenada`` vira ``CoordenadaExtraida``, um par por linha;
- as listas de objetos dos subtipos (``exigencia``, ``bem_apreendido``,
  ``produto_destruido``) viram linhas da tabela filha da relação de mesmo nome;
- ``pontos`` e ``poligonos`` já chegam em SIRGAS 2000.

Não abre conexão.
"""

from datetime import date, time
from decimal import Decimal

from geoalchemy2 import WKTElement
from sqlalchemy import inspect

from cerberus.db import auto_infracao as entidades
from cerberus.db.base import SRID
from cerberus.extracao.auto_infracao import ResultadoExtracao

# Campos que não são colunas do auto: viram entidades à parte ou geometria.
CAMPOS_ANINHADOS = {
    'autuado',
    'local_infracao',
    'coordenada',
    'pontos',
    'poligonos',
}

CONVERSORES = {
    date: date.fromisoformat,
    time: time.fromisoformat,
    Decimal: lambda valor: Decimal(str(valor)),
}


class CampoSemColuna(ValueError):
    """Campo do esquema Pydantic sem coluna na entidade."""


def valor_da_coluna(coluna, valor):
    """``valor`` convertido para o tipo Python da ``coluna`` (data, hora, Decimal)."""
    if valor is None:
        return None
    try:
        tipo = coluna.type.python_type
    except NotImplementedError:
        return valor
    return CONVERSORES.get(tipo, lambda v: v)(valor)


def _linhas(entidade: type, itens: list[dict]) -> list:
    """Cada item de uma lista de objetos como linha da tabela ``entidade``."""
    colunas = inspect(entidade).columns
    linhas = []
    for item in itens:
        valores = {}
        for campo, valor in item.items():
            if campo not in colunas:
                raise CampoSemColuna(f'{entidade.__name__}.{campo}')
            valores[campo] = valor_da_coluna(colunas[campo], valor)
        linhas.append(entidade(**valores))
    return linhas


def para_endereco(endereco: dict | None) -> entidades.Endereco | None:
    """O endereço como entidade, ou ``None`` se nenhum campo veio."""
    if not endereco or all(valor is None for valor in endereco.values()):
        return None
    return entidades.Endereco(**endereco)


def para_geometria(wkt: str | None) -> WKTElement | None:
    return WKTElement(wkt, srid=SRID) if wkt else None


def para_auto(sigla_tipo: str, dados: dict) -> entidades.AutoInfracao:
    """O auto (``model_dump`` do esquema da sigla) como entidade do subtipo."""
    entidade = entidades.ENTIDADE_POR_SIGLA[sigla_tipo]
    mapeamento = inspect(entidade)
    colunas = mapeamento.columns
    relacoes = mapeamento.relationships
    valores = {}
    for campo, valor in dados.items():
        if campo in CAMPOS_ANINHADOS:
            continue
        if campo in relacoes:
            # lista de objetos do subtipo (ex.: bem_apreendido): uma linha por item
            valores[campo] = _linhas(relacoes[campo].mapper.class_, valor or [])
            continue
        if campo not in colunas:
            raise CampoSemColuna(f'{entidade.__name__}.{campo}')
        valores[campo] = valor_da_coluna(colunas[campo], valor)

    autuado = dados.get('autuado')
    return entidade(
        **valores,
        autuado_nome=autuado['nome'] if autuado else None,
        endereco_autuado=para_endereco(autuado.get('endereco')) if autuado else None,
        local_infracao=para_endereco(dados.get('local_infracao')),
        coordenada=_linhas(entidades.CoordenadaExtraida, dados.get('coordenada', [])),
        pontos=para_geometria(dados.get('pontos')),
        poligonos=para_geometria(dados.get('poligonos')),
    )


def para_extracao(
    processo_id: str,
    sigla_tipo: str,
    resultado: ResultadoExtracao,
    texto_md5: str,
) -> entidades.Extracao:
    """O resultado de ``extrair_auto`` como ``Extracao``, com o auto e as filhas."""
    return entidades.Extracao(
        processo_id=processo_id,
        sigla_tipo=sigla_tipo,
        modelo=resultado.modelo,
        texto_md5=texto_md5,
        resposta=resultado.auto.model_dump(mode='json'),
        campos_regex=resultado.campos_regex,
        campos_llm=resultado.campos_llm,
        erro_llm=resultado.erro_llm,
        alertas=resultado.alertas,
        auto=para_auto(sigla_tipo, resultado.auto.model_dump()),
    )
