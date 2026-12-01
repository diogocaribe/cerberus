"""schema silver do ETL: auto_infracao, auto_infracao_coordenada e etl_execucao

Linha de base: o DDL que o ETL rodava a cada carga (antigo ``sql/postgis/schema.sql``).
É idempotente (``IF NOT EXISTS``) para valer tanto num banco vazio quanto num já
carregado antes do versionamento, inclusive os que ainda usam o schema antigo
``cerberus``, que é renomeado para ``silver`` com os dados.

Revisão: 0001
Anterior:
Criada em: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = '0001'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS postgis')
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'cerberus')
               AND NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'silver') THEN
                ALTER SCHEMA cerberus RENAME TO silver;
            END IF;
        END $$
        """
    )
    op.execute('CREATE SCHEMA IF NOT EXISTS silver')

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS silver.auto_infracao (
            processo_id            text PRIMARY KEY,
            numero                 text,
            sigla_tipo             text NOT NULL,
            tipo_auto              text NOT NULL,
            data_formacao          timestamp,
            descricao              text,
            uf                     text,
            municipio_id           text,
            municipio              text,
            codigo_ibge            text,
            num_procedimento_sei   text,
            numero_sei             text,
            link_sei               text,
            documento_sei_id       text,
            qtd_documentos_sei     integer,
            emitido                boolean,
            fundamento_legal       text,
            disposicao_infringida  text,
            texto_auto_infracao    text,
            qtd_pontos             integer NOT NULL DEFAULT 0,
            geom                   geometry(MultiPoint, 4674),
            carregado_em           timestamptz NOT NULL DEFAULT now(),
            atualizado_em          timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    for indice in (
        'auto_infracao_geom_idx ON silver.auto_infracao USING gist (geom)',
        'auto_infracao_sigla_tipo_idx ON silver.auto_infracao (sigla_tipo)',
        'auto_infracao_data_formacao_idx ON silver.auto_infracao (data_formacao)',
        'auto_infracao_codigo_ibge_idx ON silver.auto_infracao (codigo_ibge)',
    ):
        op.execute(f'CREATE INDEX IF NOT EXISTS {indice}')

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS silver.auto_infracao_coordenada (
            coordenadas_id    text PRIMARY KEY,
            processo_id       text NOT NULL
                REFERENCES silver.auto_infracao (processo_id) ON DELETE CASCADE,
            latitude_origem   double precision,
            longitude_origem  double precision,
            latitude          double precision,
            longitude         double precision,
            situacao          text NOT NULL
                CHECK (situacao IN ('original', 'corrigida', 'invalida')),
            geom              geometry(Point, 4674),
            carregado_em      timestamptz NOT NULL DEFAULT now(),
            atualizado_em     timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    # bancos carregados antes do versionamento tinham o índice com outro nome
    op.execute(
        'ALTER INDEX IF EXISTS silver.auto_infracao_coordenada_processo_idx '
        'RENAME TO auto_infracao_coordenada_processo_id_idx'
    )
    for indice in (
        'auto_infracao_coordenada_processo_id_idx '
        'ON silver.auto_infracao_coordenada (processo_id)',
        'auto_infracao_coordenada_geom_idx '
        'ON silver.auto_infracao_coordenada USING gist (geom)',
    ):
        op.execute(f'CREATE INDEX IF NOT EXISTS {indice}')

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS silver.etl_execucao (
            id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            processo      text NOT NULL,
            inicio        timestamptz NOT NULL,
            fim           timestamptz NOT NULL DEFAULT now(),
            lidos         integer NOT NULL,
            inseridos     integer NOT NULL,
            atualizados   integer NOT NULL,
            removidos     integer NOT NULL,
            detalhes      jsonb
        )
        """
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS silver.etl_execucao')
    op.execute('DROP TABLE IF EXISTS silver.auto_infracao_coordenada')
    op.execute('DROP TABLE IF EXISTS silver.auto_infracao')
