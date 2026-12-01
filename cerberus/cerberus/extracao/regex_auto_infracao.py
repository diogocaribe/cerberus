"""Extração pela regex dos campos que o ``texto_auto_infracao`` escreve de forma mecânica.

Os textos do CERBERUS seguem um modelo de redação ("Aos 11 (onze) dias do mês de agosto de
2023, o INEMA ... aplica ... a penalidade de MULTA no valor de R$ 5.000,00 ... A infração
foi constatada no dia ... às ..."), então parte dos campos sai por regex, sem o LLM. Cada
leitor devolve o valor já no formato do esquema Pydantic ou ``None`` quando não acha com
segurança: um ``None`` aqui não quer dizer que o campo falta no texto, e sim que o campo
vai para o modelo de linguagem (``extracao.auto_infracao``).

Só entram aqui os campos em que a regex acerta (medido na série inteira, ver
``CAMPOS_POR_REGEX``). Campos que a regex lê mal ficam com o LLM.
"""

import re
from collections.abc import Callable
from datetime import date

from cerberus.extracao.normalizacao import (
    normalizar_sistema_referencia,
    normalizar_texto,
)

MESES = {
    'janeiro': 1, 'fevereiro': 2, 'marco': 3, 'março': 3, 'abril': 4, 'maio': 5,
    'junho': 6, 'julho': 7, 'agosto': 8, 'setembro': 9, 'outubro': 10,
    'novembro': 11, 'dezembro': 12,
}  # fmt: skip

_UNIDADES = {
    'um': 1, 'hum': 1, 'primeiro': 1, 'segundo': 2, 'dois': 2, 'tres': 3, 'três': 3,
    'quatro': 4,
    'cinco': 5, 'seis': 6, 'sete': 7, 'oito': 8, 'nove': 9,
}  # fmt: skip
_DEZENAS = {
    'dez': 10, 'onze': 11, 'doze': 12, 'treze': 13, 'quatorze': 14, 'catorze': 14,
    'quinze': 15, 'dezesseis': 16, 'dezeseis': 16, 'dezessete': 17, 'dezesete': 17,
    'dezoito': 18, 'dezenove': 19,
}  # fmt: skip
DIAS_POR_EXTENSO = (
    _UNIDADES
    | _DEZENAS
    | {'vinte': 20, 'trinta': 30}
    | {f'vinte e {nome}': 20 + valor for nome, valor in _UNIDADES.items()}
    | {'trinta e um': 31, 'trinta e hum': 31}
)


def _alternativas(nomes) -> str:
    """Alternância de regex, das formas mais longas para as curtas."""
    return '|'.join(
        re.escape(nome).replace(r'\ ', r'\s+')
        for nome in sorted(nomes, key=len, reverse=True)
    )


DIA = rf'(?P<dia>\d{{1,2}}|{_alternativas(DIAS_POR_EXTENSO)})(?:\s*[º°ª])?'
MES = rf'(?P<mes>{_alternativas(MESES)})'
# "2023", "dois mil e quinze", "dois mil e vinte e dois (2022)"; "20021" (erro de
# digitação) não vira 2002.
ANO = (
    r'(?:(?P<ano>\d{4})(?!\d)|dois\s+mil'
    rf'(?:\s+e\s+(?P<ano_ext>{_alternativas(DIAS_POR_EXTENSO)}))?'
    r'(?:\s*\(\d{4}\))?)'
)
# "11 (onze) dias do mês de agosto de 2023", "vinte e nove dias do mês de dezembro de
# 2006", "16 de julho de 2009", "19 dias do mês de novembrodo ano de 2021",
# "01(primeiro) dia de mês de setembro de 1994", "6º dias do mês de novembro de 2026",
# "dias do mês novembro de de 2026"
DATA_POR_EXTENSO = (
    DIA
    + r'\s*(?:\([^)]{0,25}\))?\s*(?:dias?\s*)?(?:d[oe]\s+m[eê]s\s*)?(?:de\s+)*'
    + MES
    + r'\s*(?:d[oe]\s+ano\s*)?(?:de\s+)*'
    + ANO
)
# "09/11/2016", "06.12.18", "27/05/215" (o ano de três dígitos fica de fora: é erro de
# digitação que só o LLM corrige)
DATA_NUMERICA = (
    r'(?P<dn>\d{1,2})\s*[/.-]\s*(?P<mn>\d{1,2})\s*[/.-]\s*(?P<an>\d{4}|\d{2})(?!\d)'
)
DATA = re.compile(rf'(?:{DATA_POR_EXTENSO}|{DATA_NUMERICA})', re.IGNORECASE)

# A lavratura é a data que abre o texto: "Aos ...", "Ao 01 (primeiro) de ...".
ABERTURA = re.compile(r'^\W{0,5}Aos?\s+(?:dia\s+)?', re.IGNORECASE)


def _data(achado: re.Match) -> str | None:
    """A data do achado de ``DATA`` em ``AAAA-MM-DD``, ou ``None`` se não existir."""
    if achado.group('dn'):
        dia, mes, ano = (
            int(achado.group('dn')),
            int(achado.group('mn')),
            achado.group('an'),
        )
        ano = int(ano) + (
            2000 if len(ano) == 2 and int(ano) < 50 else 1900 if len(ano) == 2 else 0
        )
    else:
        dia_texto = re.sub(r'\s+', ' ', achado.group('dia').lower())
        dia = int(dia_texto) if dia_texto.isdigit() else DIAS_POR_EXTENSO[dia_texto]
        mes = MESES[achado.group('mes').lower()]
        if achado.group('ano'):
            ano = int(achado.group('ano'))
        else:
            ano_ext = re.sub(r'\s+', ' ', (achado.group('ano_ext') or '').lower())
            ano = 2000 + DIAS_POR_EXTENSO.get(ano_ext, 0)
    if not 1980 <= ano <= 2100:
        return None
    try:
        return date(ano, mes, dia).isoformat()
    except ValueError:
        return None


def dt_lavratura(texto: str) -> str | None:
    """Data que abre o auto ("Aos 11 (onze) dias do mês de agosto de 2023")."""
    abertura = ABERTURA.match(texto)
    if abertura is None:
        return None
    achado = DATA.match(texto, abertura.end())
    return _data(achado) if achado else None


# Órgão que aplica a penalidade: o primeiro citado antes de "aplica"/"homologou". O
# nome do INEMA aparece de muitas formas ("Instituto do Meio Ambiente – INEMA",
# "Instituto de Meio Ambiente de Recursos Hídricos", "Instituto de Meio Ambiente da
# Bahia - INEMA"): "Instituto ... Meio Ambiente" só é o IMA se não vier a sigla INEMA
# nem "Recursos Hídricos".
INSTITUTO = re.compile(
    r'\bIMA\b|\bINEMA\b|Instituto\s+(?:Estadual\s+)?d[eo]\s+Meio\s+Ambiente',
    re.IGNORECASE,
)
CEPRAM = re.compile(
    r'\bCEPRAM\b|Conselho\s+Estadual\s+de\s+Meio\s+Ambient', re.IGNORECASE
)
CRA = re.compile(r'\bCRA\b|Centro\s+de\s+Recursos\s+Ambientais', re.IGNORECASE)
E_O_INEMA = re.compile(r'\bINEMA\b|Recursos?\s+H[ií]dric', re.IGNORECASE)
VERBO_DA_PENALIDADE = re.compile(r'\baplic|\bhomolog|\bautua\b', re.IGNORECASE)
JANELA_DO_ORGAO = 300


def orgao_autuante(texto: str) -> str | None:
    """O órgão citado primeiro no trecho antes do verbo da penalidade."""
    verbo = VERBO_DA_PENALIDADE.search(texto, 0, JANELA_DO_ORGAO)
    if verbo is None:
        return None
    abertura = texto[: verbo.start()]
    achados = [
        (achado.start(), orgao)
        for orgao, padrao in (
            ('CEPRAM', CEPRAM),
            ('CRA', CRA),
            ('instituto', INSTITUTO),
        )
        if (achado := padrao.search(abertura))
    ]
    if not achados:
        return None
    orgao = min(achados)[1]
    if orgao == 'instituto':
        return 'INEMA' if E_O_INEMA.search(abertura) else 'IMA'
    return orgao


SISTEMA_REFERENCIA = re.compile(
    r'SIRGAS(?:\s*-?\s*2000?)?|SAD\s*-?\s*69|WGS\s*-?\s*84|C[óo]rrego\s+Alegre',
    re.IGNORECASE,
)


def sistema_referencia_espacial(texto: str) -> str | None:
    """Datum citado no texto; ``None`` se citar dois diferentes."""
    sistemas = {
        normalizar_sistema_referencia(a.group())
        for a in SISTEMA_REFERENCIA.finditer(texto)
    }
    return sistemas.pop() if len(sistemas) == 1 else None


GRAVIDADE = re.compile(
    r'(?:classificad[ao]s?\s+(?:como\s+)?|natureza\s+|do\s+tipo\s+'
    r'|considerad[ao]\s+(?:como\s+)?)'
    r'(?P<gravidade>leve|grav[ií]ssima|grave)\b',
    re.IGNORECASE,
)


def gravidade(texto: str) -> str | None:
    """Gravidade que o texto classifica ("classificada como GRAVE", "natureza grave")."""
    valores = {
        achado.group('gravidade').lower().replace('í', 'i')
        for achado in GRAVIDADE.finditer(texto)
    }
    return valores.pop() if len(valores) == 1 else None


LACRE = re.compile(
    r'lacres?\s+(?:de\s+)?(?:n[º°o]\.?\s*)?(?P<nros>\d{4,}(?:\s*(?:,|e)\s*\d{4,})*)',
    re.IGNORECASE,
)


def nro_lacre(texto: str) -> list[str] | None:
    """Números de lacre citados; ``None`` (e não lista vazia) se não houver."""
    numeros = []
    for achado in LACRE.finditer(texto):
        for numero in re.findall(r'\d{4,}', achado.group('nros')):
            if numero not in numeros:
                numeros.append(numero)
    return numeros or None


NOTIFICACAO = re.compile(
    r'(?P<ano>\d{4})\s*[-.]?\s*(?P<seq>\d{6})\s*/\s*TEC\s*/\s*NOT\s*-?\s*(?P<nro>\d{4})',
    re.IGNORECASE,
)


def nro_notificacao(texto: str) -> str | None:
    """Número da notificação citada (``2018-003698/TEC/NOT-1040``); ``None`` se 0 ou
    se o texto cita mais de uma."""
    numeros = {
        f'{a.group("ano")}-{a.group("seq")}/TEC/NOT-{a.group("nro")}'
        for a in NOTIFICACAO.finditer(texto)
    }
    return numeros.pop() if len(numeros) == 1 else None


def _modalidade(padrao: re.Pattern, definitiva: str, temporaria: str, texto: str):
    valores = {
        definitiva
        if achado.group('modalidade').lower().startswith('defin')
        else temporaria
        for achado in padrao.finditer(texto)
    }
    return valores.pop() if len(valores) == 1 else None


MODALIDADE_INTERDICAO = re.compile(
    r'interdi[çc][ãa]o\s+(?P<modalidade>tempor|termpor|defin)', re.IGNORECASE
)
MODALIDADE_EMBARGO = re.compile(
    r'embarg(?:o|ad[ao])\s+(?P<modalidade>tempor|defin)', re.IGNORECASE
)


def modalidade_interdicao(texto: str) -> str | None:
    return _modalidade(MODALIDADE_INTERDICAO, 'definitiva', 'temporaria', texto)


def modalidade_embargo(texto: str) -> str | None:
    return _modalidade(MODALIDADE_EMBARGO, 'definitivo', 'temporario', texto)


# Milhar com ponto, vírgula ou espaço ("5.000,00", "4 010,71", "30,000,00", "16. 000,00")
# ou sem separador ("5000,00"); o decimal é a vírgula final com um ou dois dígitos.
VALOR_EM_REAIS = (
    r'\d{1,3}(?:(?:\.\s?|,|\s)\d{3})+(?:,\d{1,2})?(?!\d)|\d+(?:,\d{1,2})?(?!\d)'
)
# Ponto seguido de maiúscula, fora de abreviação ("Sr. Clóvis", "Ltda. Rua").
FIM_DE_FRASE = (
    r'(?<!\bSr)(?<!\bSra)(?<!\bDr)(?<!\bDra)(?<!\bLtda)(?<!\bLTDA)\.\s+(?-i:[A-ZÀ-Ú])'
)
# O primeiro R$ na frase que aplica a multa: "penalidade de MULTA no valor de R$
# 5.000,00", "MULTA a empresa IMPACTO- Ind. de Pedras..., no valor de R$ 10.000,00",
# "aplica a penalidade no valor de R$ 1.500,00", "1.500 UPF's/BA, equivalente nesta data
# a R$53.805,00", "R$ R$ 3.000,00", "R$: 9.000,00". Cruzeiro ("Cr$ 672.075.000") não é
# real: o valor fica de fora.
VALOR_MULTA = re.compile(
    r'(?:\bmulta|\bpenalidade|\baplica|\bhomolog)\w*\b'
    rf'(?:(?!{FIM_DE_FRASE})[^$]){{0,250}}?'
    r'(?<!C)R\s*\$\s*(?:R\s*\$\s*)?:?\s*(?P<valor>' + VALOR_EM_REAIS + ')',
    re.IGNORECASE,
)


def valor_em_reais(valor: str) -> float:
    """Número de um valor escrito com ``VALOR_EM_REAIS`` ("30,000,00" -> 30000.0)."""
    inteiro, centavos = re.fullmatch(r'(.*?)(?:,(\d{1,2}))?', valor).groups()
    digitos = re.sub(r'\D', '', inteiro)
    return float(f'{digitos}.{centavos or 0}')


def valor_multa(texto: str) -> float | None:
    """Valor da multa aplicada (só no AIMU)."""
    achado = VALOR_MULTA.search(texto)
    return valor_em_reais(achado.group('valor')) if achado else None


# Constatação: a data e a hora depois de "constatada"/"constatação". Quando o texto cita
# mais de uma constatação com datas diferentes ("A infração original foi constatada em
# 09/05/2008 ... A presente infração foi constatada ... em 08/07/2013"; inspeção x
# análise na sede), escolher é interpretação: data e hora ficam para o LLM.
CONSTATACAO = re.compile(r'constata(?:d[ao]s?|[çc][ãa]o)', re.IGNORECASE)
# "A infração foi constatada", "A infração ambiental de natureza grave foi constatada":
# preferida a outro "constatado" anterior ("por ter sido constatado, mediante...").
CONSTATACAO_DA_INFRACAO = re.compile(
    r'infra[çc][ãa]o[^.;]{0,80}?constata(?:d[ao]s?|[çc][ãa]o)', re.IGNORECASE
)
JANELA_DA_CONSTATACAO = 250
# "às 14:40", "às 15h:21min", "por volta das 06:30hs", "às 08 horas e 40 minutos",
# "das 10:57 às 12:45 h" (fica o início), "Data/hora: 30/10/2018, às 10h45min"
HORA = re.compile(
    r'(?:\b[àaá]s|\bdas|por\s+volta\s+d[ae]s?|\bhora\s*:)\s*(?P<hora>\d{1,2})\s*'
    r'(?:h(?:oras?|rs?|s)?|:)\s*(?:e\s+)?:?\s*(?P<minuto>\d{2})?(?!\d)',
    re.IGNORECASE,
)


def _janela(texto: str, achado: re.Match) -> tuple[int, int]:
    return achado.end(), min(len(texto), achado.end() + JANELA_DA_CONSTATACAO)


def _janela_da_constatacao(texto: str) -> tuple[int, int] | None:
    """Trecho depois da constatação, ou ``None`` sem constatação ou com datas que
    discordam."""
    datas = set()
    for achado in CONSTATACAO.finditer(texto):
        if data := DATA.search(texto, *_janela(texto, achado)):
            datas.add(_data(data))
    if len(datas - {None}) > 1:
        return None
    achado = CONSTATACAO_DA_INFRACAO.search(texto) or CONSTATACAO.search(texto)
    return _janela(texto, achado) if achado else None


def dt_constatacao(texto: str) -> str | None:
    janela = _janela_da_constatacao(texto)
    if janela is None:
        return None
    achado = DATA.search(texto, *janela)
    return _data(achado) if achado else None


def hr_constatacao(texto: str) -> str | None:
    janela = _janela_da_constatacao(texto)
    if janela is None:
        return None
    achado = HORA.search(texto, *janela)
    if achado is None:
        return None
    hora, minuto = int(achado.group('hora')), int(achado.group('minuto') or 0)
    return f'{hora:02d}:{minuto:02d}' if hora <= 23 and minuto <= 59 else None


Leitor = Callable[[str], object]

# Campos lidos pela regex em qualquer auto.
CAMPOS_COMUNS: dict[str, Leitor] = {
    'orgao_autuante': orgao_autuante,
    'dt_lavratura': dt_lavratura,
    'dt_constatacao': dt_constatacao,
    'hr_constatacao': hr_constatacao,
    'sistema_referencia_espacial': sistema_referencia_espacial,
    'gravidade': gravidade,
    'nro_lacre': nro_lacre,
}
# Campos próprios de cada subtipo lidos pela regex.
CAMPOS_DO_SUBTIPO: dict[str, dict[str, Leitor]] = {
    'AIIN': {'modalidade': modalidade_interdicao},
    'AIEM': {'modalidade': modalidade_embargo},
    'AIAD': {'nro_notificacao': nro_notificacao},
    'AIMU': {'nro_notificacao': nro_notificacao, 'valor_multa': valor_multa},
}


def extrair_pela_regex(texto: str | None, sigla_tipo: str) -> dict:
    """Os campos que a regex leu no texto, ``{campo: valor}``, só os achados."""
    normalizado = normalizar_texto(texto)
    leitores = CAMPOS_COMUNS | CAMPOS_DO_SUBTIPO.get(sigla_tipo.strip().upper(), {})
    campos = {}
    for campo, leitor in leitores.items():
        valor = leitor(normalizado)
        if valor is not None:
            campos[campo] = valor
    return campos
