"""Cadeia do LangChain que extrai um esquema Pydantic de um texto com o Ollama local.

A configuração começou como a do projeto ``diario_oficial``, mas segue independente:
ajuste-a aos textos do CERBERUS sem levar a mudança para lá.
"""

import os

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from pydantic import BaseModel

MODELO_PADRAO = os.getenv('OLLAMA_MODELO', 'qwen3:14b')
BASE_URL_PADRAO = os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')
# autos enviados ao mesmo tempo; o servidor precisa de OLLAMA_NUM_PARALLEL >= este valor
PARALELO_PADRAO = int(os.getenv('OLLAMA_PARALELO', '4'))


def criar_extrator(
    esquema: type[BaseModel],
    instrucoes: str,
    modelo: str = MODELO_PADRAO,
    base_url: str = BASE_URL_PADRAO,
    num_ctx: int = 8192,
    temperature: float = 0.0,
    top_k: int = 10,
    top_p: float = 0.5,
    repeat_penalty: float = 1.0,
    num_predict: int = 1500,
    seed: int = 42,
    reasoning: bool = False,
) -> Runnable:
    """Prompt + ChatOllama com saída presa a ``esquema``; devolve o JSON (``dict``).

    ``instrucoes`` vai como mensagem de sistema e o texto do auto entra na variável
    ``{trecho}`` da mensagem do usuário. O esquema vira o ``format`` do Ollama e a
    geração fica presa à gramática do JSON.

    Os padrões são para cópia fiel, não para texto criativo:

    - ``temperature=0`` e ``seed`` fixa: a mesma entrada dá a mesma saída.
    - ``repeat_penalty=1.0`` desliga a penalidade de repetição: copiar é repetir tokens
      do texto e, com a penalidade, o modelo troca dígitos de coordenadas e documentos.
    - ``num_predict`` limita a resposta para o modelo não entrar em laço gerando
      coordenadas ou espécies sem fim. Nas respostas válidas do ``qwen3:14b`` a
      mediana é ~320 tokens; laços chegavam a 4.096 e seguravam a vaga por ~6 min.
      Os 1.500 daqui são o padrão: autos com polígonos de dezenas de vértices
      precisam de mais, e ``auto_infracao.chamada_ollama`` passa o limite de cada
      auto (``tokens_da_resposta``).
    - ``reasoning=False`` desliga o raciocínio dos modelos que o têm (Qwen3): ligado,
      o modelo gasta o ``num_predict`` pensando e o JSON sai cortado.
    """
    from langchain_ollama import ChatOllama

    llm = ChatOllama(
        model=modelo,
        base_url=base_url,
        num_ctx=num_ctx,
        temperature=temperature,
        top_k=top_k,
        top_p=top_p,
        repeat_penalty=repeat_penalty,
        num_predict=num_predict,
        seed=seed,
        mirostat=0,
        reasoning=reasoning,
    )
    prompt = ChatPromptTemplate.from_messages(
        [('system', instrucoes), ('human', 'Texto do auto de infração:\n{trecho}')]
    )
    # O dicionário do esquema (e não a classe) manda o mesmo ``format`` ao Ollama, mas a
    # cadeia devolve o JSON bruto: quem chama valida, depois de conferir os tamanhos.
    return prompt | llm.with_structured_output(
        esquema.model_json_schema(), method='json_schema'
    )
