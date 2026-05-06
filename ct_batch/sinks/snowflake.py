"""Snowflake sink — snapshot_append mode.

Pattern: each run is a daily full snapshot of the source. The sink ensures
the target table exists (auto-created with a snapshot_date column appended),
deletes rows for today's snapshot_date so re-runs overwrite cleanly, then
appends the source rows tagged with today's date.

Bulk loading uses snowflake.connector.pandas_tools.write_pandas, which
internally PUTs the DataFrame to a temp stage and runs COPY INTO -- much
faster than executemany INSERT for large batches.

Connection re-uses the same key-pair auth as ct-event-store-snowflake.
target_config (per-feed) carries:
    {
        "database": "ct_snapshots",   # optional; defaults to env SNOWFLAKE_SNAPSHOT_DATABASE
        "schema":   "PUBLIC",
        "table":    "PALLET_STATE",
        "warehouse": "CT_INGEST_WH"   # optional override; defaults to env
    }
"""

import logging
from datetime import date as _dt_date, datetime as _dt_datetime, time as _dt_time
from datetime import date

import pandas as pd
import snowflake.connector
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from snowflake.connector.pandas_tools import write_pandas

from feed_loader import BatchFeedColumn
from sinks.base import RunContext

logger = logging.getLogger(__name__)


# DB2 / Postgres-style type names -> Snowflake types. Best-effort: anything
# not recognised falls through as VARCHAR.
_TYPE_MAP = {
    "TEXT": "VARCHAR",
    "VARCHAR": "VARCHAR",
    "CHAR": "VARCHAR",
    "CLOB": "VARCHAR",
    "INTEGER": "NUMBER(10,0)",
    "INT": "NUMBER(10,0)",
    "SMALLINT": "NUMBER(5,0)",
    "BIGINT": "NUMBER(18,0)",
    "BOOLEAN": "BOOLEAN",
    "DATE": "DATE",
    "TIME": "TIME",
    "TIMESTAMP": "TIMESTAMP_NTZ",
    "TIMESTAMPTZ": "TIMESTAMP_TZ",
    "DOUBLE PRECISION": "FLOAT",
    "REAL": "FLOAT",
    "FLOAT": "FLOAT",
}


def _to_snowflake_type(t: str) -> str:
    head = t.strip().upper()
    if head.startswith("NUMERIC") or head.startswith("DECIMAL"):
        # preserve precision/scale
        return head.replace("NUMERIC", "NUMBER").replace("DECIMAL", "NUMBER")
    return _TYPE_MAP.get(head, "VARCHAR")


def _q(ident: str) -> str:
    """Quoted Snowflake identifier (case-preserving)."""
    return '"' + ident.replace('"', '""') + '"'


def _coerce_value(v):
    """Stringify date/time-ish values that pandas + write_pandas + Snowflake
    don't round-trip cleanly.

    Specifically: pandas serializes datetime/time as int64 nanoseconds via
    parquet, and Snowflake's TIMESTAMP_*/TIME columns expect either real
    timestamp encodings or ISO strings -- the int64 ns gets interpreted as
    seconds, which lands centuries past valid range and stores garbage that
    even fails on SELECT.

    ISO strings are unambiguous and parsed by Snowflake at COPY time.
    Order matters: datetime is a subclass of date, so check it first.
    """
    if isinstance(v, _dt_datetime):
        return v.isoformat()
    if isinstance(v, _dt_time):
        return v.isoformat()
    if isinstance(v, _dt_date):
        return v.isoformat()
    return v


class SnowflakeSink:
    def __init__(self, config) -> None:
        self._config = config
        self._conn: snowflake.connector.SnowflakeConnection | None = None

    # ---- connection ---------------------------------------------------

    def open(self) -> None:
        if self._conn is not None:
            return
        c = self._config
        if not c.snowflake_account:
            raise RuntimeError("SNOWFLAKE_ACCOUNT not set")

        with open(c.snowflake_private_key_path, "rb") as f:
            pkey = serialization.load_pem_private_key(
                f.read(),
                password=c.snowflake_private_key_passphrase.encode() if c.snowflake_private_key_passphrase else None,
                backend=default_backend(),
            )
        pkey_bytes = pkey.private_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )

        self._conn = snowflake.connector.connect(
            account=c.snowflake_account,
            user=c.snowflake_user,
            private_key=pkey_bytes,
            warehouse=c.snowflake_warehouse,
            role=c.snowflake_role,
        )

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    # ---- run lifecycle ------------------------------------------------

    def begin_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode != "snapshot_append":
            raise ValueError(
                f"SnowflakeSink does not support load_mode={feed.load_mode!r}"
            )
        if ctx.snapshot_date is None:
            raise ValueError("snapshot_append requires ctx.snapshot_date to be set")
        if not feed.columns:
            raise ValueError(f"Feed {feed.name} has no column mappings")

        db, schema, table = self._target_idents(feed)
        snap_col = feed.snapshot_date_column or "snapshot_date"
        cur = self._conn.cursor()
        try:
            cur.execute(f"USE WAREHOUSE {self._warehouse(feed)}")
            cur.execute(f"USE DATABASE {_q(db)}")  # fails fast if missing/no access
            try:
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {_q(db)}.{_q(schema)}")
            except Exception as e:
                # Role may have USAGE but not CREATE SCHEMA -- that's fine if
                # the schema already exists. Verify and re-raise if it doesn't.
                cur.execute(
                    "SELECT 1 FROM information_schema.schemata "
                    "WHERE catalog_name=%s AND schema_name=%s",
                    (db, schema),
                )
                if cur.fetchone() is None:
                    raise RuntimeError(
                        f"Snowflake schema {db}.{schema} does not exist and the role "
                        f"lacks CREATE SCHEMA privilege. Pre-create it as an admin role."
                    ) from e

            if feed.auto_create_target:
                self._create_table_if_absent(cur, db, schema, table, feed.columns, snap_col)

            # Overwrite today's snapshot rows (idempotent re-runs).
            cur.execute(
                f"DELETE FROM {_q(db)}.{_q(schema)}.{_q(table)} "
                f"WHERE {_q(snap_col.upper())} = %s",
                (ctx.snapshot_date,),
            )
            logger.info(
                "Snowflake: cleared %s.%s.%s for snapshot_date=%s",
                db, schema, table, ctx.snapshot_date,
            )
        finally:
            cur.close()

    def write_batch(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        if not rows:
            return 0
        db, schema, table = self._target_idents(feed)
        snap_col = feed.snapshot_date_column or "snapshot_date"

        # Build a DataFrame with columns in the canonical order: feed columns
        # first (uppercased -- Snowflake unquoted identifiers), then snapshot_date.
        target_cols = [c.target_column.upper() for c in feed.columns]
        records = []
        for r in rows:
            rec = {c.target_column.upper(): _coerce_value(r.get(c.target_column)) for c in feed.columns}
            rec[snap_col.upper()] = ctx.snapshot_date
            records.append(rec)
        df = pd.DataFrame.from_records(records, columns=target_cols + [snap_col.upper()])

        success, _, nrows, _ = write_pandas(
            self._conn,
            df,
            table_name=table,
            database=db,
            schema=schema,
            quote_identifiers=False,  # match unquoted/uppercased identifiers in DDL
            chunk_size=feed.batch_size or 5000,
        )
        if not success:
            raise RuntimeError(f"write_pandas reported failure for {db}.{schema}.{table}")
        return nrows

    def commit_run(self, feed, ctx: RunContext) -> None:
        # snapshot_append commits each batch -- nothing more to do.
        return

    def rollback_run(self, feed, ctx: RunContext) -> None:
        # Already-written rows for today's date have been committed. The next
        # successful run for the same date will overwrite them via begin_run's
        # DELETE. Nothing to undo here.
        return

    # ---- helpers ------------------------------------------------------

    def _target_idents(self, feed) -> tuple[str, str, str]:
        """Resolve database.schema.table for the feed.

        Snowflake schema/table come from target_config (preferred) or fall
        back to feed.target_schema / feed.target_table. Database always comes
        from target_config.database with env fallback.
        """
        cfg = feed.target_config or {}
        db = (cfg.get("database") or self._config.snowflake_snapshot_database).upper()
        schema = (cfg.get("schema") or feed.target_schema).upper()
        table = (cfg.get("table") or feed.target_table).upper()
        return db, schema, table

    def _warehouse(self, feed) -> str:
        cfg = feed.target_config or {}
        return (cfg.get("warehouse") or self._config.snowflake_warehouse).upper()

    @staticmethod
    def _create_table_if_absent(
        cur,
        db: str,
        schema: str,
        table: str,
        columns: list[BatchFeedColumn],
        snap_col: str,
    ) -> None:
        col_defs: list[str] = []
        for c in columns:
            sf_type = _to_snowflake_type(c.target_type)
            null_clause = "NULL" if c.nullable else "NOT NULL"
            col_defs.append(f"{_q(c.target_column.upper())} {sf_type} {null_clause}")
        col_defs.append(f"{_q(snap_col.upper())} DATE NOT NULL")

        sql = (
            f"CREATE TABLE IF NOT EXISTS {_q(db)}.{_q(schema)}.{_q(table)} (\n  "
            + ",\n  ".join(col_defs)
            + "\n)"
        )
        logger.info("Snowflake DDL: %s", sql)
        cur.execute(sql)

        # If the table already existed without the snapshot_date column (e.g.
        # imported from elsewhere), add it.
        cur.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_catalog=%s AND table_schema=%s AND table_name=%s AND column_name=%s",
            (db, schema, table, snap_col.upper()),
        )
        if cur.fetchone() is None:
            cur.execute(
                f"ALTER TABLE {_q(db)}.{_q(schema)}.{_q(table)} "
                f"ADD COLUMN {_q(snap_col.upper())} DATE"
            )
