"""Dados e regras geográficas da extração: coordenadas e municípios da Bahia.

Coordenadas escritas no texto são lidas em graus ou em UTM; as UTM são convertidas para
geográficas com o pyproj, no datum do sistema de referência informado (SIRGAS 2000 se
não houver). Sem fuso no texto, ``fuso_pelo_municipio`` estima o fuso pelo município
(centros em ``centro_municipios_ba``).

``MUNICIPIOS_BA`` traz os 417 municípios da Bahia, com o nome oficial do IBGE. Fonte: API
de localidades do IBGE
(``servicodados.ibge.gov.br/api/v1/localidades/estados/29/municipios``), baixada em
2026-11-12. Lista fixa para a extração não depender de rede nem de banco.
"""

import itertools
import math
import re
from functools import lru_cache

from pyproj import Transformer

from cerberus.extracao.centro_municipios_ba import CENTRO_MUNICIPIO

# Sinal de minuto: apóstrofo, aspas simples tipográficas, linha, crase ou acento agudo
# (``14°27`29,5"``). Um ponto solto depois do grau é erro de digitação (``45°.15`17,9"``).
MINUTO = r'[\'’‘′`´]'
SEGUNDO = r'(?P<segundo>\d{1,2}(?:[.,]\d+)?)?'
GRAU_MINUTO_SEGUNDO = re.compile(
    rf'(?P<grau>\d{{1,3}})\s*[°º]\s*\.?\s*(?P<minuto>\d{{1,2}})\s*{MINUTO}\s*{SEGUNDO}'
)
# Grau e minuto colados, sem o símbolo de grau, mas com o sinal de minuto
# (``-4516`15,7"`` = 45°16'15,7"). Só quatro dígitos: grau da Bahia tem dois.
GRAU_MINUTO_COLADOS = re.compile(
    rf'(?<!\d)(?P<grau>\d{{2}})(?P<minuto>[0-5]\d)\s*{MINUTO}\s*{SEGUNDO}'
)
# Grau e minuto decimal, como os GPS mostram (``S 12°55.060```, ``11°05,186``).
GRAU_MINUTO_DECIMAL = re.compile(
    rf'(?P<grau>\d{{1,3}})\s*[°º]\s*(?P<minuto>\d{{1,2}}[.,]\d+)\s*{MINUTO}?'
)
# O símbolo de grau no lugar do separador decimal, com o ponto ou a vírgula junto
# (``13º.47863``, ``14.º 7705º``, ``S- 14º,45360``).
GRAU_NO_LUGAR_DA_VIRGULA = re.compile(
    r'(?P<grau>\d{1,3})\s*(?:\.\s*[°º]|[°º]\s*[.,])\s*(?P<decimais>\d{3,})'
)
# Número, grau e mais dígitos: é grau e minuto, nunca grau decimal (``14°27 29``).
GRAU_COM_MINUTO = re.compile(r'\d\s*[°º]\s*\.?\s*\d')
NUMERO_DECIMAL = re.compile(r'\d+(?:\.\d+)?')
# Grau sem o símbolo e sem o separador decimal, só com a letra do hemisfério: um bloco
# de dígitos (``S 1281335``) ou grau e decimais separados por espaço (``W 039 31219``).
# Sem ponto e sem três grupos, que são grau e minuto (``S13 23.471``, ``S 13 44 48.6``).
GRAU_SEM_SIMBOLO = re.compile(r'[SWO][\s.:]*\d+(?:\s\d{4,})?')

# Faixa da Bahia (com folga), em valor absoluto: latitude sul e longitude oeste.
LATITUDE_BAHIA = (7.0, 20.0)
LONGITUDE_BAHIA = (36.0, 48.0)

# UTM: a Bahia fica nos fusos 23 e 24 do hemisfério sul. Para cada sistema de referência,
# o EPSG geográfico e o da projeção UTM de cada fuso. Sem sistema no texto, usa o
# SIRGAS 2000, o oficial do Brasil.
EPSG_POR_SISTEMA = {
    'SIRGAS 2000': (4674, {23: 31983, 24: 31984}),
    'SAD 69': (4618, {23: 29193, 24: 29194}),
    'WGS 84': (4326, {23: 32723, 24: 32724}),
    'Córrego Alegre': (4225, {23: 22523, 24: 22524}),
}
SISTEMA_PADRAO = 'SIRGAS 2000'
FUSOS_DA_BAHIA = (23, 24)
LESTE_UTM = (100_000.0, 900_000.0)
NORTE_UTM = (7_800_000.0, 9_300_000.0)
METRO_UTM = re.compile(r'\d{6,7}(?:[.,]\d+)?')
# Limite da Bahia sem folga (lon_min, lon_max, lat_min, lat_max), para escolher o fuso.
LIMITE_BAHIA = (-46.7, -37.2, -18.4, -8.4)
# Além do raio do município, quanto um par UTM pode ficar do centro dele para o fuso
# servir (ver ``fuso_pelo_municipio``). O fuso errado desloca o ponto em 400 km ou mais.
FOLGA_DO_MUNICIPIO_KM = 50


def grau_decimal(valor: str | None) -> float | None:
    """Valor absoluto em graus decimais de uma latitude ou longitude escrita no texto.

    Lê grau-minuto-segundo (``10°11’58,7”``, ``14°27`29,5"``, ``4516`15,7"``), grau e
    minuto decimal (``S 12°55.060```) e grau decimal com vírgula ou ponto
    (``S -12,20388º``, ``-44. 56615``, ``13º.47863``). O sinal e as letras S/W são
    ignorados: quem chama aplica o hemisfério. Devolve ``None`` sem número, para valores
    fora de graus (coordenada UTM, como ``8405671``) e para grau e minuto num formato
    que não se lê (``S 12°53233``: 12,53233° ou 12°53,233'?).
    """
    if not valor:
        return None
    achado = GRAU_MINUTO_SEGUNDO.search(valor)
    if achado is None and not re.search(r'[°º]', valor):
        achado = GRAU_MINUTO_COLADOS.search(valor)
    if achado:
        segundo = float((achado.group('segundo') or '0').replace(',', '.'))
        return (
            int(achado.group('grau'))
            + int(achado.group('minuto')) / 60
            + segundo / 3600
        )
    # os dois formatos abaixo valem só se não sobra número depois (um segundo)
    achado = GRAU_MINUTO_DECIMAL.search(valor)
    if achado and not re.search(r'\d', valor[achado.end():]):
        minuto = float(achado.group('minuto').replace(',', '.'))
        return int(achado.group('grau')) + minuto / 60 if minuto < 60 else None
    achado = GRAU_NO_LUGAR_DA_VIRGULA.search(valor)
    if achado and not re.search(r'\d', valor[achado.end():]):
        return float(f"{achado.group('grau')}.{achado.group('decimais')}")
    if GRAU_COM_MINUTO.search(valor):
        # grau e minuto num formato que não se lê: o grau sozinho erraria o ponto
        # em dezenas de km
        return None
    texto = re.sub(r'\s+', '', valor).replace(',', '.')
    texto = re.sub(r'\.{2,}', '.', texto)
    achado = NUMERO_DECIMAL.search(texto)
    if achado is None:
        return None
    numero = float(achado.group())
    return numero if numero <= 180 else None


def grau_sem_separador(valor: str | None, faixa: tuple[float, float]) -> float | None:
    """Grau de um valor que perdeu o separador decimal (``S 0953074°`` -> 9.53074).

    Só para valores com o símbolo de grau ou na forma de ``GRAU_SEM_SIMBOLO``
    (``S 1281335``, ``W 03846008``), para não confundir com UTM nem com grau e minuto:
    divide por 10 até cair em ``faixa`` (latitude ou longitude da Bahia, em valor
    absoluto). Quem chama descarta antes os pares que são UTM válidos, que também podem
    vir com S ou W.
    """
    if not valor or not (
        re.search(r'[°º]', valor) or GRAU_SEM_SIMBOLO.fullmatch(valor.strip())
    ):
        return None
    achado = re.search(r'\d{4,}', re.sub(r'\s+', '', valor))
    if achado is None:
        return None
    numero = float(achado.group())
    while numero >= faixa[0]:
        if numero <= faixa[1]:
            return numero
        numero /= 10
    return None


def metro_utm(valor: str | None) -> float | None:
    """Valor em metros de uma coordenada UTM escrita no texto (``Y8599194.221``)."""
    achado = METRO_UTM.search(re.sub(r'\s+', '', valor or ''))
    return float(achado.group().replace(',', '.')) if achado else None


@lru_cache
def _transformador(origem: int, destino: int) -> Transformer:
    return Transformer.from_crs(f'EPSG:{origem}', f'EPSG:{destino}', always_xy=True)


def utm_para_lon_lat(
    leste: float, norte: float, fuso: int, sistema: str | None
) -> tuple[float, float] | None:
    """Longitude e latitude, no mesmo datum, de um par UTM do hemisfério sul.

    Devolve ``None`` se o fuso não for da Bahia ou se o ponto cair fora dela.
    """
    geografico, projecoes = EPSG_POR_SISTEMA.get(
        sistema or SISTEMA_PADRAO, EPSG_POR_SISTEMA[SISTEMA_PADRAO]
    )
    if fuso not in projecoes:
        return None
    longitude, latitude = _transformador(projecoes[fuso], geografico).transform(
        leste, norte
    )
    lon_min, lon_max, lat_min, lat_max = LIMITE_BAHIA
    if not (lon_min <= longitude <= lon_max and lat_min <= latitude <= lat_max):
        return None
    return round(longitude, 7), round(latitude, 7)


def distancia_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distância aproximada em km entre dois pares (lon, lat) em graus (plano local)."""
    escala = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * escala, a[1] - b[1]) * 111.32


def fuso_pelo_municipio(
    pares_utm: list[tuple[float, float]], municipio: str | None, sistema: str | None
) -> int | None:
    """Fuso UTM em que os pares (leste, norte) caem no ``municipio`` da Bahia.

    Converte os pares em cada fuso da Bahia e fica com o fuso em que todos ficam a no
    máximo ``raio + FOLGA_DO_MUNICIPIO_KM`` do centro do município (o ponto pode estar
    na divisa ou o município do auto pode ser o vizinho); se os dois fusos servirem, o
    de menor distância. ``None`` sem município conhecido ou se nenhum fuso servir:
    nesse caso o município não ajuda e não se arrisca um fuso.
    """
    centro = CENTRO_MUNICIPIO.get(municipio or '')
    if not centro or not pares_utm:
        return None
    longitude, latitude, raio = centro
    distancias = {}
    for fuso in FUSOS_DA_BAHIA:
        convertidos = [utm_para_lon_lat(*par, fuso, sistema) for par in pares_utm]
        if not all(convertidos):
            continue
        maior = max(distancia_km(par, (longitude, latitude)) for par in convertidos)
        if maior <= raio + FOLGA_DO_MUNICIPIO_KM:
            distancias[fuso] = maior
    return min(distancias, key=distancias.get) if distancias else None


PAR_WKT = re.compile(r'(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)')


def wkt_em_sirgas(wkt: str | None, sistema: str | None) -> str | None:
    """O WKT em longitude/latitude do ``sistema`` convertido para o SIRGAS 2000.

    Sem sistema (ou já em SIRGAS 2000), devolve o WKT como está.
    """
    if not wkt:
        return None
    origem = EPSG_POR_SISTEMA.get(
        sistema or SISTEMA_PADRAO, EPSG_POR_SISTEMA[SISTEMA_PADRAO]
    )[0]
    destino = EPSG_POR_SISTEMA[SISTEMA_PADRAO][0]
    if origem == destino:
        return wkt
    transformador = _transformador(origem, destino)

    def converter(achado: re.Match) -> str:
        longitude, latitude = transformador.transform(
            float(achado.group(1)), float(achado.group(2))
        )
        return f'{round(longitude, 7)} {round(latitude, 7)}'

    return PAR_WKT.sub(converter, wkt)


# ------------------------------------------------------------- ordem dos vértices
# Há autos que listam os vértices fora da ordem do contorno ("-10.328565°/-38.677138°;
# -10.336372°/-38.679396°/ -10.330308°/-38.670876° e -10.336750°/-38.672573°"): ligados
# na ordem do texto, os lados se cruzam e o polígono é inválido. O texto não numera os
# vértices, então a ordem é deduzida da geometria: o contorno de menor perímetro nunca
# se cruza e quase sempre é o que o autor quis descrever.

# Até aqui testa todas as ordens (8! = 40.320); acima, vizinho mais próximo + 2-opt.
VERTICES_PARA_TESTAR_TODAS_AS_ORDENS = 9

Par = tuple[float, float]


def _plano(pares: list[Par]) -> list[Par]:
    """(lon, lat) num plano local: a longitude encolhida pelo cosseno da latitude, para
    um grau de longitude e um de latitude medirem o mesmo no chão."""
    escala = math.cos(math.radians(sum(lat for _, lat in pares) / len(pares)))
    return [(lon * escala, lat) for lon, lat in pares]


def _produto_vetorial(o: Par, a: Par, b: Par) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _no_segmento(p: Par, a: Par, b: Par) -> bool:
    """Se ``p``, colinear com ``a`` e ``b``, está entre os dois."""
    entre_x = min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
    entre_y = min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    return entre_x and entre_y


def _segmentos_se_tocam(a: Par, b: Par, c: Par, d: Par) -> bool:
    """Se os segmentos ``ab`` e ``cd`` têm algum ponto em comum (cruzam ou encostam)."""
    d1, d2 = _produto_vetorial(c, d, a), _produto_vetorial(c, d, b)
    d3, d4 = _produto_vetorial(a, b, c), _produto_vetorial(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return True
    return (
        (d1 == 0 and _no_segmento(a, c, d))
        or (d2 == 0 and _no_segmento(b, c, d))
        or (d3 == 0 and _no_segmento(c, a, b))
        or (d4 == 0 and _no_segmento(d, a, b))
    )


def anel_simples(vertices: list[Par]) -> bool:
    """Se o anel (vértices distintos, sem repetir o primeiro no fim) não se cruza nem
    se encosta: lados não vizinhos sem ponto em comum, lados vizinhos sem voltar um
    sobre o outro."""
    n = len(vertices)
    if n < 3:
        return False
    for i in range(n):
        a, b, c = vertices[i], vertices[(i + 1) % n], vertices[(i + 2) % n]
        # lados vizinhos colineares e em sentidos opostos: o contorno volta sobre si
        produto_escalar = (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1])
        if _produto_vetorial(a, b, c) == 0 and produto_escalar < 0:
            return False
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:  # o último lado é vizinho do primeiro
                continue
            if _segmentos_se_tocam(a, b, vertices[j], vertices[(j + 1) % n]):
                return False
    return True


def _perimetro(pontos: list[Par]) -> float:
    return sum(math.dist(pontos[i - 1], pontos[i]) for i in range(len(pontos)))


def _menor_perimetro(pontos: list[Par]) -> list[int]:
    """Índices de ``pontos`` na ordem do contorno de menor perímetro (começa no 0)."""
    n = len(pontos)
    if n <= VERTICES_PARA_TESTAR_TODAS_AS_ORDENS:
        return min(
            ([0, *resto] for resto in itertools.permutations(range(1, n))),
            key=lambda ordem: _perimetro([pontos[i] for i in ordem]),
        )
    # vizinho mais próximo, a partir do primeiro vértice do texto
    ordem, restantes = [0], set(range(1, n))
    while restantes:
        proximo = min(restantes, key=lambda i: math.dist(pontos[ordem[-1]], pontos[i]))
        ordem.append(proximo)
        restantes.remove(proximo)
    # 2-opt: inverte o trecho entre dois lados enquanto encurtar o contorno; dois lados
    # que se cruzam sempre encurtam ao serem trocados, então no fim nenhum se cruza
    melhorou = True
    while melhorou:
        melhorou = False
        for i in range(n - 1):
            for j in range(i + 2, n if i else n - 1):
                a, b = pontos[ordem[i]], pontos[ordem[i + 1]]
                c, d = pontos[ordem[j]], pontos[ordem[(j + 1) % n]]
                if math.dist(a, c) + math.dist(b, d) < math.dist(a, b) + math.dist(
                    c, d
                ) * (1 - 1e-12):
                    ordem[i + 1 : j + 1] = reversed(ordem[i + 1 : j + 1])
                    melhorou = True
    return ordem


def ordenar_vertices(vertices: list[Par]) -> tuple[list[Par], bool]:
    """Os vértices (lon, lat) de uma área na ordem do contorno, e se ela mudou.

    Vértices repetidos saem (inclusive o último igual ao primeiro). Se o anel na ordem
    do texto não se cruza, fica como está; senão, vai para a ordem de menor perímetro.
    Se nem ela resolve (vértices todos colineares), fica a ordem do texto.
    """
    distintos = list(dict.fromkeys(vertices))
    plano = _plano(distintos) if len(distintos) >= 3 else []
    if not plano or anel_simples(plano):
        return distintos, False
    ordem = _menor_perimetro(plano)
    if not anel_simples([plano[i] for i in ordem]):
        return distintos, False
    return [distintos[i] for i in ordem], True


# Municípios da Bahia (IBGE), em ordem alfabética.
MUNICIPIOS_BA = (
    'Abaré',
    'Abaíra',
    'Acajutiba',
    'Adustina',
    'Aiquara',
    'Alagoinhas',
    'Alcobaça',
    'Almadina',
    'Amargosa',
    'Amélia Rodrigues',
    'América Dourada',
    'Anagé',
    'Andaraí',
    'Andorinha',
    'Angical',
    'Anguera',
    'Antas',
    'Antônio Cardoso',
    'Antônio Gonçalves',
    'Aporá',
    'Apuarema',
    'Aracatu',
    'Araci',
    'Aramari',
    'Arataca',
    'Aratuípe',
    'Araçás',
    'Aurelino Leal',
    'Baianópolis',
    'Baixa Grande',
    'Banzaê',
    'Barra',
    'Barra da Estiva',
    'Barra do Choça',
    'Barra do Mendes',
    'Barra do Rocha',
    'Barreiras',
    'Barro Alto',
    'Barro Preto',
    'Barrocas',
    'Belmonte',
    'Belo Campo',
    'Biritinga',
    'Boa Nova',
    'Boa Vista do Tupim',
    'Bom Jesus da Lapa',
    'Bom Jesus da Serra',
    'Boninal',
    'Bonito',
    'Boquira',
    'Botuporã',
    'Brejolândia',
    'Brejões',
    'Brotas de Macaúbas',
    'Brumado',
    'Buerarema',
    'Buritirama',
    'Caatiba',
    'Cabaceiras do Paraguaçu',
    'Cachoeira',
    'Caculé',
    'Caetanos',
    'Caetité',
    'Cafarnaum',
    'Cairu',
    'Caldeirão Grande',
    'Camacan',
    'Camamu',
    'Camaçari',
    'Campo Alegre de Lourdes',
    'Campo Formoso',
    'Canarana',
    'Canavieiras',
    'Candeal',
    'Candeias',
    'Candiba',
    'Cansanção',
    'Canudos',
    'Canápolis',
    'Capela do Alto Alegre',
    'Capim Grosso',
    'Caravelas',
    'Caraíbas',
    'Cardeal da Silva',
    'Carinhanha',
    'Casa Nova',
    'Castro Alves',
    'Catolândia',
    'Catu',
    'Caturama',
    'Caém',
    'Central',
    'Chorrochó',
    'Cipó',
    'Coaraci',
    'Cocos',
    'Conceição da Feira',
    'Conceição do Almeida',
    'Conceição do Coité',
    'Conceição do Jacuípe',
    'Conde',
    'Condeúba',
    'Contendas do Sincorá',
    'Coração de Maria',
    'Cordeiros',
    'Coribe',
    'Coronel João Sá',
    'Correntina',
    'Cotegipe',
    'Cravolândia',
    'Cristópolis',
    'Crisópolis',
    'Cruz das Almas',
    'Curaçá',
    'Cândido Sales',
    'Cícero Dantas',
    "Dias d'Ávila",
    'Dom Basílio',
    'Dom Macedo Costa',
    'Dário Meira',
    'Elísio Medrado',
    'Encruzilhada',
    'Entre Rios',
    'Esplanada',
    'Euclides da Cunha',
    'Eunápolis',
    'Feira da Mata',
    'Feira de Santana',
    'Filadélfia',
    'Firmino Alves',
    'Floresta Azul',
    'Formosa do Rio Preto',
    'Fátima',
    'Gandu',
    'Gavião',
    'Gentio do Ouro',
    'Glória',
    'Gongogi',
    'Governador Mangabeira',
    'Guajeru',
    'Guanambi',
    'Guaratinga',
    'Heliópolis',
    'Iaçu',
    'Ibiassucê',
    'Ibicaraí',
    'Ibicoara',
    'Ibicuí',
    'Ibipeba',
    'Ibipitanga',
    'Ibiquera',
    'Ibirapitanga',
    'Ibirapuã',
    'Ibirataia',
    'Ibitiara',
    'Ibititá',
    'Ibotirama',
    'Ichu',
    'Igaporã',
    'Igrapiúna',
    'Iguaí',
    'Ilhéus',
    'Inhambupe',
    'Ipecaetá',
    'Ipiaú',
    'Ipirá',
    'Ipupiara',
    'Irajuba',
    'Iramaia',
    'Iraquara',
    'Irará',
    'Irecê',
    'Itabela',
    'Itaberaba',
    'Itabuna',
    'Itacaré',
    'Itaeté',
    'Itagi',
    'Itagibá',
    'Itagimirim',
    'Itaguaçu da Bahia',
    'Itaju do Colônia',
    'Itajuípe',
    'Itamaraju',
    'Itamari',
    'Itambé',
    'Itanagra',
    'Itanhém',
    'Itaparica',
    'Itapebi',
    'Itapetinga',
    'Itapicuru',
    'Itapitanga',
    'Itapé',
    'Itaquara',
    'Itarantim',
    'Itatim',
    'Itiruçu',
    'Itiúba',
    'Itororó',
    'Ituaçu',
    'Ituberá',
    'Iuiu',
    'Jaborandi',
    'Jacaraci',
    'Jacobina',
    'Jaguaquara',
    'Jaguarari',
    'Jaguaripe',
    'Jandaíra',
    'Jequié',
    'Jeremoabo',
    'Jiquiriçá',
    'Jitaúna',
    'João Dourado',
    'Juazeiro',
    'Jucuruçu',
    'Jussara',
    'Jussari',
    'Jussiape',
    'Lafaiete Coutinho',
    'Lagoa Real',
    'Laje',
    'Lajedinho',
    'Lajedo do Tabocal',
    'Lajedão',
    'Lamarão',
    'Lapão',
    'Lauro de Freitas',
    'Lençóis',
    'Licínio de Almeida',
    'Livramento de Nossa Senhora',
    'Luís Eduardo Magalhães',
    'Macajuba',
    'Macarani',
    'Macaúbas',
    'Macururé',
    'Madre de Deus',
    'Maetinga',
    'Maiquinique',
    'Mairi',
    'Malhada',
    'Malhada de Pedras',
    'Manoel Vitorino',
    'Mansidão',
    'Maracás',
    'Maragogipe',
    'Maraú',
    'Marcionílio Souza',
    'Mascote',
    'Mata de São João',
    'Matina',
    'Medeiros Neto',
    'Miguel Calmon',
    'Milagres',
    'Mirangaba',
    'Mirante',
    'Monte Santo',
    'Morpará',
    'Morro do Chapéu',
    'Mortugaba',
    'Mucugê',
    'Mucuri',
    'Mulungu do Morro',
    'Mundo Novo',
    'Muniz Ferreira',
    'Muquém do São Francisco',
    'Muritiba',
    'Mutuípe',
    'Nazaré',
    'Nilo Peçanha',
    'Nordestina',
    'Nova Canaã',
    'Nova Fátima',
    'Nova Ibiá',
    'Nova Itarana',
    'Nova Redenção',
    'Nova Soure',
    'Nova Viçosa',
    'Novo Horizonte',
    'Novo Triunfo',
    'Olindina',
    'Oliveira dos Brejinhos',
    'Ouriçangas',
    'Ourolândia',
    'Palmas de Monte Alto',
    'Palmeiras',
    'Paramirim',
    'Paratinga',
    'Paripiranga',
    'Pau Brasil',
    'Paulo Afonso',
    'Pedro Alexandre',
    'Pedrão',
    'Piatã',
    'Pilão Arcado',
    'Pindaí',
    'Pindobaçu',
    'Pintadas',
    'Piraí do Norte',
    'Piripá',
    'Piritiba',
    'Planaltino',
    'Planalto',
    'Pojuca',
    'Ponto Novo',
    'Porto Seguro',
    'Potiraguá',
    'Poções',
    'Prado',
    'Presidente Dutra',
    'Presidente Jânio Quadros',
    'Presidente Tancredo Neves',
    'Pé de Serra',
    'Queimadas',
    'Quijingue',
    'Quixabeira',
    'Rafael Jambeiro',
    'Remanso',
    'Retirolândia',
    'Riacho de Santana',
    'Riachão das Neves',
    'Riachão do Jacuípe',
    'Ribeira do Amparo',
    'Ribeira do Pombal',
    'Ribeirão do Largo',
    'Rio Real',
    'Rio de Contas',
    'Rio do Antônio',
    'Rio do Pires',
    'Rodelas',
    'Ruy Barbosa',
    'Salinas da Margarida',
    'Salvador',
    'Santa Brígida',
    'Santa Bárbara',
    'Santa Cruz Cabrália',
    'Santa Cruz da Vitória',
    'Santa Inês',
    'Santa Luzia',
    'Santa Maria da Vitória',
    'Santa Rita de Cássia',
    'Santa Terezinha',
    'Santaluz',
    'Santana',
    'Santanópolis',
    'Santo Amaro',
    'Santo Antônio de Jesus',
    'Santo Estêvão',
    'Sapeaçu',
    'Saubara',
    'Saúde',
    'Seabra',
    'Sebastião Laranjeiras',
    'Senhor do Bonfim',
    'Sento Sé',
    'Serra Dourada',
    'Serra Preta',
    'Serra do Ramalho',
    'Serrinha',
    'Serrolândia',
    'Simões Filho',
    'Sobradinho',
    'Souto Soares',
    'Sátiro Dias',
    'São Desidério',
    'São Domingos',
    'São Felipe',
    'São Francisco do Conde',
    'São Félix',
    'São Félix do Coribe',
    'São Gabriel',
    'São Gonçalo dos Campos',
    'São José da Vitória',
    'São José do Jacuípe',
    'São Miguel das Matas',
    'São Sebastião do Passé',
    'Sítio do Mato',
    'Sítio do Quinto',
    'Tabocas do Brejo Velho',
    'Tanhaçu',
    'Tanque Novo',
    'Tanquinho',
    'Taperoá',
    'Tapiramutá',
    'Teixeira de Freitas',
    'Teodoro Sampaio',
    'Teofilândia',
    'Teolândia',
    'Terra Nova',
    'Tremedal',
    'Tucano',
    'Uauá',
    'Ubaitaba',
    'Ubatã',
    'Ubaíra',
    'Uibaí',
    'Umburanas',
    'Una',
    'Urandi',
    'Uruçuca',
    'Utinga',
    'Valente',
    'Valença',
    'Varzedo',
    'Vera Cruz',
    'Vereda',
    'Vitória da Conquista',
    'Várzea Nova',
    'Várzea da Roça',
    'Várzea do Poço',
    'Wagner',
    'Wanderley',
    'Wenceslau Guimarães',
    'Xique-Xique',
    'Água Fria',
    'Érico Cardoso',
)
