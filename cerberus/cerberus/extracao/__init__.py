"""Extração de variáveis estruturadas do ``texto_auto_infracao`` do CERBERUS.

Sem conexão com o banco e sem efeito no import. Organização:

- ``normalizacao``: regras que padronizam valores escritos no texto (processo, data,
  hora, CEP, sistema de referência, município).
- ``utils_geo``: leitura de coordenadas em graus e UTM, conversão com o pyproj e a
  lista dos municípios da Bahia.
- ``modelo_comum``: os esquemas Pydantic comuns (endereço, pessoa, par de coordenadas).
- ``modelo_auto_infracao``: os esquemas dos autos de infração: o auto comum
  (``AutoInfracao``), os de cada subtipo (interdição, multa, advertência, apreensão,
  embargo, demolição, destruição de fornos e de produtos) e ``esquema_do_auto``, que
  escolhe o esquema pela ``sigla_tipo``.
- ``regex_auto_infracao``: os campos que o texto escreve de forma mecânica (lavratura,
  órgão, constatação, datum, gravidade, lacre, modalidade, valor da multa,
  notificação), lidos sem o LLM e só quando a leitura é segura.
- ``llm``: a cadeia do LangChain com o Ollama local (``criar_extrator``).
- ``auto_infracao``: ``extrair_auto``, que junta as duas: a regex primeiro e o LLM só
  para os campos que ela não leu (``esquema_parcial``).
- ``gravacao_auto_infracao``: converte o resultado nas entidades do esquema
  ``auto_infracao`` (``cerberus.db.auto_infracao``), campo na coluna de mesmo nome.

Um texto é um auto, de tipo conhecido, e o que já está nas colunas do CERBERUS (número,
tipo, fundamento legal) não é pedido ao modelo.

Origem: o pacote começou como cópia da extração do projeto ``diario_oficial`` (autos
publicados no DOE). Os campos, regras e instruções partem dos textos de
``texto_auto_infracao``; a organização do banco (esquema ``auto_infracao``, entidade
por subtipo, pessoa, endereço, views) segue a do ``diario_oficial``.
"""
