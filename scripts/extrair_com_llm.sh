#!/usr/bin/env bash
# Extração completa do texto_auto_infracao com regex + LLM (Ollama), em segundo plano.
#
#   scripts/extrair_com_llm.sh                  # inicia (ou retoma) todos os autos
#   scripts/extrair_com_llm.sh --sigla AIMU     # só um tipo (repetível); demais opções
#   scripts/extrair_com_llm.sh --limite 500     #   de "cli extrair --help" passam direto
#   scripts/extrair_com_llm.sh status           # andamento no banco e fim do log
#   scripts/extrair_com_llm.sh log              # acompanha o log (Ctrl+C só sai do log)
#   scripts/extrair_com_llm.sh parar            # interrompe; rodar de novo continua
#
# A extração é incremental: grava auto a auto e só refaz o que falta (auto sem extração,
# texto mudado ou extraído por outro modelo), então parar e iniciar de novo continua de
# onde parou. Se o Ollama falhar 5 vezes seguidas, a execução sai com erro e o Docker
# a reinicia (até 20 vezes); o mesmo vale se o WSL/Docker cair. Se esgotar, veja o log,
# corrija e inicie de novo.
#
# Requer os containers "postgres" e "ollama" na rede docker "inema" e o modelo de
# OLLAMA_MODELO (.env, padrão qwen3:14b) baixado no Ollama.

set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RAIZ"

CONTAINER=cerberus-extracao-llm
PASTA_LOG="$RAIZ/logs"
MODELO="$(grep -E '^OLLAMA_MODELO=' .env 2>/dev/null | cut -d= -f2- || true)"
MODELO="${MODELO:-qwen3:14b}"

rodando() {
    [ -n "$(docker ps -q --filter "name=^${CONTAINER}$")" ]
}

ultimo_log() {
    ls -1t "$PASTA_LOG"/extracao_llm_*.log 2>/dev/null | head -1
}

status() {
    if rodando; then
        echo "Extração RODANDO (container $CONTAINER," \
             "reinícios: $(docker inspect -f '{{.RestartCount}}' "$CONTAINER"))."
    else
        echo "Extração parada."
    fi
    echo
    docker exec postgres psql -U cerberus -d cerberus -P pager=off -c "
        SELECT a.sigla_tipo,
               count(*)                                              AS autos_com_texto,
               count(e.processo_id) FILTER (WHERE e.modelo = 'regex+${MODELO}'
                                              AND e.erro_llm IS NULL) AS com_llm,
               count(e.processo_id) FILTER (WHERE e.erro_llm IS NOT NULL) AS erro_llm,
               count(*) - count(e.processo_id) FILTER (WHERE e.modelo = 'regex+${MODELO}')
                                                                     AS faltam
          FROM silver.auto_infracao a
          LEFT JOIN auto_infracao.extracao e USING (processo_id)
         WHERE length(a.texto_auto_infracao) >= 80
         GROUP BY ROLLUP (a.sigla_tipo)
         ORDER BY a.sigla_tipo NULLS LAST"
    local log
    log="$(ultimo_log)"
    if [ -n "$log" ]; then
        echo "Log: $log"
        grep -E 'autos a extrair|autos \(|WARNING|ERROR|resumo|Traceback|RuntimeError' "$log" \
            | tail -5 | cut -c1-250
    fi
}

verificar_requisitos() {
    for c in postgres ollama; do
        if [ -z "$(docker ps -q --filter "name=^${c}$")" ]; then
            echo "Container '$c' não está rodando. Suba-o antes (docker start $c)." >&2
            exit 1
        fi
    done
    if ! docker exec ollama ollama list | awk 'NR>1 {print $1}' | grep -qx "$MODELO"; then
        echo "Modelo '$MODELO' não está no Ollama. Baixe com:" >&2
        echo "  docker exec ollama ollama pull $MODELO" >&2
        exit 1
    fi
}

iniciar() {
    if rodando; then
        echo "Já existe uma extração rodando. Use '$0 status' ou '$0 log'."
        exit 1
    fi
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    verificar_requisitos

    mkdir -p "$PASTA_LOG"
    local nome_log="extracao_llm_$(date +%Y%m%d_%H%M%S).log"

    docker compose build -q cerberus
    # Mesma configuração do serviço "cerberus" do docker-compose.yml, mas com
    # "docker run" para poder ter restart policy ("compose run" não aceita):
    # se o WSL/Docker cair ou a extração sair com erro (ex.: Ollama ainda
    # subindo), o container volta sozinho e continua de onde parou. Ao terminar
    # com sucesso (código 0) ou com "parar", ele não reinicia.
    # O diretório do projeto é montado em /app, então o log fica em ./logs;
    # "tee -a" para cada reinício acrescentar ao mesmo log.
    docker run -d --name "$CONTAINER" \
        --restart on-failure:20 \
        --env-file .env \
        -e PYTHONPATH=/app/cerberus -e PG_HOST=postgres -e PG_PORT=5432 \
        --add-host host.docker.internal:host-gateway \
        -v "$RAIZ":/app -w /app \
        --network inema \
        cerberus:latest \
        bash -c "set -o pipefail; python -m cerberus.cli extrair $* 2>&1 \
                 | tee -a /app/logs/$nome_log" >/dev/null

    echo "Extração iniciada em segundo plano (modelo $MODELO)."
    echo "  log:        logs/$nome_log"
    echo "  andamento:  $0 status"
    echo "  acompanhar: $0 log"
    echo "  parar:      $0 parar   (rodar de novo continua de onde parou)"
}

case "${1:-}" in
    status) status ;;
    log)
        log="$(ultimo_log)"
        [ -n "$log" ] || { echo "Nenhum log em $PASTA_LOG."; exit 1; }
        tail -f "$log"
        ;;
    parar)
        if rodando; then
            docker stop "$CONTAINER" >/dev/null
            echo "Extração interrompida. Os autos já extraídos ficam gravados."
        else
            echo "Nenhuma extração rodando."
        fi
        ;;
    -h|--help|help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//' ;;
    *) iniciar "$@" ;;
esac
