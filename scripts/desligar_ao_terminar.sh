#!/usr/bin/env bash
# Desliga o computador (Windows, a partir do WSL) quando a extração com LLM terminar.
#
#   scripts/desligar_ao_terminar.sh               # aguarda e desliga
#   scripts/desligar_ao_terminar.sh --so-sucesso  # só desliga se terminou sem erro
#
# Acompanha o container de scripts/extrair_com_llm.sh. Considera que acabou quando ele
# fica parado por 3 verificações seguidas (o Docker reinicia o container após falha, com
# espera de até 1 min, então uma parada isolada não basta). Se ele foi interrompido com
# "extrair_com_llm.sh parar" (código 137/143), não desliga.
#
# Antes de desligar, o Windows avisa e espera 5 minutos. Para cancelar nesse intervalo:
#   shutdown.exe /a
#
# Deixe rodando num terminal aberto, ou em segundo plano:
#   nohup scripts/desligar_ao_terminar.sh > logs/desligar.log 2>&1 &

set -uo pipefail

CONTAINER=cerberus-extracao-llm
INTERVALO=60          # segundos entre verificações
PARADAS_SEGUIDAS=3    # verificações com o container parado para dar como encerrado
ESPERA_DESLIGAR=300   # segundos de aviso do Windows antes de desligar
SHUTDOWN=/mnt/c/Windows/System32/shutdown.exe

SO_SUCESSO=0
[ "${1:-}" = "--so-sucesso" ] && SO_SUCESSO=1

agora() { date '+%Y-%m-%d %H:%M:%S'; }

if [ ! -x "$SHUTDOWN" ]; then
    echo "Não encontrei $SHUTDOWN (este script desliga o Windows a partir do WSL)." >&2
    exit 1
fi
if ! docker inspect "$CONTAINER" >/dev/null 2>&1; then
    echo "Container '$CONTAINER' não existe. Inicie a extração antes." >&2
    exit 1
fi

echo "$(agora) Aguardando a extração ($CONTAINER) terminar..."
paradas=0
while true; do
    estado="$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}} {{.RestartCount}}' \
              "$CONTAINER" 2>/dev/null)" || estado="ausente"
    read -r status codigo reinicios <<<"$estado"

    if [ "$status" = "exited" ] || [ "$status" = "dead" ] || [ "$status" = "ausente" ]; then
        paradas=$((paradas + 1))
    else
        paradas=0
    fi
    [ "$paradas" -ge "$PARADAS_SEGUIDAS" ] && break
    sleep "$INTERVALO"
done

echo "$(agora) Extração terminou: status=$status código=${codigo:-?} reinícios=${reinicios:-?}"

if [ "$status" = "ausente" ]; then
    echo "O container sumiu (removido?). Não vou desligar."
    exit 1
fi
if [ "$codigo" = "137" ] || [ "$codigo" = "143" ]; then
    echo "Foi interrompida manualmente (parar). Não vou desligar."
    exit 0
fi
if [ "$codigo" != "0" ] && [ "$SO_SUCESSO" = "1" ]; then
    echo "Terminou com erro e foi pedido --so-sucesso. Não vou desligar."
    exit 1
fi

echo "$(agora) Desligando em $ESPERA_DESLIGAR s (cancele com: shutdown.exe /a)."
"$SHUTDOWN" /s /t "$ESPERA_DESLIGAR" /c "Extração do cerberus terminou (código $codigo)."
