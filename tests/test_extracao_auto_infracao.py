import re

import pytest

from cerberus.extracao.modelo_auto_infracao import (
    ESQUEMA_POR_SIGLA,
    AutoAdvertencia,
    AutoInterdicao,
    AutoMulta,
    esquema_do_auto,
    texto_extraivel,
)
from cerberus.extracao.modelo_auto_infracao import ParCoordenada

CAMPOS_DO_DOE = {
    'nro_processo', 'natureza', 'resultado_recurso', 'nro_ato_decisorio',
    'dt_homologacao', 'percentual_desconto',
}


def _auto(**campos):
    """Saída mínima do modelo para o auto comum."""
    base = dict(
        orgao_autuante='INEMA', dt_lavratura=None, conduta=None, local_infracao=None,
        dt_constatacao=None, hr_constatacao=None, coordenada=[],
        sistema_referencia_espacial=None, area_hectare=None, gravidade=None,
        nro_lacre=[], especie_citada=[], autuado=None,
    )
    return base | campos


def _par(latitude, longitude, tipo='ponto', fuso_utm=None, area=None):
    return dict(
        latitude=latitude, longitude=longitude, fuso_utm=fuso_utm, tipo=tipo, area=area
    )


def _interdicao(**campos):
    return AutoInterdicao(
        **_auto(**campos), modalidade=None, atividade_interditada=None,
        excecao_interdicao=None, condicao=None,
    )


def _lon_lat(wkt):
    """Pares (lon, lat) de um WKT, na ordem."""
    return [
        tuple(map(float, par.split()))
        for par in re.findall(r'-?\d+\.?\d* -?\d+\.?\d*', wkt)
    ]


@pytest.mark.parametrize('esquema', ESQUEMA_POR_SIGLA.values())
def test_esquema_sem_campos_do_doe(esquema):
    propriedades = set(esquema.model_json_schema()['properties'])
    assert not propriedades & CAMPOS_DO_DOE
    assert {'dt_lavratura', 'orgao_autuante', 'autuado'} <= propriedades


@pytest.mark.parametrize('esquema', ESQUEMA_POR_SIGLA.values())
def test_esquema_de_entrada_nao_tem_campos_calculados(esquema):
    entrada = esquema.model_json_schema(mode='validation')['properties']
    assert 'pontos' not in entrada and 'poligonos' not in entrada


def test_esquema_do_auto():
    assert esquema_do_auto('AIIN') is AutoInterdicao
    assert esquema_do_auto(' aimu ') is AutoMulta
    with pytest.raises(ValueError):
        esquema_do_auto('NOT')


@pytest.mark.parametrize(
    'texto, esperado',
    [
        ('TESTE', False),
        ('Auto de Infração Nº 160/00 (Multa)', False),
        (None, False),
        ('Aos 30/04/2026 o Instituto do Meio Ambiente e Recursos Hídricos- Inema, '
         'aplica a penalidade de Interdição Temporária por exercer garimpo.', True),
        ('A Prefeitura Municipal de Rio do Pires está operando um lixão a ceu aberto '
         'sem a devida licença do orgão competente', True),
    ],
)
def test_texto_extraivel(texto, esperado):
    assert texto_extraivel(texto) is esperado


@pytest.mark.parametrize('nome', [
    'supra identificado', 'Supracitado', '', 'o autuado', 'null', 'None',
    'pessoa acima identificada', 'responsável identificado', 'a autuada',
])
def test_autuado_sem_nome_vira_null(nome):
    pessoa = dict(nome=nome, endereco=None)
    assert AutoMulta(**_auto(autuado=pessoa), valor_multa=None, tipo_multa=None,
                     reincidente=False, nro_notificacao=None).autuado is None


def test_autuado_com_nome():
    pessoa = dict(nome='Fulano de Tal', endereco=None)
    auto = AutoInterdicao(**_auto(autuado=pessoa), modalidade='temporaria',
                          atividade_interditada=None, excecao_interdicao=None,
                          condicao=None)
    assert auto.autuado.nome == 'Fulano de Tal'


def test_datas_e_valor():
    auto = AutoMulta(
        **_auto(dt_lavratura='03/02/2026', dt_constatacao='2025-11-18',
                hr_constatacao='16:50h'),
        valor_multa='R$ 10.000,00', tipo_multa='simples', reincidente=False,
        nro_notificacao=None,
    )
    assert auto.dt_lavratura == '2026-02-03'
    assert auto.dt_constatacao == '2025-11-18'
    assert auto.hr_constatacao == '16:50'
    assert auto.valor_multa == 10000.0


def test_exigencias_com_prazo():
    auto = AutoAdvertencia(
        **_auto(),
        exigencia=[
            dict(descricao='cercar a área', prazo_dias=10),
            dict(descricao='apresentar Plano de Gerenciamento', prazo_dias=60),
        ],
        nro_notificacao=None,
    )
    assert [e.prazo_dias for e in auto.exigencia] == [10, 60]


def test_ponto_em_sirgas():
    auto = AutoInterdicao(
        **_auto(coordenada=[_par('S-12,76871°', 'W-40,33075°')]),
        modalidade=None, atividade_interditada=None, excecao_interdicao=None,
        condicao=None,
    )
    assert auto.pontos == 'MULTIPOINT((-40.33075 -12.76871))'
    assert auto.poligonos is None


def test_ponto_em_sad69_convertido_para_sirgas():
    auto = AutoInterdicao(
        **_auto(coordenada=[_par('S= 12,51508º', 'W= 39,18550º')],
                sistema_referencia_espacial='SAD 69'),
        modalidade=None, atividade_interditada=None, excecao_interdicao=None,
        condicao=None,
    )
    [(lon, lat)] = _lon_lat(auto.pontos)
    assert (lon, lat) != (-39.1855, -12.51508)
    assert lon == pytest.approx(-39.1855, abs=1e-3)
    assert lat == pytest.approx(-12.51508, abs=1e-3)


def test_ponto_utm_com_fuso():
    auto = AutoInterdicao(
        **_auto(coordenada=[_par('UTM 8559187', 'S 24 L 0301705', fuso_utm='24L')]),
        modalidade=None, atividade_interditada=None, excecao_interdicao=None,
        condicao=None,
    )
    [(lon, lat)] = _lon_lat(auto.pontos)
    assert -41.0 < lon < -40.5 and -13.2 < lat < -12.9


@pytest.mark.parametrize(
    'latitude, longitude, esperado',
    [
        ('S 0953074°', 'W 04048465°', (-40.48465, -9.53074)),   # decimal perdido
        ('Latitude 12,11972 S', 'Longitude 45,04902 W', (-45.04902, -12.11972)),
        ('8559187', '0404846', None),   # UTM não vira grau sem o símbolo de grau
    ],
)
def test_lon_lat(latitude, longitude, esperado):
    assert ParCoordenada(**_par(latitude, longitude)).lon_lat() == esperado


# ÁREA 1 e ÁREA 2 de um auto de interdição do CERBERUS (fornos de carvão)
AREA_1 = [('11.86948º', '41.24678º'), ('11.87001º', '41.24692º'),
          ('11.87053º', '41.24597º'), ('11.87008º', '41.24555º')]
AREA_2 = [('11.86915º', '41.24725º'), ('11.86913º', '41.24731º'),
          ('11.86962º', '41.24757º'), ('11.86964º', '41.24745º')]


def test_duas_areas_viram_dois_poligonos():
    auto = _interdicao(coordenada=(
        [_par(la, lo, 'vertice', area=1) for la, lo in AREA_1]
        + [_par(la, lo, 'vertice', area=2) for la, lo in AREA_2]
    ))
    assert auto.poligonos.startswith('MULTIPOLYGON(((')
    assert auto.poligonos.count('((') == 2
    pares = _lon_lat(auto.poligonos)
    assert len(pares) == 10  # 4 + 4 vértices, cada anel fechado
    assert pares[0] == pares[4] == (-41.24678, -11.86948)
    assert pares[5] == pares[9] == (-41.24725, -11.86915)
    assert auto.pontos is None


def test_vertice_sem_area_fica_na_area_anterior():
    coordenada = [_par(la, lo, 'vertice', area=None) for la, lo in AREA_1]
    coordenada += [_par(*AREA_2[0], 'vertice', area=2)]
    coordenada += [_par(la, lo, 'vertice', area=None) for la, lo in AREA_2[1:]]
    auto = _interdicao(coordenada=coordenada)
    assert auto.poligonos.count('((') == 2


def test_area_que_nao_fecha_vira_pontos():
    auto = _interdicao(coordenada=(
        [_par(la, lo, 'vertice', area=1) for la, lo in AREA_1]
        + [_par(la, lo, 'vertice', area=2) for la, lo in AREA_2[:2]]
        + [_par('S 15.71183°', 'W 41.09482°'), _par('S 15.71438°', 'W 41.08760°')]
    ))
    assert auto.poligonos.count('((') == 1
    assert _lon_lat(auto.pontos) == [
        (-41.09482, -15.71183), (-41.0876, -15.71438),
        (-41.24725, -11.86915), (-41.24731, -11.86913),
    ]


def test_area_com_vertice_que_nao_converte_nao_vira_poligono():
    vertices = [_par(la, lo, 'vertice', area=1) for la, lo in AREA_1]
    vertices[2] = _par('-24,51273', '-84,95688', 'vertice', area=1)  # fora da Bahia
    auto = _interdicao(coordenada=vertices)
    assert auto.poligonos is None
    assert len(_lon_lat(auto.pontos)) == 3


UTM_SANTA_RITA = [('8783301,24', '519525,24'), ('8783281,01', '519503,09'),
                  ('8783238,87', '519508,58'), ('8783191,01', '519440,77')]


def test_poligonal_utm_com_fuso():
    auto = _interdicao(
        coordenada=[_par(y, x, 'vertice', '23', area=1) for y, x in UTM_SANTA_RITA],
        sistema_referencia_espacial='SIRGAS 2000',
    )
    pares = _lon_lat(auto.poligonos)
    assert len(pares) == 5
    assert all(-45 < lon < -44 and -11.2 < lat < -10.9 for lon, lat in pares)


def test_poligonal_utm_sem_fuso_e_ambigua_nao_converte():
    # cai na Bahia nos fusos 23 e 24 e não há par em graus para desempatar
    auto = _interdicao(
        coordenada=[_par(y, x, 'vertice', area=1) for y, x in UTM_SANTA_RITA]
    )
    assert auto.poligonos is None and auto.pontos is None


def test_area_negativa_ou_zero_vira_null():
    assert ParCoordenada(**_par('S 11.8°', 'W 41.2°', 'vertice', area=0)).area is None
