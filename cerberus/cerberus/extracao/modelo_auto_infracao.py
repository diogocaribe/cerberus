"""Esquemas Pydantic da extração estruturada do ``texto_auto_infracao`` do CERBERUS com
LLM: o auto comum (``AutoInfracao``) e os de cada subtipo. Endereço, pessoa e coordenada
vêm de ``modelo_comum``.

Cada texto é um único auto, de tipo já conhecido (``sigla_tipo``): o esquema do LLM é
escolhido por ``esquema_do_auto`` e pedido direto, sem lista de autos. O que já está nas
colunas do CERBERUS (número do auto, tipo, fundamento legal, disposição infringida,
município cadastrado) não é pedido ao modelo.

As descrições dos campos vão para o JSON Schema que o modelo recebe, então dizem o que o
modelo deve copiar do texto. Os validadores corrigem o formato do que o modelo devolve
(datas no padrão do banco, sistema de referência) e os campos calculados (``pontos``,
MultiPoint, e ``poligonos``, MultiPolygon com um polígono por área, ambos em SIRGAS
2000) são montados aqui a partir das coordenadas: não entram no esquema de entrada do
modelo.
"""

import re
from typing import Literal

from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    ValidationInfo,
    computed_field,
    field_validator,
    model_validator,
)

from cerberus.extracao.modelo_comum import (
    CoordenadaGeografica,
    Endereco,
    Pessoa,
    TextoCurto,
    TextoExtenso,
    TextoLongo,
    TextoMedio,
)
from cerberus.extracao.normalizacao import (
    normalizar_data,
    normalizar_hora,
    normalizar_municipio,
    normalizar_numero,
    normalizar_sistema_referencia,
    normalizar_texto,
)
from cerberus.extracao.utils_geo import (
    FUSOS_DA_BAHIA,
    SISTEMA_PADRAO,
    fuso_pelo_municipio,
    ordenar_vertices,
    utm_para_lon_lat,
    wkt_em_sirgas,
)

NUMERO_DE_LACRE = re.compile(r'\d{4,}')

# Abaixo disso o texto não tem o que extrair: "TESTE", ".", "Auto de Infração Nº 160/00
# (Multa)". Não filtrar por palavra-chave: há textos livres sem "penalidade" ou "aplica"
# ("A Prefeitura Municipal de Rio do Pires está operando um lixão a céu aberto...").
TAMANHO_MINIMO_TEXTO = 80


def texto_extraivel(texto: str | None) -> bool:
    """Se vale mandar o texto ao modelo: tem conteúdo além de um rótulo ou teste."""
    return len(normalizar_texto(texto)) >= TAMANHO_MINIMO_TEXTO


def _wkt_par(par: tuple[float, float]) -> str:
    return f'{par[0]} {par[1]}'


# "Nomes" de autuado que só remetem ao cabeçalho do auto (e o "null" do modelo).
NAO_E_NOME = (
    r'^(null|none)$|supra|acima\s+identificad|^respons[aá]vel\s+identificad'
    r'|^(o\s+|a\s+)?autuad[oa]$'
)


class ParCoordenada(CoordenadaGeografica):
    """Um par de coordenadas do auto, com a área a que o vértice pertence."""

    area: int | None = Field(
        description=(
            'Número da área a que o vértice pertence, na ordem em que as áreas '
            'aparecem no texto (ex.: "ÁREA 1: ...; ÁREA 2: ..." -> 1 nos vértices da '
            'primeira e 2 nos da segunda; "Polígono 02" -> 2). 1 quando o texto '
            'descreve uma área só. Null nos pares do tipo ponto.'
        )
    )

    @field_validator('area')
    @classmethod
    def _area_positiva(cls, valor: int | None) -> int | None:
        return valor if valor and valor >= 1 else None


class AutoInfracao(BaseModel):
    """Atributos comuns a qualquer auto de infração (AIIN, AIMU, AIAD, AIAP...).

    O município do processo no CERBERUS, que não está no texto, entra pelo contexto da
    validação: ``model_validate(dados, context={'municipio_cerberus': ...})``. Ele só
    serve para estimar o fuso dos pares UTM (ver ``_fuso_utm``).
    """

    # fuso usado nos pares UTM e de onde ele veio (ver ``_fuso_utm``)
    _fuso: tuple[int | None, str | None] = PrivateAttr(default=(None, None))
    _sistema_inferido: bool = PrivateAttr(default=False)

    orgao_autuante: Literal['CRA', 'IMA', 'INEMA', 'CEPRAM', 'outro'] | None = Field(
        description=(
            'Órgão que aplica a penalidade (ex.: "o Centro de Recursos Ambientais - '
            'CRA" -> CRA; "o Instituto do Meio Ambiente - IMA" -> IMA; "o Instituto '
            'do Meio Ambiente e Recursos Hídricos - INEMA" -> INEMA; "o CEPRAM, '
            'através do seu presidente" -> CEPRAM). Null se o texto não diz.'
        )
    )
    dt_lavratura: TextoCurto | None = Field(
        description=(
            'Data em que o auto foi lavrado, a do início do texto, no formato '
            'AAAA-MM-DD (ex.: "Aos 11 (onze) dias do mês de agosto de 2023" -> '
            '2023-08-11; "Aos 09/11/2016" -> 2016-11-09). Não é a data da constatação.'
        )
    )
    conduta: TextoExtenso | None = Field(
        description=(
            'Resumo curto da infração cometida (o que vem depois de "por" ou "pelo"), '
            'sem o local, a data ou as exigências.'
        )
    )

    local_infracao: Endereco | None = Field(
        description=(
            'Onde a infração ocorreu (fazenda, obra, empresa, trecho de rio). Null se '
            'o texto só diz que foi constatada na sede ou no sistema do órgão (ex.: '
            '"na sede do INEMA", "no sistema de informática do CRA", "em consulta ao '
            'SEI"): esse é o lugar da análise, não o da infração.'
        )
    )

    dt_constatacao: TextoCurto | None = Field(
        description=(
            'Data em que a infração foi constatada, no formato AAAA-MM-DD. Converta '
            'datas por extenso (ex.: "aos cinco dias do mês de agosto de 2010" -> '
            '2010-08-05) e corrija erros de digitação (ex.: 27/05/215 -> 2015-05-27).'
        )
    )
    hr_constatacao: TextoCurto | None = Field(
        description='Hora em que a infração foi constatada, no formato HH:MM.'
    )
    coordenada: list[ParCoordenada] = Field(
        description=(
            'Todos os pares de coordenadas do texto, na ordem: os pontos (local de '
            'constatação, fornos, pontos de referência) e os vértices de cada área '
            'atingida, um item por par latitude/longitude. Quando o texto descreve '
            'mais de uma área, numere-as em area. Lista vazia se não houver.'
        )
    )
    sistema_referencia_espacial: TextoCurto | None = Field(
        description=(
            'Datum ou sistema de referência das coordenadas, se o texto informar '
            '(ex.: SIRGAS 2000, SAD 69, WGS 84).'
        )
    )
    area_hectare: float | None = Field(
        description='Área atingida em hectares, se o texto informar.'
    )
    gravidade: Literal['leve', 'grave', 'gravissima'] | None = Field(
        description=(
            'Gravidade da infração, só quando o texto a classifica (ex.: "classificada '
            'como GRAVE"; "infração de natureza grave"; "do tipo GRAVÍSSIMA"). '
            '"Grave dano ambiental" ou "afetando de maneira grave" não é '
            'classificação: use null.'
        )
    )
    nro_lacre: list[TextoCurto] = Field(
        description=(
            'Números dos lacres citados (ex.: "Lacre N° 0029770" -> 0029770). Lista '
            'vazia se não houver.'
        )
    )
    especie_citada: list[TextoMedio] = Field(
        description=(
            'Espécies da fauna ou da flora citadas, com o nome como está no texto '
            '(ex.: aroeira-do-sertão (Myracrodruon urundeuva); jequitibá). Lista '
            'vazia se não houver.'
        )
    )
    autuado: Pessoa | None = Field(
        description=(
            'Pessoa ou empresa autuada, só se o texto trouxer o nome (ex.: "aplica ao '
            'Sr. Fulano de Tal"; "aplica à empresa CLARO S.A."). Null se o '
            'texto só diz "supra identificado", "supracitado" ou "o autuado".'
        )
    )

    @field_validator('dt_lavratura', 'dt_constatacao')
    @classmethod
    def _data_no_padrao(cls, valor: str | None) -> str | None:
        return normalizar_data(valor)

    @field_validator('sistema_referencia_espacial')
    @classmethod
    def _sistema_no_padrao(cls, valor: str | None) -> str | None:
        return normalizar_sistema_referencia(valor)

    @field_validator('hr_constatacao')
    @classmethod
    def _hora_no_padrao(cls, valor: str | None) -> str | None:
        return normalizar_hora(valor)

    @field_validator('area_hectare', mode='before')
    @classmethod
    def _area_numero(cls, valor):
        return normalizar_numero(valor)

    @field_validator('autuado', mode='before')
    @classmethod
    def _autuado_com_nome(cls, valor):
        """Descarta o autuado sem nome real ("supra identificado", "pessoa acima
        identificada", "null", vazio)."""
        if isinstance(valor, dict):
            nome = (valor.get('nome') or '').strip()
            if not nome or re.search(NAO_E_NOME, nome, re.I):
                return None
        return valor

    @field_validator('nro_lacre')
    @classmethod
    def _so_numeros_de_lacre(cls, valores: list[str]) -> list[str]:
        """Fica só com números de lacre: 4 ou mais dígitos, sem repetição.

        Descarta o item que tem algo além de "lacre", "nº", números e separadores (o
        modelo às vezes põe aqui o processo, uma data ou uma quantidade).
        """
        numeros = []
        for valor in valores:
            resto = re.sub(r'lacres?|n[º°o]\.?|\d+|[\s,;e]', '', valor, flags=re.I)
            if resto:
                continue
            for numero in NUMERO_DE_LACRE.findall(valor):
                if numero not in numeros:
                    numeros.append(numero)
        return numeros

    @field_validator('coordenada')
    @classmethod
    def _sem_par_vazio(
        cls, valores: list[ParCoordenada]
    ) -> list[ParCoordenada]:
        """Tira os pares sem número (o modelo devolve um par vazio quando não há)."""
        return [
            par
            for par in valores
            if re.search(r'\d', par.latitude) and re.search(r'\d', par.longitude)
        ]

    def _fuso_utm(
        self,
        pares_utm: list[tuple[float, float]],
        referencia: tuple | None,
        municipios: dict[str, str | None],
    ) -> tuple[int | None, str | None]:
        """Fuso para converter os pares UTM do auto e de onde ele veio.

        1. ``texto``: o fuso informado no texto.
        2. ``coordenada_em_graus``: o fuso em que os pares caem na Bahia mais perto de
           um par em graus do mesmo auto.
        3. ``municipio_infracao`` ou ``municipio_cerberus``: o fuso em que os pares
           caem no município do local da infração (texto) ou, se ele não resolver, no
           do processo no CERBERUS (``fuso_pelo_municipio``).
        4. ``limite_da_bahia``: o único fuso em que todos os pares caem dentro da Bahia.

        Sem nenhum desses, não converte: ``(None, None)``.
        """
        informado = next((c.fuso() for c in self.coordenada if c.fuso()), None)
        if informado:
            return informado, 'texto'
        if not pares_utm:
            return None, None
        sistema = self.sistema_referencia_espacial
        candidatos = {
            fuso: utm_para_lon_lat(*pares_utm[0], fuso, sistema)
            for fuso in FUSOS_DA_BAHIA
            if all(utm_para_lon_lat(*par, fuso, sistema) for par in pares_utm)
        }
        if candidatos and referencia:
            fuso = min(
                candidatos,
                key=lambda fuso: abs(candidatos[fuso][0] - referencia[0])
                + abs(candidatos[fuso][1] - referencia[1]),
            )
            return fuso, 'coordenada_em_graus'
        for origem, municipio in municipios.items():
            if fuso := fuso_pelo_municipio(pares_utm, municipio, sistema):
                return fuso, origem
        if len(candidatos) == 1:
            return next(iter(candidatos)), 'limite_da_bahia'
        return None, None

    def _pares(self) -> list[tuple[float, float] | None]:
        """(lon, lat) de cada coordenada, em graus ou convertida de UTM, na ordem.

        Os pares ficam no datum do texto; ``pontos`` e ``poligonos`` passam para SIRGAS.
        """
        em_graus = [c.lon_lat() for c in self.coordenada]
        em_utm = [c.utm() for c in self.coordenada]
        fuso = self._fuso[0]
        pares = []
        for graus, utm in zip(em_graus, em_utm):
            par = graus
            if par is None and utm and fuso:
                par = utm_para_lon_lat(*utm, fuso, self.sistema_referencia_espacial)
            pares.append(par)
        return pares

    def _geometrias(
        self,
    ) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]], list[int]]:
        """Pontos, anéis das áreas, em (lon, lat) no datum do texto, e as áreas
        reordenadas.

        Os vértices são agrupados por ``area``; vértice sem área fica na do vértice
        anterior (na 1 se for o primeiro). Cada área com três ou mais vértices
        distintos, todos convertidos, vira um anel fechado, na ordem do texto; se os
        lados nessa ordem se cruzam, na ordem de menor perímetro (``ordenar_vertices``),
        e o número da área vai na terceira lista. Os vértices de área que não fecha
        polígono (menos de três vértices ou algum que não converteu) não se perdem:
        entram como pontos, junto com os pares do tipo ponto.
        """
        pontos: list[tuple[float, float]] = []
        areas: dict[int, list[tuple[float, float] | None]] = {}
        area_atual = 1
        for coordenada, par in zip(self.coordenada, self._pares()):
            if coordenada.tipo == 'ponto':
                if par:
                    pontos.append(par)
                continue
            area_atual = coordenada.area or area_atual
            areas.setdefault(area_atual, []).append(par)

        aneis, reordenadas = [], []
        for area, vertices in areas.items():
            if len(vertices) < 3 or any(par is None for par in vertices):
                pontos.extend(par for par in vertices if par)
                continue
            anel, reordenada = ordenar_vertices(vertices)
            if len(anel) < 3:  # três cantos distintos, senão não tem área
                pontos.extend(vertices)
                continue
            aneis.append([*anel, anel[0]])
            if reordenada:
                reordenadas.append(area)
        return list(dict.fromkeys(pontos)), aneis, reordenadas

    def areas_reordenadas(self) -> list[int]:
        """Áreas cujos vértices, na ordem do texto, cruzavam os lados e foram
        reordenados para formar o polígono (ver ``_geometrias``)."""
        return self._geometrias()[2]

    @model_validator(mode='before')
    @classmethod
    def _sistema_inferido_de_novo(cls, dados):
        """Numa resposta já gravada (``recalcular_geometrias``), o sistema que foi
        inferido não é do texto: sai, para ser inferido de novo com as regras atuais."""
        if isinstance(dados, dict) and dados.get('sistema_referencia_inferido'):
            return dados | {'sistema_referencia_espacial': None}
        return dados

    @model_validator(mode='after')
    def _sistema_e_fuso(self, info: ValidationInfo) -> 'AutoInfracao':
        """Sistema de referência e fuso dos pares UTM.

        Sem sistema, usa o datum que o modelo pôs em ``fuso_utm``. Escolhe o fuso dos
        pares UTM (``_fuso_utm``, com o município do texto e o do CERBERUS). Se há par
        UTM convertido e o texto não informa o sistema, ele é inferido: SIRGAS 2000, o
        oficial do Brasil (a diferença entre os datums, dezenas de metros, não dá para
        tirar do município), no fuso estimado; ``sistema_referencia_inferido`` marca o
        caso.
        """
        if self.sistema_referencia_espacial is None:
            self.sistema_referencia_espacial = next(
                (
                    sistema
                    for par in self.coordenada
                    if (sistema := normalizar_sistema_referencia(par.fuso_utm))
                ),
                None,
            )
        pares_utm = [par for c in self.coordenada if (par := c.utm())]
        referencia = next((par for c in self.coordenada if (par := c.lon_lat())), None)
        municipios = {
            'municipio_infracao': self.local_infracao and self.local_infracao.municipio,
            'municipio_cerberus': normalizar_municipio(
                (info.context or {}).get('municipio_cerberus')
            ),
        }
        self._fuso = self._fuso_utm(pares_utm, referencia, municipios)
        if self._fuso[0] and self.sistema_referencia_espacial is None:
            self.sistema_referencia_espacial = SISTEMA_PADRAO
            self._sistema_inferido = True
        return self

    @computed_field(
        description=(
            'O texto tem par UTM e não informa o sistema de referência: '
            'sistema_referencia_espacial foi inferido (SIRGAS 2000, no fuso estimado).'
        )
    )
    @property
    def sistema_referencia_inferido(self) -> bool:
        return self._sistema_inferido

    @computed_field(description='Fuso UTM usado nos pares UTM; null se não há.')
    @property
    def fuso_utm(self) -> int | None:
        return self._fuso[0]

    @computed_field(
        description=(
            'De onde veio fuso_utm: texto, coordenada_em_graus, municipio_infracao, '
            'municipio_cerberus ou limite_da_bahia.'
        )
    )
    @property
    def fuso_utm_origem(self) -> str | None:
        return self._fuso[1]

    @computed_field
    @property
    def pontos(self) -> str | None:
        """WKT ``MULTIPOINT`` em SIRGAS 2000 (SRID 4674) com os pontos do auto.

        Os pares do tipo ponto convertidos, sem repetição, mais os vértices de áreas que
        não fecham polígono. Null se nenhum converter.
        """
        pontos, _, _ = self._geometrias()
        if not pontos:
            return None
        wkt = f'MULTIPOINT({", ".join(f"({_wkt_par(par)})" for par in pontos)})'
        return wkt_em_sirgas(wkt, self.sistema_referencia_espacial)

    @computed_field
    @property
    def poligonos(self) -> str | None:
        """WKT ``MULTIPOLYGON`` em SIRGAS 2000 (SRID 4674), um polígono por área.

        Null se nenhuma área tiver três ou mais vértices convertidos.
        """
        _, aneis, _ = self._geometrias()
        if not aneis:
            return None
        poligonos = ', '.join(
            f'(({", ".join(_wkt_par(par) for par in anel)}))' for anel in aneis
        )
        return wkt_em_sirgas(
            f'MULTIPOLYGON({poligonos})', self.sistema_referencia_espacial
        )


# Subtipos de auto de infração. Os atributos de cada um saíram dos textos de
# texto_auto_infracao do CERBERUS (amostra por tipo).


class AutoInterdicao(AutoInfracao):
    """Auto de infração de interdição (AIIN)."""

    modalidade: Literal['temporaria', 'definitiva'] | None = Field(
        description=(
            'temporaria se o texto diz "Interdição Temporária"; definitiva se diz '
            '"Interdição Definitiva"; null se não diz.'
        )
    )
    atividade_interditada: TextoExtenso | None = Field(
        description='Atividade, obra ou empreendimento interditado.'
    )
    excecao_interdicao: TextoLongo | None = Field(
        description=(
            'O que continua permitido apesar da interdição (ex.: "exceto para uso '
            'humano e dessedentação animal" -> uso humano e dessedentação animal). '
            'Null se o texto não traz exceção.'
        )
    )
    condicao: TextoLongo | None = Field(
        description=(
            'Ato ou ação que encerra a interdição (ex.: "até a regularização no órgão '
            'ambiental" -> regularização no órgão ambiental; "até a obtenção da '
            'licença" -> obtenção da licença). Null se o texto não diz.'
        )
    )


class BemProdutoAutuado(BaseModel):
    """Bem ou produto citado num auto: apreendido, destruído ou inutilizado."""

    descricao: TextoMedio = Field(
        description=(
            'O que é o item, como está no texto, sem a quantidade (ex.: lenha de '
            'espécies nativas; motosserra STIHL modelo 051; caminhão Mercedes; '
            'carvão vegetal; Saruê (Didelphis aurita)).'
        )
    )
    quantidade: float | None = Field(
        description=(
            'Quantidade do item em número (ex.: "06 (seis)" -> 6; "6,29 ST" -> '
            '6.29). Null se o texto não informar.'
        )
    )
    unidade: TextoCurto | None = Field(
        description=(
            'Unidade da quantidade como está no texto (ex.: st; m³; MDC; kg; '
            'unidade; peças). Null se a quantidade não tem unidade.'
        )
    )
    valor_avaliado: float | None = Field(
        description=(
            'Valor em reais em que o item foi avaliado, em número (ex.: "avaliado em '
            'R$ 12.000,00" -> 12000). Null se o texto não informar.'
        )
    )
    identificacao: TextoLongo | None = Field(
        description=(
            'Placa, chassi, Renavam ou número de série do item, como está no texto. '
            'Null se não houver.'
        )
    )

    @field_validator('quantidade', 'valor_avaliado', mode='before')
    @classmethod
    def _numero(cls, valor):
        return normalizar_numero(valor)


class Exigencia(BaseModel):
    """Uma medida que o autuado deve cumprir, com o prazo dela."""

    descricao: TextoExtenso = Field(
        description=(
            'O que o autuado deve fazer, como está no texto (ex.: "apresentar o Plano '
            'de Recuperação de Áreas Degradadas"; "cercar a área").'
        )
    )
    prazo_dias: int | None = Field(
        description=(
            'Prazo em dias para cumprir esta medida (ex.: "prazo dez dias" -> 10; '
            '"no prazo de sessenta dias" -> 60; "imediato" -> 0). Não é o prazo para '
            'interpor recurso. Null se o texto não diz.'
        )
    )


DESCRICAO_EXIGENCIA = (
    'Cada medida que o autuado deve cumprir, na ordem do texto, com o seu prazo (ex.: '
    '"a) cercar a área (prazo dez dias); b) apresentar PRAD no prazo de sessenta '
    'dias" -> dois itens). Lista vazia se o texto não exige nada.'
)
DESCRICAO_NOTIFICACAO = (
    'Número do processo de notificação descumprida que deu origem ao auto, no padrão '
    'AAAA-NNNNNN/TEC/NOT-NNNN (ex.: "não atendimento à Notificação nº '
    '2018-003698/TEC/NOT-1040" -> 2018-003698/TEC/NOT-1040). Null se o texto não '
    'citar notificação.'
)
DESCRICAO_AREA_RESTRICAO_LEGAL_USO = (
    'Área com restrição legal de uso atingida, como está no texto: Área de '
    'Preservação Permanente com o corpo hídrico (ex.: APP - faixa marginal do Rio '
    'Formoso), unidade de conservação (ex.: Parque Estadual de Pituaçu), reserva '
    'legal ou terreno de marinha. Null se o texto não citar.'
)


class AutoAdvertencia(AutoInfracao):
    """Auto de infração de advertência (AIAD)."""

    exigencia: list[Exigencia] = Field(description=DESCRICAO_EXIGENCIA)
    nro_notificacao: TextoLongo | None = Field(description=DESCRICAO_NOTIFICACAO)


class AutoApreensao(AutoInfracao):
    """Auto de infração de apreensão (AIAP)."""

    bem_apreendido: list[BemProdutoAutuado] = Field(
        description=(
            'Cada bem apreendido: produto (madeira, lenha, carvão, areia), animal, '
            'equipamento (motosserra) ou veículo. Lista vazia se o texto não diz.'
        )
    )
    fiel_depositario: TextoMedio | None = Field(
        description=(
            'Quem ficou como fiel depositário dos bens, como está no texto (o próprio '
            'autuado, uma pessoa, uma delegacia). Null se o texto não diz.'
        )
    )
    destinacao: TextoLongo | None = Field(
        description=(
            'O que foi ou deve ser feito com os bens (ex.: doação; soltura; '
            'encaminhado ao CETAS; retido no pátio do INEMA). Null se o texto não '
            'diz.'
        )
    )


class AutoDestruicaoFornos(AutoInfracao):
    """Auto de destruição de fornos para produção de carvão vegetal (AIDF)."""

    qtd_fornos: int | None = Field(
        description=(
            'Quantidade de fornos destruídos (ex.: "02 (dois) fornos" -> 2; "um forno" '
            '-> 1). Null se o texto não diz.'
        )
    )
    tipo_forno: TextoCurto | None = Field(
        description='Tipo do forno (ex.: iglu; rabo-quente). Null se o texto não diz.'
    )
    capacidade_por_forno: float | None = Field(
        description=(
            'Capacidade de cada forno em metros de carvão (ex.: "capacidade para 05 '
            '(cinco) metros cada" -> 5). Null se o texto não diz.'
        )
    )
    situacao_forno: Literal['ativo', 'inativo'] | None = Field(
        description=(
            'ativo se os fornos estavam em atividade ou operando; inativo se o texto '
            'diz que estavam inativos ou desativados; null se não diz.'
        )
    )

    @field_validator('capacidade_por_forno', mode='before')
    @classmethod
    def _numero(cls, valor):
        return normalizar_numero(valor)


class AutoDestruicaoProdutos(AutoInfracao):
    """Auto de destruição ou inutilização de produtos (AIDP)."""

    produto_destruido: list[BemProdutoAutuado] = Field(
        description=(
            'Cada produto destruído ou inutilizado (ex.: 45 m³ de carvão vegetal). '
            'Lista vazia se o texto não diz.'
        )
    )


class AutoDemolicao(AutoInfracao):
    """Auto de infração de demolição (AIDM)."""

    obra_demolida: list[TextoMedio] = Field(
        description=(
            'Cada construção ou obra a demolir, como está no texto (ex.: "de casa, '
            'sanitário e fossa" -> casa; sanitário; fossa). Lista vazia se não diz.'
        )
    )
    area_restricao_legal_uso: TextoLongo | None = Field(
        description=DESCRICAO_AREA_RESTRICAO_LEGAL_USO
    )


class AutoEmbargo(AutoInfracao):
    """Auto de infração de embargo (AIEM)."""

    modalidade: Literal['temporario', 'definitivo'] | None = Field(
        description=(
            'temporario se o texto diz "Embargo Temporário"; definitivo se diz '
            '"Embargo Definitivo"; null se não diz.'
        )
    )
    objeto_embargado: TextoLongo | None = Field(
        description=(
            'Obra, atividade ou área embargada (ex.: obras de ampliação do '
            'empreendimento; perfuração de poços artesianos). Null se não diz.'
        )
    )
    area_restricao_legal_uso: TextoLongo | None = Field(
        description=DESCRICAO_AREA_RESTRICAO_LEGAL_USO
    )
    exigencia: list[Exigencia] = Field(description=DESCRICAO_EXIGENCIA)


class AutoMulta(AutoInfracao):
    """Auto de infração de multa (AIMU)."""

    valor_multa: float | None = Field(
        description=(
            'Valor da multa em reais, em número (ex.: "no valor de R$ 5.000,00 (cinco '
            'mil reais)" -> 5000). Na multa diária, o valor por dia. Null se não diz.'
        )
    )
    tipo_multa: Literal['simples', 'diaria'] | None = Field(
        description=(
            'diaria se a multa aplicada é diária; simples se o texto diz multa simples '
            'ou só traz o valor. "Poderá ser aplicada multa diária" é aviso, não a '
            'multa aplicada. Null se o texto não traz a multa.'
        )
    )
    reincidente: bool = Field(
        description=(
            'true se o texto diz que o autuado é reincidente ou "reincidiu"; false '
            'nos demais casos.'
        )
    )
    nro_notificacao: TextoLongo | None = Field(description=DESCRICAO_NOTIFICACAO)

    @field_validator('valor_multa', mode='before')
    @classmethod
    def _numero(cls, valor):
        return normalizar_numero(valor)


# Esquema pedido ao modelo para cada sigla_tipo do CERBERUS.
ESQUEMA_POR_SIGLA: dict[str, type[AutoInfracao]] = {
    'AIAD': AutoAdvertencia,
    'AIAP': AutoApreensao,
    'AIDF': AutoDestruicaoFornos,
    'AIDM': AutoDemolicao,
    'AIDP': AutoDestruicaoProdutos,
    'AIEM': AutoEmbargo,
    'AIIN': AutoInterdicao,
    'AIMU': AutoMulta,
}


def esquema_do_auto(sigla_tipo: str) -> type[AutoInfracao]:
    """Esquema de extração do auto pela sigla (``AIIN`` -> ``AutoInterdicao``)."""
    try:
        return ESQUEMA_POR_SIGLA[sigla_tipo.strip().upper()]
    except KeyError:
        raise ValueError(f'sigla de auto de infração desconhecida: {sigla_tipo!r}')
