import threading
import time as relogio
from datetime import date, time
from decimal import Decimal

import pytest

from cerberus.cli import criar_parser
from cerberus.db.auto_infracao import ENTIDADE_POR_SIGLA
from cerberus.db.dominio import TipoAto
from cerberus.extracao import llm
from cerberus.extracao.auto_infracao import (
    campos_no_limite,
    esquema_parcial,
    extrair_auto,
)
from cerberus.extracao.gravacao_auto_infracao import para_extracao
from cerberus.extracao.modelo_auto_infracao import ESQUEMA_POR_SIGLA
from cerberus.extracao.modelo_comum import LIMITE_EXTENSO, LIMITE_MEDIO, Endereco
from cerberus.extracao_autos_infracao import conforme_terminam, md5_do_texto

TEXTO = (
    'Aos 21 (vinte e um) dias do mês de agosto de 2014, o INEMA – Instituto do Meio '
    'Ambiente e Recursos Hídricos, através do seu técnico credenciado, aplica ao '
    'supraidentificado a penalidade de INTERDIÇÃO TEMPORÁRIA. A infração foi constatada '
    'no dia 07/08/2014 às 10h30, na Fazenda Riacho Dantas, sob as Coordenadas '
    'Geográficas DATUM SAD 69 S 15.71183°/W 41.09482°.'
)
ENDERECO = dict(
    localidade='Fazenda Riacho Dantas',
    logradouro=None,
    numero=None,
    complemento=None,
    bairro=None,
    rodovia=None,
    cep=None,
    municipio='Encruzilhada',
)
BEM = dict(
    descricao='carvão vegetal',
    quantidade='45',
    unidade='m³',
    valor_avaliado=None,
    identificacao=None,
)


def _llm_falso(esquema, instrucoes, texto):
    """Preenche os campos pedidos com valores plausíveis para cada tipo de campo."""
    valores = {}
    for nome, info in esquema.model_fields.items():
        anotacao = str(info.annotation)
        if nome == 'local_infracao':
            valores[nome] = ENDERECO
        elif nome == 'autuado':
            valores[nome] = dict(nome='Fulano de Tal', endereco=ENDERECO)
        elif nome == 'coordenada':
            valores[nome] = [
                dict(
                    latitude='S 15.71183°',
                    longitude='W 41.09482°',
                    fuso_utm=None,
                    tipo='ponto',
                    area=None,
                )
            ]
        elif nome == 'exigencia':
            valores[nome] = [dict(descricao='cercar a área', prazo_dias=10)]
        elif nome in ('bem_apreendido', 'produto_destruido'):
            valores[nome] = [BEM]
        elif nome == 'obra_demolida':
            valores[nome] = ['casa', 'fossa']
        elif anotacao.startswith('list'):
            valores[nome] = []
        elif info.annotation is bool:
            valores[nome] = False
        else:
            valores[nome] = None
    return esquema.model_validate(valores)


def test_uma_entidade_por_esquema():
    assert set(ENTIDADE_POR_SIGLA) == set(ESQUEMA_POR_SIGLA)
    assert TipoAto.__table__.schema == 'dominio'


@pytest.mark.parametrize('sigla', sorted(ESQUEMA_POR_SIGLA))
def test_para_extracao_todos_os_subtipos(sigla):
    resultado = extrair_auto(TEXTO, sigla, _llm_falso, 'qwen3:14b')
    extracao = para_extracao('0000001', sigla, resultado, md5_do_texto(TEXTO))

    assert extracao.processo_id == '0000001'
    assert extracao.sigla_tipo == sigla
    assert extracao.modelo == 'regex+qwen3:14b'
    assert 'dt_lavratura' in extracao.campos_regex
    assert 'conduta' in extracao.campos_llm
    assert extracao.resposta['pontos'].startswith('MULTIPOINT(')

    auto = extracao.auto
    assert type(auto) is ENTIDADE_POR_SIGLA[sigla]
    assert auto.sigla_tipo == sigla
    assert auto.dt_lavratura == date(2014, 8, 21)
    assert auto.hr_constatacao == time(10, 30)
    assert auto.orgao_autuante == 'INEMA'
    assert auto.sistema_referencia_espacial == 'SAD 69'
    assert auto.local_infracao.municipio == 'Encruzilhada'
    # o nome e o endereço do texto ficam no auto; a pessoa vem do CERBERUS
    assert auto.autuado_nome == 'Fulano de Tal'
    assert auto.autuados == []
    assert auto.endereco_autuado.localidade == 'Fazenda Riacho Dantas'
    assert auto.endereco_autuado is not auto.local_infracao
    assert auto.pontos is not None and auto.pontos.srid == 4674
    assert [(c.latitude, c.tipo) for c in auto.coordenada] == [('S 15.71183°', 'ponto')]

    exigencias = getattr(auto, 'exigencia', [])
    assert [(e.descricao, e.prazo_dias) for e in exigencias] == (
        [('cercar a área', 10)] if sigla in ('AIAD', 'AIEM') else []
    )
    bens = getattr(auto, 'bem_apreendido', None) or getattr(
        auto, 'produto_destruido', []
    )
    assert [b.quantidade for b in bens] == (
        [Decimal(45)] if sigla in ('AIAP', 'AIDP') else []
    )
    assert getattr(auto, 'obra_demolida', None) == (
        ['casa', 'fossa'] if sigla == 'AIDM' else None
    )
    assert getattr(auto, 'reincidente', None) == (False if sigla == 'AIMU' else None)
    if sigla == 'AIIN':
        assert auto.modalidade == 'temporaria'  # da regex


def test_sem_autuado_nem_local():
    def sem_nada(esquema, instrucoes, texto):
        dados = _llm_falso(esquema, instrucoes, texto).model_dump()
        dados.update(autuado=None, local_infracao=None)
        return esquema.model_validate(dados)

    resultado = extrair_auto(TEXTO, 'AIMU', sem_nada, 'qwen3:14b')
    auto = para_extracao('1', 'AIMU', resultado, 'x').auto
    assert auto.autuado_nome is None
    assert auto.endereco_autuado is None and auto.local_infracao is None


# --------------------------------------------------------------------------- paralelo


class _Contador:
    """Conta as chamadas em andamento e guarda o máximo simultâneo."""

    def __init__(self):
        self.trava = threading.Lock()
        self.agora = self.maximo = self.feitas = 0

    def __call__(self, item):
        with self.trava:
            self.agora += 1
            self.feitas += 1
            self.maximo = max(self.maximo, self.agora)
        relogio.sleep(0.02 if item % 3 else 0.05)  # termina fora de ordem
        with self.trava:
            self.agora -= 1
        return item * 10


@pytest.mark.parametrize('paralelo', [1, 2, 4])
def test_conforme_terminam_devolve_todos_e_respeita_o_limite(paralelo):
    contador = _Contador()
    resultados = list(conforme_terminam(contador, range(20), paralelo))
    assert sorted(resultados) == [i * 10 for i in range(20)]
    assert contador.maximo == paralelo  # usa todas as vagas e não passa delas


def test_conforme_terminam_nao_espera_o_lento():
    def tarefa(item):
        relogio.sleep(0.5 if item == 0 else 0.01)
        return item

    resultados = list(conforme_terminam(tarefa, range(8), 4))
    assert resultados[-1] == 0  # o primeiro auto, lento, não segura os outros
    assert sorted(resultados) == list(range(8))


def test_conforme_terminam_cancela_o_que_falta_ao_fechar():
    contador = _Contador()
    gerador = conforme_terminam(contador, range(1000), 4)
    assert len([next(gerador) for _ in range(3)]) == 3
    gerador.close()
    # só o que já estava pedido (a janela de 2 * paralelo) chega a rodar
    assert contador.feitas <= 3 + 2 * 4


def test_conforme_terminam_propaga_o_erro():
    def falha(item):
        if item == 5:
            raise ValueError('auto 5')
        return item

    with pytest.raises(ValueError, match='auto 5'):
        list(conforme_terminam(falha, range(10), 4))


def test_cli_paralelo():
    args = criar_parser().parse_args(['extrair'])
    assert args.paralelo == llm.PARALELO_PADRAO == 4
    assert criar_parser().parse_args(['extrair', '--paralelo', '1']).paralelo == 1


# --------------------------------------------------------------------------- limite de tamanho


def _strings_sem_limite(no, definicoes, caminho=''):
    """Nós ``string`` de texto livre (sem enum) sem ``maxLength`` no JSON Schema."""
    if '$ref' in no:
        return _strings_sem_limite(
            definicoes[no['$ref'].rsplit('/', 1)[-1]], definicoes, caminho
        )
    faltando = []
    if no.get('type') == 'string' and 'enum' not in no and 'maxLength' not in no:
        faltando.append(caminho)
    for alternativa in no.get('anyOf', []):
        faltando += _strings_sem_limite(alternativa, definicoes, caminho)
    if 'items' in no:
        faltando += _strings_sem_limite(no['items'], definicoes, caminho + '[]')
    for nome, filho in no.get('properties', {}).items():
        faltando += _strings_sem_limite(filho, definicoes, f'{caminho}.{nome}')
    return faltando


@pytest.mark.parametrize('sigla', sorted(ESQUEMA_POR_SIGLA))
def test_todo_texto_do_esquema_tem_tamanho_maximo(sigla):
    esquema = ESQUEMA_POR_SIGLA[sigla]
    parcial = esquema_parcial(esquema, frozenset(esquema.model_fields))
    for modelo in (esquema, parcial):
        json_schema = modelo.model_json_schema()
        assert _strings_sem_limite(json_schema, json_schema.get('$defs', {})) == []


def test_municipio_tem_o_limite_no_ramo_string():
    """A gramática do llama.cpp só respeita o maxLength dentro do ramo ``string``."""
    municipio = Endereco.model_json_schema()['properties']['municipio']
    assert {'type': 'string', 'maxLength': LIMITE_MEDIO} in municipio['anyOf']


def test_validacao_nao_corta_valor_longo():
    longo = 'x' * (LIMITE_EXTENSO + 10)
    assert Endereco(**{**ENDERECO, 'localidade': longo}).localidade == longo


def test_campos_no_limite():
    esquema = ESQUEMA_POR_SIGLA['AIMU']
    parcial = esquema_parcial(
        esquema, frozenset({'local_infracao', 'especie_citada', 'conduta'})
    )
    bruto = dict(
        local_infracao={**ENDERECO, 'municipio': 'Angical e Cotegipe (' * 20},
        especie_citada=['aroeira', 'y' * LIMITE_MEDIO],
        conduta='desmatar 86,67 ha',
    )
    assert campos_no_limite(parcial, bruto) == [
        'especie_citada[]',
        'local_infracao.municipio',
    ]


def test_extracao_com_campo_no_limite_ganha_alerta():
    def em_laco(esquema, instrucoes, texto):
        """JSON bruto, como o do Ollama: o validador de município não esconde o laço."""
        bruto = _llm_falso(esquema, instrucoes, texto).model_dump(mode='json')
        bruto['local_infracao']['municipio'] = 'Angical e Cotegipe (conforme) ' * 10
        return bruto

    resultado = extrair_auto(TEXTO, 'AIMU', em_laco, 'qwen3:14b')
    assert 'campo_no_limite:local_infracao.municipio' in resultado.alertas
    assert resultado.erro_llm is None
    assert extrair_auto(TEXTO, 'AIMU', _llm_falso, 'qwen3:14b').alertas == []


TEXTO_POLIGONAL = TEXTO + ' Poligonal (UTM): ' + ', '.join(
    f'({504000 + i}/{8657000 + i})' for i in range(74)
)


def test_pares_de_coordenadas():
    from cerberus.extracao.auto_infracao import pares_de_coordenadas

    assert pares_de_coordenadas(TEXTO_POLIGONAL) >= 74
    assert pares_de_coordenadas('R$ 90.000,00; CEP 47800-163; processo 0000344348') == 0
    assert pares_de_coordenadas("12°34'56\" S / 41°05'12\" W") == 1
    assert pares_de_coordenadas('-12,14638º/-45,91460º; -12,14580º/-45,91471º') == 2


def test_tokens_da_resposta_cresce_com_os_vertices_ate_o_contexto():
    from cerberus.extracao.auto_infracao import TOKENS_DA_RESPOSTA, tokens_da_resposta

    assert tokens_da_resposta(TEXTO) == TOKENS_DA_RESPOSTA
    muitos = tokens_da_resposta(TEXTO_POLIGONAL)
    assert muitos > TOKENS_DA_RESPOSTA
    assert muitos + len(TEXTO_POLIGONAL) / 1.7 <= 8192
    assert tokens_da_resposta(TEXTO_POLIGONAL, num_ctx=4096) < muitos


def test_chamada_ollama_passa_o_limite_do_auto(monkeypatch):
    from cerberus.extracao import auto_infracao

    pedidos = []

    class Cadeia:
        def __init__(self, num_predict):
            self.num_predict = num_predict

        def invoke(self, entrada):
            return {}

    def criar(esquema, instrucoes, **parametros):
        pedidos.append(parametros['num_predict'])
        return Cadeia(parametros['num_predict'])

    monkeypatch.setattr(llm, 'criar_extrator', criar)
    chamar = auto_infracao.chamada_ollama('m', 'http://x')
    chamar(object, 'i', TEXTO)
    chamar(object, 'i', TEXTO)  # mesma cadeia
    chamar(object, 'i', TEXTO_POLIGONAL)
    assert pedidos == [1500, auto_infracao.tokens_da_resposta(TEXTO_POLIGONAL, 'i')]
    chamar_fixo = auto_infracao.chamada_ollama('m', 'http://x', num_predict=900)
    chamar_fixo(object, 'i', TEXTO_POLIGONAL)
    assert pedidos[-1] == 900


def test_resposta_cortada_nao_e_falha_do_ollama():
    def cortada(esquema, instrucoes, texto):
        return {'conduta': 'desmatar'}  # JSON consertado pelo LangChain, sem o resto

    resultado = extrair_auto(TEXTO, 'AIMU', cortada, 'qwen3:14b')
    assert resultado.erro_llm and not resultado.falha_no_ollama
    assert resultado.modelo == 'regex'


def test_ollama_fora_do_ar_e_falha_do_ollama():
    def fora(esquema, instrucoes, texto):
        raise ConnectionError('Connection refused')

    resultado = extrair_auto(TEXTO, 'AIMU', fora, 'qwen3:14b')
    assert resultado.erro_llm and resultado.falha_no_ollama


def test_erro_da_resposta():
    from cerberus.extracao.auto_infracao import erro_da_resposta

    class ResponseError(Exception):
        pass

    assert erro_da_resposta(ResponseError('prediction aborted, token repeat limit reached'))
    assert not erro_da_resposta(ResponseError('model not found'))
    assert not erro_da_resposta(TimeoutError())


TEXTO_UTM_SEM_SISTEMA = (
    'Aos 21 (vinte e um) dias do mês de agosto de 2014, o INEMA aplica ao '
    'supraidentificado a penalidade de INTERDIÇÃO TEMPORÁRIA, na área delimitada pelos '
    'vértices 8783301,24/519525,24; 8783281,01/519503,09; 8783238,87/519508,58 e '
    '8783191,01/519440,77.'
)


def _llm_utm_sem_sistema(esquema, instrucoes, texto):
    """O LLM copia os vértices UTM, sem fuso, sem sistema e sem município."""
    def vertice(y, x):
        return dict(latitude=y, longitude=x, fuso_utm=None, tipo='vertice', area=1)

    dados = _llm_falso(esquema, instrucoes, texto).model_dump()
    return dados | dict(
        local_infracao=None,
        coordenada=[
            vertice('8783301,24', '519525,24'),
            vertice('8783281,01', '519503,09'),
            vertice('8783238,87', '519508,58'),
            vertice('8783191,01', '519440,77'),
        ],
    )


def test_extracao_infere_o_sistema_pelo_municipio_do_cerberus():
    resultado = extrair_auto(
        TEXTO_UTM_SEM_SISTEMA, 'AIIN', _llm_utm_sem_sistema, 'qwen3:14b',
        municipio_cerberus='Santa Rita de Cássia',
    )
    extracao = para_extracao(
        '0000001', 'AIIN', resultado, md5_do_texto(TEXTO_UTM_SEM_SISTEMA)
    )
    assert extracao.resposta['sistema_referencia_inferido'] is True
    auto = extracao.auto
    assert auto.sistema_referencia_espacial == 'SIRGAS 2000'
    assert auto.sistema_referencia_inferido is True
    assert (auto.fuso_utm, auto.fuso_utm_origem) == (23, 'municipio_cerberus')
    assert auto.poligonos is not None

    sem_municipio = extrair_auto(
        TEXTO_UTM_SEM_SISTEMA, 'AIIN', _llm_utm_sem_sistema, 'qwen3:14b'
    )
    assert sem_municipio.auto.poligonos is None
    assert not sem_municipio.auto.sistema_referencia_inferido
