"""ETL dos Autos de Infração: CERBERUS (SQL Server) -> PostgreSQL/PostGIS.

    python -m cerberus.cli etl            # carga (upsert idempotente)
    python -m cerberus.cli etl --dry-run  # só extrai/transforma e resume

A cada execução:
  1. garante o banco (PG_DB) e leva o schema à última migração (cerberus.db.versionamento);
  2. extrai todos os autos, suas coordenadas, os vínculos com clientes
     (PROCESSO_CLIENTE) e os clientes (CLIENTE) do CERBERUS;
  3. limpa textos e corrige coordenadas (ver `fix_coordinate`);
  4. em uma transação: upsert por chave no schema silver, remove o que sumiu da
     origem, recalcula a geometria (MultiPoint) de cada auto e refaz os autuados dos
     autos já extraídos (auto_infracao.sincronizar_autuados).
"""

import json
import logging
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from psycopg import sql

from cerberus.db import versionamento
from cerberus.db.conexao import get_connection
from cerberus.pg import ensure_database, get_pg_connection

log = logging.getLogger("cerberus.etl")

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"
SRID = 4674  # SIRGAS 2000

# Envelope da Bahia com pequena folga (todos os autos são da BA)
LAT_RANGE = (-18.6, -8.3)
LON_RANGE = (-46.8, -37.1)

AUTO_COLUMNS = [
    "processo_id", "numero", "sigla_tipo", "tipo_auto", "data_formacao", "descricao",
    "uf", "municipio_id", "municipio", "codigo_ibge",
    "num_procedimento_sei", "numero_sei", "link_sei", "documento_sei_id", "qtd_documentos_sei",
    "emitido", "fundamento_legal", "disposicao_infringida", "texto_auto_infracao",
]
COORD_COLUMNS = [
    "coordenadas_id", "processo_id", "latitude_origem", "longitude_origem",
    "latitude", "longitude", "situacao",
]
CLIENTE_COLUMNS = ["cliente_id", "cliente", "cpf", "cnpj", "rg", "denunciante", "excluido"]
VINCULO_COLUMNS = ["processo_id", "cliente_id", "gerador_acao"]


# --------------------------------------------------------------------------- extract

def _query(conn, filename: str) -> list[dict]:
    cur = conn.cursor()
    cur.execute((SQL_DIR / "etl" / filename).read_text(encoding="utf-8"))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def extract() -> dict[str, list[dict]]:
    with get_connection() as conn:
        dados = {
            "autos": _query(conn, "extract_autos_infracao.sql"),
            "coords": _query(conn, "extract_autos_infracao_coordenadas.sql"),
            "clientes": _query(conn, "extract_clientes.sql"),
            "vinculos": _query(conn, "extract_autos_infracao_processo_cliente.sql"),
        }
    log.info("extraídos: %s", {k: len(v) for k, v in dados.items()})
    return dados


# --------------------------------------------------------------------------- transform

def _clean(value):
    """Textos: tira padding de CHAR, caracteres NUL (inválidos no Postgres) e vazios."""
    if isinstance(value, str):
        value = value.replace("\x00", "").strip()
        return value or None
    return value


def _fit(value: float, lo: float, hi: float) -> float | None:
    """Encaixa |value| em [lo, hi] (negativo) dividindo por 10^k.

    Recupera sinal trocado e separador decimal perdido (-1063704 -> -10.63704).
    Como cada faixa tem amplitude menor que um fator 10, há no máximo um k.
    """
    a = abs(value)
    for _ in range(10):
        if -hi <= a <= -lo:
            return -a
        if a < -hi:
            return None
        a /= 10
    return None


def fix_coordinate(lat, lon) -> tuple[float | None, float | None, str]:
    """Devolve (lat, lon, situacao) com situacao em original | corrigida | invalida."""
    if lat is None or lon is None or not (math.isfinite(lat) and math.isfinite(lon)):
        return None, None, "invalida"
    if LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1]:
        return round(lat, 7), round(lon, 7), "original"
    for a, b in ((lat, lon), (lon, lat)):  # tenta também lat/long invertidas
        new_lat, new_lon = _fit(a, *LAT_RANGE), _fit(b, *LON_RANGE)
        if new_lat is not None and new_lon is not None:
            return round(new_lat, 7), round(new_lon, 7), "corrigida"
    return None, None, "invalida"


def transform(autos: list[dict], coords: list[dict]) -> tuple[list[tuple], list[tuple]]:
    auto_rows, seen = [], set()
    for a in autos:
        row = {k: _clean(a[k]) for k in AUTO_COLUMNS}
        if row["emitido"] is not None:
            row["emitido"] = bool(row["emitido"])
        if row["processo_id"] in seen:
            raise ValueError(f"processo_id duplicado na extração: {row['processo_id']}")
        seen.add(row["processo_id"])
        auto_rows.append(tuple(row[k] for k in AUTO_COLUMNS))

    coord_rows = []
    for c in coords:
        processo_id = _clean(c["processo_id"])
        if processo_id not in seen:
            continue
        lat0, lon0 = c["latitude"], c["longitude"]
        lat, lon, situacao = fix_coordinate(lat0, lon0)
        coord_rows.append((_clean(c["coordenadas_id"]), processo_id, lat0, lon0, lat, lon, situacao))

    log.info("coordenadas por situação: %s", dict(Counter(r[6] for r in coord_rows)))
    return auto_rows, coord_rows


def _bool(value) -> bool | None:
    return None if value is None else bool(value)


def transform_clientes(
    clientes: list[dict], vinculos: list[dict], processos: set[str]
) -> tuple[list[tuple], list[tuple]]:
    """Clientes e vínculos processo x cliente, como estão no CERBERUS.

    Só ficam os vínculos de autos carregados e de clientes extraídos (as consultas são
    feitas em momentos diferentes); um vínculo repetido fica uma vez, gerador se
    alguma das repetições for."""
    cliente_rows, ids = [], set()
    for c in clientes:
        row = {k: _clean(c[k]) for k in CLIENTE_COLUMNS}
        if row["cliente_id"] in ids:
            continue
        ids.add(row["cliente_id"])
        row["excluido"] = _bool(row["excluido"])
        if row["denunciante"] is not None:
            row["denunciante"] = str(row["denunciante"])
        cliente_rows.append(tuple(row[k] for k in CLIENTE_COLUMNS))

    gerador: dict[tuple[str, str], bool | None] = {}
    for v in vinculos:
        chave = (_clean(v["processo_id"]), _clean(v["cliente_id"]))
        if chave[0] not in processos or chave[1] not in ids:
            continue
        valor = _bool(v["gerador_acao"])
        anterior = gerador.get(chave)
        gerador[chave] = valor if anterior is None else (anterior or bool(valor))
    vinculo_rows = [(*chave, valor) for chave, valor in gerador.items()]
    log.info("clientes: %d, vínculos: %d", len(cliente_rows), len(vinculo_rows))
    return cliente_rows, vinculo_rows


# --------------------------------------------------------------------------- load

def _upsert(cur, table: str, columns: list[str], key: str | list[str], rows: list[tuple],
            extra_set: dict[str, str] | None = None) -> tuple[int, int, int]:
    """Carrega `rows` em staging via COPY, faz upsert em `table` e remove as linhas
    ausentes na origem. Só atualiza (e mexe em atualizado_em) o que mudou.
    `key` é a coluna (ou as colunas) da chave. Retorna (inseridos, atualizados,
    removidos)."""
    keys = [key] if isinstance(key, str) else list(key)
    tbl = sql.Identifier("silver", table)
    stg = sql.Identifier(f"stg_{table}")
    cols = sql.SQL(", ").join(map(sql.Identifier, columns))
    extra_set = extra_set or {}
    all_cols = columns + list(extra_set)

    cur.execute(sql.SQL(
        "CREATE TEMP TABLE {stg} ON COMMIT DROP AS SELECT {cols} FROM {tbl} WITH NO DATA"
    ).format(stg=stg, cols=cols, tbl=tbl))
    with cur.copy(sql.SQL("COPY {stg} ({cols}) FROM STDIN").format(stg=stg, cols=cols)) as cp:
        for r in rows:
            cp.write_row(r)

    select_exprs = [sql.Identifier(c) for c in columns] + [sql.SQL(e) for e in extra_set.values()]
    non_key = [c for c in all_cols if c not in keys]
    cur.execute(sql.SQL("""
        INSERT INTO {tbl} AS t ({all_cols})
        SELECT {select_exprs} FROM {stg}
        ON CONFLICT ({key}) DO UPDATE SET {set_list}, atualizado_em = now()
        WHERE ({t_cols}) IS DISTINCT FROM ({ex_cols})
        RETURNING (xmax = 0) AS inserido
    """).format(
        tbl=tbl, stg=stg, key=sql.SQL(", ").join(map(sql.Identifier, keys)),
        all_cols=sql.SQL(", ").join(map(sql.Identifier, all_cols)),
        select_exprs=sql.SQL(", ").join(select_exprs),
        set_list=sql.SQL(", ").join(
            sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in non_key),
        t_cols=sql.SQL(", ").join(sql.SQL("t.{}").format(sql.Identifier(c)) for c in non_key),
        ex_cols=sql.SQL(", ").join(sql.SQL("EXCLUDED.{}").format(sql.Identifier(c)) for c in non_key),
    ))
    flags = [r[0] for r in cur.fetchall()]
    inserted = sum(flags)

    mesma_chave = sql.SQL(" AND ").join(
        sql.SQL("s.{k} = t.{k}").format(k=sql.Identifier(k)) for k in keys)
    cur.execute(sql.SQL(
        "DELETE FROM {tbl} t WHERE NOT EXISTS (SELECT 1 FROM {stg} s WHERE {mesma_chave})"
    ).format(tbl=tbl, stg=stg, mesma_chave=mesma_chave))
    return inserted, len(flags) - inserted, cur.rowcount


def _refresh_geometries(cur) -> int:
    """Recalcula qtd_pontos/geom dos autos a partir das coordenadas válidas."""
    cur.execute("""
        WITH pts AS (
            SELECT processo_id, count(*) AS n, ST_Multi(ST_Collect(geom ORDER BY coordenadas_id)) AS geom
              FROM silver.auto_infracao_coordenada
             WHERE geom IS NOT NULL
             GROUP BY processo_id
        )
        UPDATE silver.auto_infracao a
           SET qtd_pontos = s.n, geom = s.geom, atualizado_em = now()
          FROM (SELECT a2.processo_id, coalesce(p.n, 0) AS n, p.geom
                  FROM silver.auto_infracao a2
                  LEFT JOIN pts p USING (processo_id)) s
         WHERE a.processo_id = s.processo_id
           AND (a.qtd_pontos, a.geom) IS DISTINCT FROM (s.n, s.geom)
    """)
    return cur.rowcount


def load(auto_rows: list[tuple], coord_rows: list[tuple], cliente_rows: list[tuple],
         vinculo_rows: list[tuple], started: datetime) -> dict:
    if not auto_rows:
        # proteção: uma extração vazia apagaria a tabela inteira
        raise RuntimeError("extração retornou 0 autos; carga abortada")

    if ensure_database():
        log.info("banco de destino criado")

    versionamento.atualizar()

    with get_pg_connection() as conn:
        with conn.transaction(), conn.cursor() as cur:
            ai = _upsert(cur, "auto_infracao", AUTO_COLUMNS, "processo_id", auto_rows)
            co = _upsert(
                cur, "auto_infracao_coordenada", COORD_COLUMNS, "coordenadas_id", coord_rows,
                extra_set={"geom": f"CASE WHEN latitude IS NOT NULL THEN "
                                   f"ST_SetSRID(ST_MakePoint(longitude, latitude), {SRID}) END"},
            )
            geoms = _refresh_geometries(cur)
            # clientes antes dos vínculos (FK); apagar um auto já apagou os vínculos dele
            cl = _upsert(cur, "cliente", CLIENTE_COLUMNS, "cliente_id", cliente_rows)
            vi = _upsert(cur, "processo_cliente", VINCULO_COLUMNS,
                         ["processo_id", "cliente_id"], vinculo_rows)
            cur.execute("SELECT auto_infracao.sincronizar_autuados(NULL)")

            resumo = {
                "autos": dict(zip(("inseridos", "atualizados", "removidos"), ai)),
                "coordenadas": dict(zip(("inseridos", "atualizados", "removidos"), co)),
                "geometrias_atualizadas": geoms,
                "clientes": dict(zip(("inseridos", "atualizados", "removidos"), cl)),
                "vinculos": dict(zip(("inseridos", "atualizados", "removidos"), vi)),
                "coordenadas_por_situacao": dict(Counter(r[6] for r in coord_rows)),
            }
            cur.execute(
                """INSERT INTO silver.etl_execucao
                       (processo, inicio, lidos, inseridos, atualizados, removidos, detalhes)
                   VALUES ('autos_infracao', %s, %s, %s, %s, %s, %s)""",
                (started, len(auto_rows), *ai, json.dumps(resumo)),
            )
    return resumo


# --------------------------------------------------------------------------- execução

def run(dry_run: bool = False) -> dict:
    started = datetime.now(timezone.utc)
    dados = extract()
    auto_rows, coord_rows = transform(dados["autos"], dados["coords"])
    cliente_rows, vinculo_rows = transform_clientes(
        dados["clientes"], dados["vinculos"], {r[0] for r in auto_rows})
    if dry_run:
        com_ponto = len({r[1] for r in coord_rows if r[6] != "invalida"})
        autuados = Counter(r[0] for r in vinculo_rows if r[2] is False)
        resumo = {"autos": len(auto_rows), "coordenadas": len(coord_rows),
                  "autos_com_ponto": com_ponto,
                  "coordenadas_por_situacao": dict(Counter(r[6] for r in coord_rows)),
                  "clientes": len(cliente_rows), "vinculos": len(vinculo_rows),
                  "autos_por_qtd_de_autuados": dict(Counter(
                      autuados.get(r[0], 0) for r in auto_rows))}
    else:
        resumo = load(auto_rows, coord_rows, cliente_rows, vinculo_rows, started)
    log.info("resumo: %s", json.dumps(resumo, ensure_ascii=False))
    return resumo
