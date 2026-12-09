"""Linha de comando do cerberus: banco, ETL dos autos e extração do ``texto_auto_infracao``.

    python -m cerberus.cli db atualizar                 # aplica as migrações pendentes
    python -m cerberus.cli db revisao -m "mensagem"     # nova migração (autogerada)
    python -m cerberus.cli db status                    # versão do banco e a última

    python -m cerberus.cli etl                          # CERBERUS -> silver.auto_infracao
    python -m cerberus.cli etl --dry-run                # só extrai/transforma e resume
    python -m cerberus.cli extrair                      # regex + LLM, grava no banco
    python -m cerberus.cli extrair --sem-llm            # só a regex (rápido)
    python -m cerberus.cli extrair --sigla AIMU --limite 20 --dry-run
    python -m cerberus.cli extrair --paralelo 1        # um auto por vez no Ollama
    python -m cerberus.cli recalcular-geometrias       # refaz pontos/poligonos, sem LLM

Rode ``etl`` antes de ``extrair``: ele lê ``silver.auto_infracao``.
``etl`` e ``extrair`` aplicam as migrações pendentes antes de gravar.

Aqui ficam só os argumentos, o log e o que se imprime na tela. A extração em si está no
pacote ``cerberus.extracao`` (esquemas, regex, LLM), que não roda nada sozinho; quem lê e
grava no banco é ``cerberus.etl_autos_infracao`` (``etl``) e
``cerberus.extracao_autos_infracao`` (``extrair``).
"""

import argparse
import logging

from cerberus.extracao import llm


def _argumentos_llm(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        '--sem-llm', action='store_true', help='só a regex, sem chamar o Ollama'
    )
    parser.add_argument(
        '--modelo', default=llm.MODELO_PADRAO, help='modelo do Ollama (OLLAMA_MODELO)'
    )
    parser.add_argument(
        '--base-url',
        default=llm.BASE_URL_PADRAO,
        help='URL do Ollama (OLLAMA_BASE_URL)',
    )
    parser.add_argument(
        '--sigla',
        action='append',
        type=str.upper,
        help='só este tipo de auto (repetível): AIMU, AIIN...',
    )


def _db(args: argparse.Namespace) -> None:
    from cerberus.db import versionamento

    if args.acao == 'atualizar':
        versionamento.atualizar(args.revisao)
    elif args.acao == 'voltar':
        versionamento.voltar(args.revisao)
    elif args.acao == 'revisao':
        versionamento.nova_revisao(args.mensagem, autogerar=not args.vazia)
    elif args.acao == 'verificar':
        versionamento.verificar()
        print('Os modelos batem com a última migração.')
    elif args.acao == 'historico':
        versionamento.historico()
    else:
        atual, ultima = versionamento.versao_atual(), versionamento.ultima_versao()
        situacao = 'em dia' if atual == ultima else 'migrações pendentes'
        print(f'banco: {atual or "sem versão"} | última: {ultima} ({situacao})')


def _etl(args: argparse.Namespace) -> None:
    from cerberus.etl_autos_infracao import run

    run(dry_run=args.dry_run)


def _extrair(args: argparse.Namespace) -> None:
    from cerberus.extracao_autos_infracao import run

    run(
        usar_llm=not args.sem_llm,
        modelo_llm=args.modelo,
        base_url=args.base_url,
        siglas=args.sigla,
        limite=args.limite,
        reextrair=args.reextrair,
        dry_run=args.dry_run,
        paralelo=args.paralelo,
    )


def _recalcular_geometrias(args: argparse.Namespace) -> None:
    from cerberus.extracao_autos_infracao import recalcular_geometrias

    recalcular_geometrias(dry_run=args.dry_run)


def criar_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='cerberus', description=__doc__.splitlines()[0]
    )
    comandos = parser.add_subparsers(dest='comando', required=True)

    db = comandos.add_parser(
        'db',
        help='versionamento do banco de destino (migrações do Alembic)',
        description='Migrações em cerberus/db/migracoes/versions.',
    )
    acoes = db.add_subparsers(dest='acao', required=True)
    atualizar = acoes.add_parser('atualizar', help='aplica as migrações pendentes')
    atualizar.add_argument('revisao', nargs='?', default='head', help='padrão: head')
    voltar = acoes.add_parser('voltar', help='desfaz migrações até a revisão')
    voltar.add_argument('revisao', help='ex.: -1, 0001, base')
    revisao = acoes.add_parser(
        'revisao', help='cria a próxima migração a partir dos modelos de cerberus.db'
    )
    revisao.add_argument('-m', '--mensagem', required=True, help='o que muda')
    revisao.add_argument(
        '--vazia', action='store_true', help='sem autogerar (migração escrita à mão)'
    )
    acoes.add_parser('verificar', help='falha se os modelos tiverem mudança sem migração')
    acoes.add_parser('status', help='versão do banco e a última migração')
    acoes.add_parser('historico', help='lista as migrações')
    db.set_defaults(executar=_db)

    etl = comandos.add_parser(
        'etl',
        help='carrega os autos do CERBERUS (SQL Server) em silver.auto_infracao',
        description='Upsert idempotente dos autos e coordenadas do CERBERUS no '
        'PostGIS; remove o que sumiu da origem.',
    )
    etl.add_argument(
        '--dry-run', action='store_true', help='só extrai e transforma, não grava'
    )
    etl.set_defaults(executar=_etl)

    extrair = comandos.add_parser(
        'extrair',
        help='extrai o texto dos autos de silver.auto_infracao e grava no '
        'esquema auto_infracao',
        description='Extrai só o que falta ou mudou (texto novo ou outro modelo).',
    )
    _argumentos_llm(extrair)
    extrair.add_argument('--limite', type=int, help='no máximo N autos')
    extrair.add_argument(
        '--paralelo',
        type=int,
        default=llm.PARALELO_PADRAO,
        help='autos enviados ao Ollama ao mesmo tempo (OLLAMA_PARALELO, padrão '
        '%(default)s); o servidor precisa de OLLAMA_NUM_PARALLEL >= este valor',
    )
    extrair.add_argument(
        '--reextrair', action='store_true', help='extrai de novo mesmo sem mudança'
    )
    extrair.add_argument(
        '--dry-run', action='store_true', help='imprime as extrações, não grava'
    )
    extrair.set_defaults(executar=_extrair)

    recalcular = comandos.add_parser(
        'recalcular-geometrias',
        help='refaz geometria, fuso e sistema de referência das extrações gravadas, '
        'sem chamar o LLM',
        description='Recalcula a geometria a partir das coordenadas da resposta '
        'gravada (ex.: vértices fora de ordem) e atualiza o alerta '
        'vertices_reordenados. Rode com a extração parada.',
    )
    recalcular.add_argument(
        '--dry-run', action='store_true', help='só lista o que mudaria, não grava'
    )
    recalcular.set_defaults(executar=_recalcular_geometrias)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = criar_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s'
    )
    args.executar(args)


if __name__ == '__main__':
    main()
