# cerberus

Ambiente Docker para acesso ao banco do **CERBERUS** (SQL Server, autenticação SQL).

## Configuração

```bash
cp .env.example .env   # preencha DB_USER / DB_PASSWORD
docker compose build
```

## Driver

O servidor é antigo, então o padrão é o **FreeTDS** (`DB_DRIVER=FreeTDS`).
Ajuste `DB_TDS_VERSION` conforme a versão do SQL Server:
`7.1` = 2000, `7.2` = 2005, `7.3` = 2008, `7.4` = 2012+.
Para SQL Server 2012+ também dá para usar `DB_DRIVER=ODBC Driver 18 for SQL Server`.

Com servidor antigo, prefira `get_connection()` (pyodbc puro); o SQLAlchemy
pode falhar em consultas internas que só existem a partir do SQL Server 2005.

## Uso

```bash
# teste de conexão
docker compose run --rm cerberus

# shell Python dentro do container
docker compose run --rm cerberus python
>>> from cerberus.db.conexao import get_engine
>>> import pandas as pd
>>> pd.read_sql("SELECT TOP 10 name FROM sys.tables", get_engine())

# cliente interativo FreeTDS
docker compose run --rm cerberus bash -c \
  'tsql -H $DB_HOST -p $DB_PORT -U $DB_USER -P "$DB_PASSWORD" -D $DB_NAME'
```

O servidor só é acessível pela rede interna/VPN.
No WSL2, se a VPN estiver conectada no Windows e o host não responder, ative o
modo de rede espelhado em `%UserProfile%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
```

e rode `wsl --shutdown`.

## ETL dos Autos de Infração → PostGIS

O destino é o container `postgres` (PostGIS 18-3.6) já existente, acessado pela
rede docker externa `inema`, no banco `cerberus` com o usuário `cerberus`
(credenciais `PG_*` no `.env`). Preparação única, como superusuário:

```bash
docker exec -it postgres psql -U postgres -c "CREATE ROLE cerberus LOGIN PASSWORD '...'"
docker exec -it postgres psql -U postgres -c "CREATE DATABASE cerberus OWNER cerberus"
docker exec -it postgres psql -U postgres -d cerberus -c "CREATE EXTENSION postgis"
```

```bash
docker compose run --rm cerberus python -m cerberus.cli etl --dry-run  # só extrai
docker compose run --rm cerberus python -m cerberus.cli etl            # carga
```

A rotina aplica as migrações pendentes do banco (ver *Versionamento do banco*) e faz
upsert idempotente: insere/atualiza por chave e remove o que deixou de existir na
origem (autos excluídos).

| Tabela | Conteúdo |
|---|---|
| `silver.auto_infracao` | um registro por auto (8 tipos); `geom` MultiPoint SIRGAS 2000 (4674), NULL sem coordenada |
| `silver.auto_infracao_coordenada` | pontos da tabela `COORDENADAS`, valor original + corrigido e `situacao` |
| `silver.cliente` | clientes do CERBERUS (`CLIENTE`) ligados a autos, com CPF/CNPJ como estão |
| `silver.processo_cliente` | vínculo auto x cliente (`PROCESSO_CLIENTE`); `gerador_acao` falso = autuado, verdadeiro = quem gerou o processo (o cliente "CRA") |
| `silver.etl_execucao` | histórico de execuções |

Coordenadas fora da Bahia são corrigidas quando possível (sinal trocado,
separador decimal perdido, lat/long invertidas → `corrigida`); as
irrecuperáveis ficam com `situacao = 'invalida'` e sem geometria.

## Versionamento do banco

Os esquemas `silver`, `dominio` e `auto_infracao` são versionados com o Alembic. As migrações ficam em
`cerberus/cerberus/db/migracoes/versions` e a versão aplicada em
`public.alembic_version`. `etl` e `extrair` aplicam as pendentes antes de gravar; para
rodar à parte:

```bash
docker compose run --rm cerberus python -m cerberus.cli db status      # versão do banco e a última
docker compose run --rm cerberus python -m cerberus.cli db atualizar   # aplica as pendentes
docker compose run --rm cerberus python -m cerberus.cli db verificar   # modelos x migrações
docker compose run --rm cerberus python -m cerberus.cli db historico
docker compose run --rm cerberus python -m cerberus.cli db voltar -1   # desfaz a última
```

Toda tabela, coluna e view tem comentário (`COMMENT ON`), visível no DBeaver e no
`\d+` do psql. Nas tabelas, ele vem do `comment=` dos modelos, e
`tests/test_comentarios.py` falha se faltar algum. Nas views, é escrito na migração:
quem recriar uma view precisa comentá-la de novo (ver `comentar_views` na `0007`).

Para mudar uma tabela: altere o modelo em `cerberus/cerberus/db/`, gere a migração
(com o banco em dia) e revise o arquivo antes de aplicar:

```bash
docker compose run --rm cerberus python -m cerberus.cli db revisao -m "o que muda"
```

A `0001` é a linha de base (o antigo `sql/postgis/schema.sql`) e é idempotente: num
banco carregado antes do versionamento, só renomeia o schema antigo `cerberus` para
`silver` e cria o que faltar, sem perder dados. A `0004` cria o esquema
`auto_infracao` e move para ele as extrações que estavam em
`silver.auto_infracao_extracao*` (o downgrade as devolve). A `0005` move o tipo de auto
para `dominio.tipo_ato`; a `0006`, os autuados para o cadastro do CERBERUS. A extensão PostGIS precisa já existir
(criada pelo superusuário, como acima).

## Extração do texto dos autos (regex + LLM)

O banco tem três esquemas:

- **`silver`**: os dados brutos do CERBERUS, como o ETL carrega (`auto_infracao`,
  `auto_infracao_coordenada`, `cliente`, `processo_cliente`, `etl_execucao`).
- **`dominio`**: tabelas de lookup, como no `diario_oficial`. `dominio.tipo_ato`
  (`id`, `nome`, `sigla`) vem dos tipos de processo que o ETL carrega
  (`silver.auto_infracao.sigla_tipo` e `tipo_auto`).
- **`auto_infracao`**: os autos estruturados a partir do `texto_auto_infracao`,
  organizados como no projeto `diario_oficial` (campo do esquema Pydantic = coluna de
  mesmo nome; objeto aninhado = tabela com FK; lista de objetos = tabela filha). Rode
  depois do ETL.

| Tabela (`auto_infracao.*`) | Conteúdo |
|---|---|
| `extracao` | controle, uma por auto do `silver` (`processo_id`): `sigla_tipo`, `modelo`, `texto_md5`, `resposta` (JSON), `campos_regex`, `campos_llm`, `erro_llm`, `alertas` |
| `auto_infracao` | campos comuns: tipo (`tipo_ato_id` e `sigla_tipo`, presos juntos a `dominio.tipo_ato`), órgão, lavratura, conduta, constatação, datum (`sistema_referencia_espacial`, com `sistema_referencia_inferido`, `fuso_utm` e `fuso_utm_origem`), área, gravidade, lacres, espécies, `autuado_nome` (o nome como está no texto), `pontos` (MultiPoint) e `poligonos` (MultiPolygon) em SIRGAS 2000 |
| `auto_<subtipo>` | campos próprios do subtipo; PK = FK para `auto_infracao.id` |
| `pessoa` | autuado, vindo do cadastro de clientes do CERBERUS: único pelo CPF/CNPJ válido (só dígitos, dígitos verificadores conferidos); sem documento válido, um por `cliente_id` |
| `autuado` | auto x pessoa (um auto pode ter mais de um autuado) |
| `endereco` | do autuado (`endereco_autuado_id`) e local da infração (`local_infracao_id`) |
| `coordenada_extraida` | os pares como estão no texto (`tipo`, `fuso_utm`, `area`) |
| `exigencia` | exigências da advertência e do embargo |
| `bem_produto_autuado` | bens apreendidos (AIAP) e produtos destruídos (AIDP) |

| Sigla | Tabela do subtipo | Campos próprios |
|---|---|---|
| AIAD | `auto_advertencia` | `nro_notificacao` (exigências em `exigencia`) |
| AIAP | `auto_apreensao` | `fiel_depositario`, `destinacao` (bens em `bem_produto_autuado`) |
| AIDF | `auto_destruicao_fornos` | `qtd_fornos`, `tipo_forno`, `capacidade_por_forno`, `situacao_forno` |
| AIDM | `auto_demolicao` | `obra_demolida[]`, `area_restricao_legal_uso` |
| AIDP | `auto_destruicao_produtos` | — (produtos em `bem_produto_autuado`) |
| AIEM | `auto_embargo` | `modalidade`, `objeto_embargado`, `area_restricao_legal_uso` (exigências em `exigencia`) |
| AIIN | `auto_interdicao` | `modalidade`, `atividade_interditada`, `excecao_interdicao`, `condicao` |
| AIMU | `auto_multa` | `valor_multa`, `tipo_multa`, `reincidente`, `nro_notificacao` |

Para consultar, use as **views**, uma linha por auto: `auto_infracao.vw_auto_infracao`
(campos comuns, autuado, endereços em texto, geometria e os dados do processo no
CERBERUS: número, formação, município, SEI, fundamento legal) e uma
`vw_<tabela do subtipo>` por subtipo (`vw_auto_multa`...), que é `vw_auto_infracao`
mais as colunas do subtipo, com exigências e bens juntos em texto. As views não trazem
o controle da extração (`modelo`, `erro_llm`, `alertas`, `extraido_em`: estão em
`auto_infracao.extracao`), nem a quantidade de autuados ou o `codigo_ibge` (que está
em `silver.auto_infracao`). As views de subtipo
dependem de `vw_auto_infracao`: mudar uma coluna dela exige apagar e recriar todas.

**Autuados.** Não vêm do texto: vêm do CERBERUS (`silver.processo_cliente` com
`gerador_acao` falso e `silver.cliente`). A função
`auto_infracao.sincronizar_autuados(processo_id)` monta `pessoa` e `autuado`; a
extração a chama para cada auto que grava, e o ETL, para todos (`NULL`). O LLM só lê o
nome que o texto traz (`autuado_nome`, sem documento); se ele não bater com o de
nenhum autuado do CERBERUS (as palavras de um contidas no outro, ou similaridade de
trigramas ≥ 0,4), a extração ganha o alerta `autuado_diferente_do_cerberus`. Nas views:
`autuados`, `autuados_documento` e `qtd_autuados`.

**Vértices fora de ordem.** Há textos que listam os vértices de uma área fora da ordem
do contorno, e ligados nessa ordem os lados se cruzam. O texto não numera os vértices,
então, quando isso acontece, o polígono é montado na ordem de menor perímetro (que
nunca se cruza) e a extração ganha o alerta `vertices_reordenados`. Polígonos que não se
cruzam ficam na ordem do texto. `coordenada_extraida` guarda sempre a ordem do texto.
**UTM sem sistema de referência.** Par UTM sem fuso no texto tem o fuso estimado, nesta
ordem: por um par em graus do mesmo auto; pelo município do local da infração (texto)
ou, se ele não resolver, pelo do processo no CERBERUS (o fuso em que todos os pares
caem a até 50 km além do raio do município, com os centros e raios da malha do IBGE
em `extracao/centro_municipios_ba.py`); pelo único fuso em que os pares caem na Bahia.
Se o texto não informa o datum, o sistema é inferido como SIRGAS 2000 naquele fuso: o
datum não dá para tirar do município (SAD 69 e SIRGAS 2000 diferem em dezenas de
metros). O auto guarda `sistema_referencia_inferido`, `fuso_utm` e `fuso_utm_origem`
(`texto`, `coordenada_em_graus`, `municipio_infracao`, `municipio_cerberus` ou
`limite_da_bahia`), também nas views.

Para refazer `pontos`, `poligonos`, o fuso e o sistema inferido das extrações já
gravadas (sem chamar o LLM), com a extração parada:

```bash
docker compose run --rm cerberus python -m cerberus.cli recalcular-geometrias --dry-run
docker compose run --rm cerberus python -m cerberus.cli recalcular-geometrias
```

Apagar um auto do `silver` (sumiu da origem) apaga a `extracao`, e com ela o auto,
o subtipo, as filhas e os vínculos com os autuados. Os triggers apagam os endereços do
auto apagado e a pessoa que fica sem nenhum auto.

```bash
docker compose run --rm cerberus python -m cerberus.cli extrair --sem-llm  # só regex (~1 min)
docker compose run --rm cerberus python -m cerberus.cli extrair            # regex + LLM
docker compose run --rm cerberus python -m cerberus.cli extrair --sigla AIMU --limite 20 --dry-run
```

Para a extração completa com o LLM (dias de execução), use o script, que roda em
segundo plano, grava o log em `logs/` e retoma de onde parou:

```bash
scripts/extrair_com_llm.sh          # inicia ou retoma
scripts/extrair_com_llm.sh status   # andamento por tipo de auto
scripts/extrair_com_llm.sh log      # acompanha o log
scripts/extrair_com_llm.sh parar
```

`python -m cerberus.cli --help` (e `etl --help`, `extrair --help`)
lista as opções.
O `cli.py` só trata argumentos e saída na tela; a extração fica no pacote
`cerberus.extracao`, que não executa nada sozinho. Os modelos do banco ficam em
`cerberus.db.silver` e `cerberus.db.auto_infracao`; a conversão do resultado nas
entidades, em `cerberus.extracao.gravacao_auto_infracao`.

1. **Regex** (`extracao/regex_auto_infracao.py`) lê os campos de redação mecânica:
   data de lavratura, órgão autuante, data e hora da constatação, datum, gravidade,
   lacres, modalidade (AIIN/AIEM), valor da multa (AIMU) e notificação (AIAD/AIMU).
   Só devolve valor quando a leitura é segura; ambiguidades (duas constatações com
   datas diferentes, duas modalidades, dois datums) ficam em branco.
2. **LLM** (Ollama, `OLLAMA_MODELO`, padrão `qwen3:14b`) recebe o esquema do subtipo
   reduzido ao que a regex não leu: conduta, local, autuado, coordenadas, espécies,
   área, exigências, bens, tipo de multa, reincidência etc. O esquema vai no `format`
   do Ollama, que o usa só como gramática: as descrições dos campos não chegam ao
   modelo, só as instruções do sistema (`instrucoes()` em `extracao/auto_infracao.py`).
   Todo campo de texto tem tamanho máximo na gramática (`TextoCurto` a `TextoExtenso`
   em `extracao/modelo_comum.py`), para um laço do modelo (a mesma frase repetida até o
   fim da resposta) parar em segundos.

Cada `extracao` guarda de onde veio cada campo (`campos_regex`, `campos_llm`), o modelo
(`regex` ou `regex+<modelo>`), o `erro_llm` e `alertas` de incoerência do próprio texto
(lavratura a mais de um ano da formação do processo; constatação depois da lavratura)
e `campo_no_limite:<campo>` quando um valor do modelo chegou ao tamanho máximo (quase
sempre laço cortado: o valor está truncado e precisa de revisão).
A execução é incremental: só refaz auto novo, texto alterado ou extração feita por
outro modelo — então `--sem-llm` agora e o LLM depois completa o que falta. Se o Ollama
falhar 5 vezes seguidas, a execução para.

`--paralelo N` (`OLLAMA_PARALELO`, padrão 4) envia N autos ao Ollama ao mesmo tempo; a
gravação continua na ordem, numa thread só. O servidor precisa atender N juntos: suba o
container `ollama` com `OLLAMA_NUM_PARALLEL=4`, `OLLAMA_FLASH_ATTENTION=1` e
`OLLAMA_KV_CACHE_TYPE=q8_0` (o `qwen3:14b` com 4 vagas ocupa ~11,5 GB de VRAM). Numa GPU
de 16 GB, 4 vagas extraíram ~2,6 vezes mais autos por hora que uma.
