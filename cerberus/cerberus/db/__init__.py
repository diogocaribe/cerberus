"""Modelo físico dos bancos do projeto, com SQLAlchemy.

Sem efeito no import. Organização:

- ``conexao``: conexão com o banco de origem CERBERUS (SQL Server).
- ``base``: ``Base`` declarativa, os esquemas e o ``SRID`` (SIRGAS 2000) do banco de
  destino (PostGIS).
- ``silver``: os dados brutos do CERBERUS, carregados pelo ETL (``auto_infracao``,
  ``auto_infracao_coordenada``, ``cliente``, ``processo_cliente``, ``etl_execucao``).
- ``dominio``: as tabelas de lookup (``tipo_ato``), preenchidas por migração.
- ``auto_infracao``: o esquema ``auto_infracao``, com os autos estruturados a partir do
  ``texto_auto_infracao`` (regex + LLM): a ``extracao``, o auto comum e uma tabela
  por subtipo (``ENTIDADE_POR_SIGLA``), os autuados (``pessoa``, ``autuado``), o
  endereço e as tabelas filhas.
- ``versionamento`` e ``migracoes/``: as migrações do Alembic. Toda mudança nos modelos
  vira uma migração (``python -m cerberus.cli db revisao -m "..."``).

Toda tabela e toda coluna têm ``comment=`` (vira COMMENT ON no banco); o teste
``tests/test_comentarios.py`` falha se faltar algum.
"""
