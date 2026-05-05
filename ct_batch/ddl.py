"""Target-table DDL helpers.

Quoting note: identifiers come from feed config, written by trusted operators
through the Config UI. We still double-quote them — but do not pass user input
as table/column names from untrusted sources.
"""

import logging

from feed_loader import BatchFeed, BatchFeedColumn

logger = logging.getLogger(__name__)


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


# Postgres wire protocol uses uint16 for parameter count (max 65535).
# Leave headroom and chunk multi-row INSERTs accordingly.
_MAX_PARAMS_PER_STATEMENT = 60000


def _chunk_size_for(num_columns: int) -> int:
    if num_columns <= 0:
        return 1
    return max(1, _MAX_PARAMS_PER_STATEMENT // num_columns)


def qualified(schema: str, table: str) -> str:
    return f"{_q(schema)}.{_q(table)}"


def table_exists(conn, schema: str, table: str) -> bool:
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = %s AND table_name = %s",
            (schema, table),
        )
        return cur.fetchone() is not None
    finally:
        cur.close()


def create_target_table(conn, schema: str, table: str, columns: list[BatchFeedColumn]) -> None:
    """Create the target table (idempotent — caller should check existence first).

    Includes a primary key constraint when any column has is_primary_key=True.
    """
    if not columns:
        raise ValueError("Cannot create target table with no columns")

    col_defs: list[str] = []
    for c in columns:
        null_clause = "NULL" if c.nullable else "NOT NULL"
        col_defs.append(f"{_q(c.target_column)} {c.target_type} {null_clause}")

    pk_cols = [c.target_column for c in columns if c.is_primary_key]
    if pk_cols:
        col_defs.append(f"PRIMARY KEY ({', '.join(_q(c) for c in pk_cols)})")

    sql = f"CREATE TABLE IF NOT EXISTS {_q(schema)}.{_q(table)} (\n  " + ",\n  ".join(col_defs) + "\n)"
    logger.info("DDL: %s", sql)

    cur = conn.cursor()
    try:
        # Ensure schema exists
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {_q(schema)}")
        cur.execute(sql)
    finally:
        cur.close()


def create_staging_table(conn, schema: str, target: str, staging: str, columns: list[BatchFeedColumn]) -> None:
    """Drop+create an empty staging table mirroring the target's column list (no PK).

    Used for full-refresh: we load to staging, then atomically swap into target.
    """
    cur = conn.cursor()
    try:
        cur.execute(f"DROP TABLE IF EXISTS {_q(schema)}.{_q(staging)}")
        col_defs = [
            f"{_q(c.target_column)} {c.target_type} {'NULL' if c.nullable else 'NOT NULL'}"
            for c in columns
        ]
        sql = f"CREATE TABLE {_q(schema)}.{_q(staging)} (\n  " + ",\n  ".join(col_defs) + "\n)"
        cur.execute(sql)
    finally:
        cur.close()


def swap_staging_into_target(conn, schema: str, target: str, staging: str) -> None:
    """Atomic full-refresh: truncate target, copy from staging, drop staging."""
    cur = conn.cursor()
    try:
        cur.execute("BEGIN")
        cur.execute(f"TRUNCATE TABLE {_q(schema)}.{_q(target)}")
        cur.execute(
            f"INSERT INTO {_q(schema)}.{_q(target)} "
            f"SELECT * FROM {_q(schema)}.{_q(staging)}"
        )
        cur.execute(f"DROP TABLE {_q(schema)}.{_q(staging)}")
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        cur.close()


def insert_rows(conn, schema: str, table: str, columns: list[BatchFeedColumn], rows: list[dict]) -> int:
    """Bulk-insert mapped rows using multi-VALUES INSERT, chunked to stay under
    Postgres' 65535-param-per-statement wire-protocol limit."""
    if not rows:
        return 0

    col_idents = ", ".join(_q(c.target_column) for c in columns)
    one_row = "(" + ", ".join(["%s"] * len(columns)) + ")"
    chunk = _chunk_size_for(len(columns))
    written = 0

    cur = conn.cursor()
    try:
        for start in range(0, len(rows), chunk):
            piece = rows[start : start + chunk]
            all_rows = ", ".join([one_row] * len(piece))
            sql = f"INSERT INTO {_q(schema)}.{_q(table)} ({col_idents}) VALUES {all_rows}"
            flat: list = []
            for r in piece:
                for c in columns:
                    flat.append(r.get(c.target_column))
            cur.execute(sql, flat)
            written += len(piece)
        return written
    finally:
        cur.close()


def upsert_rows(
    conn,
    schema: str,
    table: str,
    columns: list[BatchFeedColumn],
    pk_columns: list[str],
    rows: list[dict],
) -> int:
    """Bulk upsert via INSERT ... ON CONFLICT (pk) DO UPDATE."""
    if not rows:
        return 0
    if not pk_columns:
        raise ValueError("upsert_rows requires at least one primary key column")

    col_idents = ", ".join(_q(c.target_column) for c in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    pk_idents = ", ".join(_q(c) for c in pk_columns)
    pk_set = set(pk_columns)
    update_clause = ", ".join(
        f"{_q(c.target_column)} = EXCLUDED.{_q(c.target_column)}"
        for c in columns
        if c.target_column not in pk_set
    )

    if update_clause:
        conflict_action = f"DO UPDATE SET {update_clause}"
    else:
        conflict_action = "DO NOTHING"

    one_row = "(" + placeholders + ")"
    chunk = _chunk_size_for(len(columns))
    written = 0

    cur = conn.cursor()
    try:
        for start in range(0, len(rows), chunk):
            piece = rows[start : start + chunk]
            all_rows = ", ".join([one_row] * len(piece))
            sql = (
                f"INSERT INTO {_q(schema)}.{_q(table)} ({col_idents}) "
                f"VALUES {all_rows} "
                f"ON CONFLICT ({pk_idents}) {conflict_action}"
            )
            flat: list = []
            for r in piece:
                for c in columns:
                    flat.append(r.get(c.target_column))
            cur.execute(sql, flat)
            written += len(piece)
        return written
    finally:
        cur.close()
