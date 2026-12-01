"""Regex dos campos mecânicos e junção regex + LLM. Trechos tirados dos textos reais."""

from datetime import date

import pytest

from cerberus.extracao import regex_auto_infracao as rx
from cerberus.extracao.auto_infracao import (
    MODELO_SO_REGEX,
    esquema_parcial,
    extrair_auto,
)
from cerberus.extracao.modelo_auto_infracao import ESQUEMA_POR_SIGLA, AutoMulta

AIMU = (
    'Aos 19 (dezenove) dias do mês de maio de 2023, o Instituto de Meio Ambiente e '
    'Recursos Hídricos - INEMA, através de sua Diretoria Técnica, aplica a penalidade de '
    'Multa no valor de R$ 1.000,00 (Hum mil reais) por não atender as medidas '
    'solicitadas à Notificação Nº 2022-000001/TEC/NOT-0001, referentes a Barragem Lagoa '
    'dos Remédios, localizada na Fazenda Cinco Marias, Zona Rural do município de Morro '
    'do Chapéu, no entorno das coordenadas geográficas Lat. S 11,35319º e Long. W '
    '41,04647º. A infração, de natureza formal e classificada como leve, foi constatada '
    'no dia 23/06/2020, às 11:30 hs.'
)


@pytest.mark.parametrize(
    'texto, esperado',
    [
        ('Aos 11 (onze) dias do mês de agosto de 2023, o INEMA', '2023-08-11'),
        ('Aos 09/11/2016, o INSTITUTO', '2016-11-09'),
        ('Aos vinte e nove dias do mês de dezembro de 2006, o CRA', '2006-12-29'),
        ('Ao 01 (primeiro) de outubro de 2015, o Instituto', '2015-10-01'),
        ('Aos 17 dias de julho de 2002, o CRA', '2002-07-17'),
        ('Aos 19 dias do mês de novembrodo ano de 2021, o', '2021-11-19'),
        ('Ao 6º dias do mês de novembro de 2026, o Instituto', '2026-11-06'),
        ('Aos 29(vinte e três) dias do mês novembro de de 2026, às', '2026-11-29'),
        ('Ao segundo dia do mês de fevereiro do ano 2016, o', '2016-02-02'),
        (
            'Aos trinta e um dias do mês de março do ano de dois mil e quinze, o',
            '2015-03-31',
        ),
        (
            'Aos dezesseis (16) dias do mês de novembro do ano de dois mil e vinte e '
            'dois (2022), o',
            '2022-11-16',
        ),
        # erro de digitação no ano: fica para o LLM
        ('Aos 09 (nove) dias do mês de setembro de 20021, o Instituto', None),
        # texto que não abre com a data
        ('O INSTITUTO DO MEIO AMBIENTE E RECURSOS HÍDRICOS (INEMA) aplica', None),
    ],
)
def test_dt_lavratura(texto, esperado):
    assert rx.dt_lavratura(texto) == esperado


@pytest.mark.parametrize(
    'abertura, esperado',
    [
        (
            'o Centro de Recursos Ambientais (CRA), através de seu técnico, aplica',
            'CRA',
        ),
        (
            'o Instituto do Meio Ambiente (IMA), através de técnico credenciado, aplica',
            'IMA',
        ),
        (
            'o Instituto do Meio Ambiente – INEMA, através do seu técnico, aplica',
            'INEMA',
        ),
        ('o Instituto de Meio Ambiente da Bahia - INEMA, aplica', 'INEMA'),
        ('o Instituto de Meio Ambiente de Recursos Hídricos, através, aplica', 'INEMA'),
        (
            'o CEPRAM - Conselho Estadual de Meio Ambiental, através da Diretoria de '
            'Controle Ambiental do CRA, aplica',
            'CEPRAM',
        ),
        ('o Instituto de Meio Ambiente e Recursos Hídricos - INEMA autua a', 'INEMA'),
        ('texto sem o verbo da penalidade no começo', None),
    ],
)
def test_orgao_autuante(abertura, esperado):
    assert rx.orgao_autuante(f'Aos 03 dias do mês de abril de 2008, {abertura}') == (
        esperado
    )


@pytest.mark.parametrize(
    'trecho, esperado',
    [
        ('penalidade de Multa no valor de R$ 1.000,00 (Hum mil reais)', 1000.0),
        ('aplica à empresa X, no valor de R$5.000,00 (cinco mil reais)', 5000.0),
        ('MULTA no valor de R$4 010,71 (quatro mil e dez reais)', 4010.71),
        ('Multa, no valor de R$30,000,00 (trinta mil reais)', 30000.0),
        ('Multa no valor de R$16. 000,00 (dezesseis mil reais)', 16000.0),
        ('multa no valor de R$ R$ 11.000,00 (onze mil)', 11000.0),
        ('MULTA no valor de R$: 9.000,00 (Nove Mil Reais)', 9000.0),
        (
            'MULTA a empresa IMPACTO- Ind. de Pedras Ltda, no valor de R$ 10.000,00',
            10000.0,
        ),
        ('Multa, ao Sr. Clóvis Carneiro Silva, no valor de R$ 2.000,00', 2000.0),
        ('Multa à OAKMONT MINERAÇÃO LTDA. no valor de R$ 50.000,00', 50000.0),
        ('multa no valor de Cr$ 672.075.000,00 (seiscentos)', None),
        ('penalidade de MULTA, pelo lançamento de efluentes. Valor: R$ 10,00', None),
    ],
)
def test_valor_multa(trecho, esperado):
    assert rx.valor_multa(trecho) == esperado


@pytest.mark.parametrize(
    'trecho, data, hora',
    [
        (
            'A infração foi constatada no dia 23/10/2006 às 14:40 horas',
            '2006-10-23',
            '14:40',
        ),
        (
            'A infração foi constatada em 03/09/2018, às 12h05min, mediante',
            '2018-09-03',
            '12:05',
        ),
        (
            'A infração foi constatada às 09h00min no dia 08 de fevereiro de 2013',
            '2013-02-08',
            '09:00',
        ),
        (
            'infração foi constatada mediante análise técnica, realizada às 08 horas e 40 '
            'minutos do dia 14 de março de 2012',
            '2012-03-14',
            '08:40',
        ),
        (
            'A infração foi constatada no dia 17 de março de 2023, das 10:57 às 12:45 h',
            '2023-03-17',
            '10:57',
        ),
        (
            'por ter sido constatado, mediante inspeção, que a empresa opera. A infração '
            'foi constatada no dia 07/02/19 às 09h00min',
            '2019-02-07',
            '09:00',
        ),
        # duas constatações com datas diferentes: escolher é interpretação (LLM)
        (
            'A infração original foi constatada no dia 09 de maio de 2008, no município. '
            'A presente infração foi constatada no dia 08 de julho de 2013.',
            None,
            None,
        ),
    ],
)
def test_constatacao(trecho, data, hora):
    assert rx.dt_constatacao(trecho) == data
    assert rx.hr_constatacao(trecho) == hora


def test_modalidade_e_gravidade():
    assert rx.modalidade_interdicao('penalidade de INTERDIÇÃO TEMPORÁRIA por') == (
        'temporaria'
    )
    assert rx.modalidade_embargo('penalidade de EMBARGO DEFINITIVO por') == 'definitivo'
    # as duas modalidades no texto: o LLM decide
    assert (
        rx.modalidade_interdicao(
            'Interdição Temporária ... sob pena de Interdição Definitiva'
        )
        is None
    )
    assert rx.gravidade('classificada como de natureza GRAVE, conforme') == 'grave'
    assert rx.gravidade('infração formal e material de natureza gravíssima') == (
        'gravissima'
    )
    assert rx.gravidade('afetando, de maneira grave, o meio ambiente') is None


def test_sistema_notificacao_lacre():
    assert rx.sistema_referencia_espacial('Lat 10,72980º S - datum SIRGAS.') == (
        'SIRGAS 2000'
    )
    assert rx.sistema_referencia_espacial('DATUM SAD 69 ... e SIRGAS 2000') is None
    assert rx.nro_notificacao('Notificação n° 2018-007953/TEC/NOT-2155.') == (
        '2018-007953/TEC/NOT-2155'
    )
    assert rx.nro_lacre('Lacre N° 0029770 e lacres 0029771, 0029772') == [
        '0029770',
        '0029771',
        '0029772',
    ]


def test_extrair_pela_regex_so_campos_do_subtipo():
    campos = rx.extrair_pela_regex(AIMU, 'AIMU')
    assert campos == {
        'orgao_autuante': 'INEMA',
        'dt_lavratura': '2023-05-19',
        'dt_constatacao': '2020-06-23',
        'hr_constatacao': '11:30',
        'gravidade': 'leve',
        'nro_notificacao': '2022-000001/TEC/NOT-0001',
        'valor_multa': 1000.0,
    }
    assert 'valor_multa' not in rx.extrair_pela_regex(AIMU, 'AIAD')


# ----------------------------------------------------------------- regex + LLM


def _resposta_vazia(esquema, **campos):
    valores = {}
    for nome, info in esquema.model_fields.items():
        anotacao = str(info.annotation)
        valores[nome] = (
            []
            if anotacao.startswith('list')
            else False
            if info.annotation is bool
            else None
        )
    return esquema.model_validate(valores | campos)


@pytest.mark.parametrize('esquema', ESQUEMA_POR_SIGLA.values())
def test_esquema_parcial_so_com_os_campos_pedidos(esquema):
    campos = frozenset({'conduta', 'coordenada', 'autuado'})
    parcial = esquema_parcial(esquema, campos)
    propriedades = parcial.model_json_schema()['properties']
    assert set(propriedades) == campos
    assert propriedades['conduta']['description'] == (
        esquema.model_fields['conduta'].description
    )


def test_llm_so_recebe_o_que_a_regex_nao_leu():
    pedidos = []

    def llm_falso(esquema, instrucoes, texto):
        pedidos.append(set(esquema.model_fields))
        return _resposta_vazia(
            esquema,
            conduta='não atender a notificação',
            reincidente=False,
            tipo_multa='simples',
            coordenada=[
                dict(
                    latitude='S 11,35319º',
                    longitude='W 41,04647º',
                    fuso_utm=None,
                    tipo='ponto',
                    area=None,
                )
            ],
        )

    resultado = extrair_auto(AIMU, 'AIMU', llm_falso, 'qwen3:14b')
    pela_regex = set(rx.extrair_pela_regex(AIMU, 'AIMU'))
    assert pedidos == [set(AutoMulta.model_fields) - pela_regex]
    assert resultado.modelo == 'regex+qwen3:14b'
    assert resultado.campos_regex == sorted(pela_regex)
    assert resultado.campos_llm == sorted(pedidos[0])
    auto = resultado.auto
    assert auto.valor_multa == 1000.0  # da regex
    assert auto.tipo_multa == 'simples'  # do LLM
    assert auto.pontos == 'MULTIPOINT((-41.04647 -11.35319))'


def test_sem_llm_ou_com_falha_fica_a_regex():
    so_regex = extrair_auto(AIMU, 'AIMU')
    assert so_regex.modelo == MODELO_SO_REGEX
    assert so_regex.auto.conduta is None and so_regex.auto.coordenada == []
    assert so_regex.auto.dt_lavratura == '2023-05-19'

    def llm_fora_do_ar(*_):
        raise ConnectionError('Ollama fora do ar')

    com_falha = extrair_auto(AIMU, 'AIMU', llm_fora_do_ar, 'qwen3:14b')
    assert com_falha.modelo == MODELO_SO_REGEX
    assert 'Ollama fora do ar' in com_falha.erro_llm
    assert com_falha.campos_llm == []


def test_alertas_e_texto_curto():
    resultado = extrair_auto(AIMU, 'AIMU', data_formacao=date(2013, 5, 19))
    assert resultado.alertas == ['lavratura_distante_da_formacao']
    assert extrair_auto('TESTE', 'AIMU') is None
