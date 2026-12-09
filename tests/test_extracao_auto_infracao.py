import math
import re

import pytest

from cerberus.extracao.auto_infracao import ALERTA_VERTICES_REORDENADOS, alertas
from cerberus.extracao.modelo_auto_infracao import (
    ESQUEMA_POR_SIGLA,
    AutoAdvertencia,
    AutoInterdicao,
    AutoMulta,
    esquema_do_auto,
    texto_extraivel,
)
from cerberus.extracao.centro_municipios_ba import CENTRO_MUNICIPIO
from cerberus.extracao.modelo_auto_infracao import ParCoordenada
from cerberus.extracao.modelo_comum import Endereco
from cerberus.extracao.utils_geo import (
    LIMITE_BAHIA,
    MUNICIPIOS_BA,
    VERTICES_PARA_TESTAR_TODAS_AS_ORDENS,
    anel_simples,
    fuso_pelo_municipio,
    ordenar_vertices,
)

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
        # decimal perdido, sem o símbolo de grau mas com o hemisfério
        ('S 1281335', 'W 03846008', (-38.46008, -12.81335)),
        ('S1281335', 'O 03846008', (-38.46008, -12.81335)),
        ('S 8559187', 'W 0404846', None),   # UTM válido com S/W não vira grau
        ('S.1492663', 'W. 04057146', (-40.57146, -14.92663)),
        ('S 12 32491', 'W 039 31219', (-39.31219, -12.32491)),
        # grau e minuto sem símbolo não viram grau decimal
        ('S13 23.471', 'W39 04.576', None),
        ('S 13 44 48.6', 'W 039 09 09.00', None),
        ('S 10 56`110"', 'W 41 03`453"', None),
        # crase como sinal de minuto, ponto solto após o grau, grau e minuto colados
        ('-14°27`29,5"', '-45°.15`17,9"', (-45.2549722, -14.4581944)),
        ('-14°26`45,1"', '-4516`15,7"', (-45.2710278, -14.4458611)),
        # grau e minuto num formato que não se lê não viram só o grau
        ('-14°27 29', '-45°18 17', None),
        ('S 12°53233', 'W 038°21866', None),   # 12,53233° ou 12°53,233'?
        # grau e minuto decimal
        ('S 12°55.060`', 'W 038°21.314`', (-38.3552333, -12.9176667)),
        ('11°05,186', '40°45,986', (-40.7664333, -11.0864333)),
        ('S 12°87.340`', 'W 038°75409`', None),   # minuto 87
        ('-12°36.36`01"', '041°30,11`05"', None),
        # símbolo de grau no lugar da vírgula
        ('13º.47863', '039º.25916', (-39.25916, -13.47863)),
        ('14.º 7705º', '39.º 2924º', (-39.2924, -14.7705)),
        ('S- 14º,45360', 'W 041º,52568', (-41.52568, -14.4536)),
        # símbolo de grau antes do número
        ('Sº 14, 9468', 'Wº 39, 1906', (-39.1906, -14.9468)),
        ('S°15,40458°', 'W 39,65300°', (-39.653, -15.40458)),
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


def _local(municipio):
    campos = dict.fromkeys(Endereco.model_fields)
    return campos | {'municipio': municipio}


def _poligonal_santa_rita(**campos):
    """A poligonal de Santa Rita de Cássia (fuso 23), sem fuso nem sistema no texto."""
    return _auto(
        coordenada=[_par(y, x, 'vertice', area=1) for y, x in UTM_SANTA_RITA], **campos
    )


def test_utm_sem_sistema_infere_pelo_municipio_do_texto():
    auto = AutoInterdicao.model_validate(
        _poligonal_santa_rita(local_infracao=_local('Santa Rita de Cássia'))
        | dict(modalidade=None, atividade_interditada=None, excecao_interdicao=None,
               condicao=None)
    )
    assert (auto.fuso_utm, auto.fuso_utm_origem) == (23, 'municipio_infracao')
    assert auto.sistema_referencia_espacial == 'SIRGAS 2000'
    assert auto.sistema_referencia_inferido
    pares = _lon_lat(auto.poligonos)
    assert all(-45 < lon < -44 and -11.2 < lat < -10.9 for lon, lat in pares)


def _interdicao_com_contexto(dados, municipio_cerberus):
    return AutoInterdicao.model_validate(
        dados | dict(modalidade=None, atividade_interditada=None,
                     excecao_interdicao=None, condicao=None),
        context={'municipio_cerberus': municipio_cerberus},
    )


def test_utm_sem_sistema_infere_pelo_municipio_do_cerberus():
    auto = _interdicao_com_contexto(_poligonal_santa_rita(), 'SANTA RITA DE CASSIA')
    assert (auto.fuso_utm, auto.fuso_utm_origem) == (23, 'municipio_cerberus')
    assert auto.sistema_referencia_inferido
    assert auto.poligonos is not None


def test_municipio_do_texto_longe_dos_pontos_cede_ao_do_cerberus():
    # Salvador fica a ~700 km dos pontos nos dois fusos: não resolve
    auto = _interdicao_com_contexto(
        _poligonal_santa_rita(local_infracao=_local('Salvador')), 'Santa Rita de Cássia'
    )
    assert auto.fuso_utm_origem == 'municipio_cerberus'


def test_municipio_longe_dos_pontos_nao_infere():
    auto = _interdicao_com_contexto(_poligonal_santa_rita(), 'Salvador')
    assert auto.fuso_utm is None and auto.fuso_utm_origem is None
    assert not auto.sistema_referencia_inferido
    assert auto.sistema_referencia_espacial is None
    assert auto.poligonos is None


def test_utm_com_fuso_e_sem_datum_tem_o_sistema_inferido():
    auto = _interdicao(coordenada=[_par('UTM 8559187', '0301705', fuso_utm='24L')])
    assert (auto.fuso_utm, auto.fuso_utm_origem) == (24, 'texto')
    assert auto.sistema_referencia_espacial == 'SIRGAS 2000'
    assert auto.sistema_referencia_inferido


def test_utm_com_datum_no_texto_nao_e_inferido():
    auto = _interdicao_com_contexto(
        _poligonal_santa_rita(sistema_referencia_espacial='SAD 69'),
        'Santa Rita de Cássia',
    )
    assert auto.sistema_referencia_espacial == 'SAD 69'
    assert not auto.sistema_referencia_inferido
    assert auto.fuso_utm == 23


def test_so_graus_nao_tem_fuso_nem_sistema_inferido():
    auto = _interdicao(coordenada=[_par('S-12,76871°', 'W-40,33075°')])
    assert auto.fuso_utm is None and not auto.sistema_referencia_inferido
    assert auto.sistema_referencia_espacial is None


def test_resposta_gravada_com_sistema_inferido_e_inferida_de_novo():
    """O recálculo valida a resposta gravada: o sistema inferido não vira 'do texto'."""
    auto = _interdicao_com_contexto(_poligonal_santa_rita(), 'Santa Rita de Cássia')
    gravada = auto.model_dump(mode='json')
    de_novo = _interdicao_com_contexto(gravada, 'Santa Rita de Cássia')
    assert de_novo.model_dump(mode='json') == gravada
    # sem o município, o sistema inferido sai junto com o fuso
    sem_municipio = _interdicao_com_contexto(gravada, None)
    assert sem_municipio.sistema_referencia_espacial is None
    assert not sem_municipio.sistema_referencia_inferido


def test_fuso_pelo_municipio():
    pares = [(float(x.replace(',', '.')), float(y.replace(',', '.')))
             for y, x in UTM_SANTA_RITA]
    assert fuso_pelo_municipio(pares, 'Santa Rita de Cássia', None) == 23
    assert fuso_pelo_municipio(pares, 'Salvador', None) is None
    assert fuso_pelo_municipio(pares, 'Não Existe', None) is None
    assert fuso_pelo_municipio([], 'Santa Rita de Cássia', None) is None


def test_centro_de_todos_os_municipios():
    assert set(CENTRO_MUNICIPIO) == set(MUNICIPIOS_BA)
    lon_min, lon_max, lat_min, lat_max = LIMITE_BAHIA
    for lon, lat, raio in CENTRO_MUNICIPIO.values():
        assert lon_min <= lon <= lon_max and lat_min <= lat <= lat_max
        assert 0 < raio < 200


def test_area_negativa_ou_zero_vira_null():
    assert ParCoordenada(**_par('S 11.8°', 'W 41.2°', 'vertice', area=0)).area is None


# --------------------------------------------------------------- ordem dos vértices
# Coordenadas fictícias. Quadrado de ~100 m: na ordem do texto abaixo, os lados se
# cruzam (uma "gravata borboleta").
QUADRADO_CRUZADO = [('-12.5000°', '-41.5000°'), ('-12.5010°', '-41.5010°'),
                    ('-12.5000°', '-41.5010°'), ('-12.5010°', '-41.5000°')]


def _poligono(pares, area=1):
    return _interdicao(coordenada=[_par(la, lo, 'vertice', area=area) for la, lo in pares])


def test_vertices_fora_de_ordem_sao_reordenados():
    auto = _poligono(QUADRADO_CRUZADO)
    assert auto.areas_reordenadas() == [1]
    anel = _lon_lat(auto.poligonos)
    assert anel[0] == anel[-1] == (-41.5, -12.5)  # começa no primeiro vértice do texto
    assert set(anel) == {(-41.5, -12.5), (-41.501, -12.501), (-41.501, -12.5),
                         (-41.5, -12.501)}
    assert anel_simples(anel[:-1])


def test_vertices_em_ordem_ficam_como_no_texto():
    auto = _poligono(AREA_1)
    assert auto.areas_reordenadas() == []
    assert _lon_lat(auto.poligonos)[:4] == [
        (-float(lo.rstrip('º')), -float(la.rstrip('º'))) for la, lo in AREA_1
    ]


def test_so_a_area_cruzada_e_reordenada():
    auto = _interdicao(coordenada=(
        [_par(la, lo, 'vertice', area=1) for la, lo in AREA_1]
        + [_par(la, lo, 'vertice', area=2) for la, lo in QUADRADO_CRUZADO]
    ))
    assert auto.areas_reordenadas() == [2]
    assert auto.poligonos.count('((') == 2


def test_area_concava_em_ordem_nao_e_reordenada():
    # um "L": côncavo, mas listado na ordem do contorno
    l = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
    pares = [(f'{-12.5 - y / 1000}°', f'{-41.5 - x / 1000}°') for x, y in l]
    assert _poligono(pares).areas_reordenadas() == []


def test_muitos_vertices_embaralhados_viram_o_contorno():
    # 14 vértices de um círculo, fora de ordem: passa do limite da força bruta
    angulos = [0, 7, 3, 11, 1, 9, 5, 13, 2, 10, 6, 12, 4, 8]
    pares = [
        (f'{-12.5 + 0.001 * math.sin(a * 2 * math.pi / 14):.6f}°',
         f'{-41.5 + 0.001 * math.cos(a * 2 * math.pi / 14):.6f}°')
        for a in angulos
    ]
    assert len(pares) > VERTICES_PARA_TESTAR_TODAS_AS_ORDENS
    auto = _poligono(pares)
    assert auto.areas_reordenadas() == [1]
    anel = _lon_lat(auto.poligonos)[:-1]
    assert len(anel) == 14 and anel_simples(anel)
    # o contorno do círculo: os vizinhos de cada vértice são os ângulos vizinhos
    centro = (-41.5, -12.5)
    ordem = [round(math.atan2(lat - centro[1], lon - centro[0]) / (2 * math.pi / 14)) % 14
             for lon, lat in anel]
    assert all((b - a) % 14 in (1, 13) for a, b in zip(ordem, ordem[1:] + ordem[:1]))


def test_vertice_repetido_sai_do_anel():
    auto = _poligono([*AREA_1, AREA_1[1]])
    anel = _lon_lat(auto.poligonos)
    assert len(anel) == 5 and auto.areas_reordenadas() == []


def test_vertices_colineares_nao_viram_reordenados():
    pares = [('-12.500°', '-41.500°'), ('-12.502°', '-41.502°'), ('-12.501°', '-41.501°')]
    vertices, reordenada = ordenar_vertices(
        [(-float(lo[:-1]), -float(la[:-1])) for la, lo in pares]
    )
    assert not reordenada and len(vertices) == 3


@pytest.mark.parametrize(
    'anel, esperado',
    [
        ([(0, 0), (1, 0), (1, 1), (0, 1)], True),
        ([(0, 0), (1, 1), (1, 0), (0, 1)], False),          # lados se cruzam
        ([(0, 0), (2, 0), (1, 0), (1, 1)], False),          # volta sobre o lado
        ([(0, 0), (2, 0), (2, 2), (1, 0), (0, 2)], False),  # vértice encosta num lado
    ],
)
def test_anel_simples(anel, esperado):
    assert anel_simples(anel) is esperado


def test_alerta_de_vertices_reordenados():
    assert ALERTA_VERTICES_REORDENADOS in alertas(_poligono(QUADRADO_CRUZADO), None)
    assert ALERTA_VERTICES_REORDENADOS not in alertas(_poligono(AREA_1), None)
