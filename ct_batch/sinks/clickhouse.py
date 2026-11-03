"""ClickHouseSink — batch-feed sink writing to ClickHouse Cloud.

Supports all four load modes:
  - snapshot_append: ReplacingMergeTree partitioned by snapshot_date,
    DROP PARTITION today, INSERT.
  - full_refresh:    MergeTree staging swap via EXCHANGE TABLES.
  - incremental:     ReplacingMergeTree(_version), insert-only.
  - cdc:             one-time *seed* of a replica feed. Streams the source table
    into <table>_current at version 0 (and <table>_raw as op 'R' when the feed
    keeps history). The tables are owned and created by ct-replica-*; the seed
    refuses to run until they exist.

The target ClickHouse database is resolved from (in priority order)
`feed.target_config["database"]`, then `feed.target_schema`, then the
connection-level `CLICKHOUSE_DATABASE` env default -- mirroring how the
Snowflake sink resolves its database. `feed.target_table` maps to a ClickHouse
table. Identifiers are always backtick-quoted because feed names come from
user input.
"""

import logging
import re
from datetime import datetime, date, time, timezone

import clickhouse_connect

from sinks.base import RunContext

logger = logging.getLogger(__name__)


# DB2 / Postgres-style type names -> ClickHouse types.
_TYPE_MAP = {
    "TEXT": "String",
    "VARCHAR": "String",
    "CHAR": "String",
    "CLOB": "String",
    "INTEGER": "Int32",
    "INT": "Int32",
    "SMALLINT": "Int16",
    "BIGINT": "Int64",
    "BOOLEAN": "Bool",
    "DATE": "Date",
    "TIME": "String",  # ClickHouse has no time-of-day type
    "TIMESTAMP": "DateTime64(3)",
    "TIMESTAMPTZ": "DateTime64(3, 'UTC')",
    "DOUBLE PRECISION": "Float64",
    "REAL": "Float64",
    "FLOAT": "Float64",
}

# Matches NUMERIC(p,s) / DECIMAL(p,s) with optional whitespace
_DECIMAL_RE = re.compile(r"^\s*(?:NUMERIC|DECIMAL)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*$", re.IGNORECASE)


def _to_clickhouse_type(t: str, nullable: bool) -> str:
    """Map a DB2/Postgres-style type string to a ClickHouse type.

    Wraps in Nullable(...) if nullable is True. Unknown types fall back to String.
    """
    head = t.strip()
    m = _DECIMAL_RE.match(head)
    if m:
        base = f"Decimal({m.group(1)}, {m.group(2)})"
    else:
        base = _TYPE_MAP.get(head.upper(), "String")
    return f"Nullable({base})" if nullable else base


def _q(ident: str) -> str:
    """Backtick-quote a ClickHouse identifier, doubling any embedded backticks."""
    return "`" + ident.replace("`", "``") + "`"


# Both branches grew a coercion layer for the same problem -- DB2 sentinel dates that
# clickhouse-connect cannot encode -- and they disagreed on the answer. This keeps the
# column-type-driven version for two reasons. It dispatches on the *mapped ClickHouse
# type* rather than on the Python value, so a date landing in a String column is
# rendered rather than failing to encode; and it saturates at the type's bounds instead
# of sending every out-of-range value to the epoch, which would silently order a
# year-8026 sentinel before a real 2026 date.
# ClickHouse value ranges. The server itself saturates out-of-range dates on input
# (toDate('0001-01-01') = 1970-01-01), so clamping here keeps the Python insert path
# consistent with the JSONEachRow path the replica writers use.
_DATE_MIN, _DATE_MAX = date(1970, 1, 1), date(2149, 6, 6)
_DT64_MIN = datetime(1900, 1, 1)
_DT64_MAX = datetime(2299, 12, 31, 23, 59, 59, 999000)


def _coerce_string(value):
    """DB2 delivers TIME as datetime.time (and may deliver other non-str values for
    columns we map to String); clickhouse-connect can only encode str into a String
    column. Times/dates use ISO form so the text sorts and parses sensibly."""
    if value is None or isinstance(value, str):
        return value
    iso = getattr(value, "isoformat", None)
    return iso() if callable(iso) else str(value)


def _coerce_date(value):
    # A csv seed (CSVSource) hands every value over as text. clickhouse-connect parses
    # text for Int/Decimal/DateTime64 columns but not for Date, so parse it here.
    if isinstance(value, str):
        value = date.fromisoformat(value[:10])
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return min(max(value, _DATE_MIN), _DATE_MAX)
    return value


def _coerce_datetime(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime):
        naive = value.replace(tzinfo=None) if value.tzinfo is not None else value
        clamped = min(max(naive, _DT64_MIN), _DT64_MAX)
        return clamped.replace(tzinfo=value.tzinfo) if value.tzinfo is not None else clamped
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day) if _DT64_MIN.date() <= value <= _DT64_MAX.date() \
            else (_DT64_MIN if value < _DT64_MIN.date() else _DT64_MAX)
    return value


def _coercers(columns) -> dict:
    """target_column -> coercer, for columns whose ClickHouse type needs one."""
    out = {}
    for c in columns:
        base = _to_clickhouse_type(c.target_type, False)
        if base == "String":
            out[c.target_column] = _coerce_string
        elif base == "Date":
            out[c.target_column] = _coerce_date
        elif base.startswith("DateTime64"):
            out[c.target_column] = _coerce_datetime
    return out


def _row_values(columns, row: dict, coercers: dict) -> tuple:
    return tuple(
        coercers[c.target_column](row.get(c.target_column)) if c.target_column in coercers
        else row.get(c.target_column)
        for c in columns
    )


class ClickHouseSink:
    """ClickHouse sink supporting snapshot_append, full_refresh, incremental.

    Lifecycle (driven by runner.py):
      open() -> begin_run() -> write_batch() * N -> commit_run() -> close()
    """

    def __init__(self, config) -> None:
        self._config = config
        self._client = None

    # ---- connection ---------------------------------------------------

    def open(self) -> None:
        if self._client is not None:
            return
        c = self._config
        if not c.clickhouse_host:
            raise RuntimeError("CLICKHOUSE_HOST is not set")
        if not c.clickhouse_user:
            raise RuntimeError("CLICKHOUSE_USER is not set")
        if not c.clickhouse_password:
            raise RuntimeError("CLICKHOUSE_PASSWORD is not set")
        logger.info(
            "Connecting to ClickHouse host=%s port=%s user=%s secure=%s",
            c.clickhouse_host, c.clickhouse_port, c.clickhouse_user, c.clickhouse_secure,
        )
        self._client = clickhouse_connect.get_client(
            host=c.clickhouse_host,
            port=c.clickhouse_port,
            username=c.clickhouse_user,
            password=c.clickhouse_password,
            database=c.clickhouse_database,
            secure=c.clickhouse_secure,
        )

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    # ---- target resolution -------------------------------------------

    def _database(self, feed) -> str:
        """Resolve the ClickHouse database for a feed.

        target_config.database (per-feed override) wins, then feed.target_schema,
        then the connection-level CLICKHOUSE_DATABASE default.
        """
        cfg = feed.target_config or {}
        return cfg.get("database") or feed.target_schema or self._config.clickhouse_database

    # ---- run lifecycle ------------------------------------------------

    def begin_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "snapshot_append":
            return self._begin_snapshot_append(feed, ctx)
        if feed.load_mode == "full_refresh":
            return self._begin_full_refresh(feed, ctx)
        if feed.load_mode == "incremental":
            return self._begin_incremental(feed, ctx)
        if feed.load_mode == "cdc":
            return self._begin_cdc_seed(feed, ctx)
        raise ValueError(f"ClickHouseSink does not support load_mode={feed.load_mode!r}")

    def write_batch(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        if not rows:
            return 0
        if feed.load_mode == "snapshot_append":
            return self._write_snapshot_append(feed, ctx, rows)
        if feed.load_mode == "full_refresh":
            return self._write_full_refresh(feed, ctx, rows)
        if feed.load_mode == "incremental":
            return self._write_incremental(feed, ctx, rows)
        if feed.load_mode == "cdc":
            return self._write_cdc_seed(feed, ctx, rows)
        raise ValueError(f"ClickHouseSink does not support load_mode={feed.load_mode!r}")

    def commit_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "full_refresh":
            return self._commit_full_refresh(feed, ctx)
        # snapshot_append, incremental and cdc seed commit per-batch

    def rollback_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "full_refresh":
            return self._rollback_full_refresh(feed, ctx)
        # other modes: nothing to undo

    # ---- mode bodies (stubs, filled in by later tasks) ---------------

    def _begin_snapshot_append(self, feed, ctx: RunContext) -> None:
        if ctx.snapshot_date is None:
            raise ValueError("snapshot_append requires ctx.snapshot_date to be set")
        db = self._database(feed)
        table = feed.target_table
        snap_col = feed.snapshot_date_column or "snapshot_date"
        if feed.auto_create_target:
            self._client.command(f"CREATE DATABASE IF NOT EXISTS {_q(db)}")
            self._create_snapshot_table(db, table, feed.columns, feed.primary_key_columns, snap_col)
        self._client.command(
            f"ALTER TABLE {_q(db)}.{_q(table)} DROP PARTITION '{ctx.snapshot_date.isoformat()}'"
        )
        logger.info(
            "ClickHouse snapshot_append: %s.%s dropped partition %s",
            db, table, ctx.snapshot_date,
        )

    def _write_snapshot_append(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = self._database(feed)
        table = feed.target_table
        snap_col = feed.snapshot_date_column or "snapshot_date"
        col_names = ["tenant_id"] + [c.target_column for c in feed.columns] + [snap_col]
        snap_date = ctx.snapshot_date
        tenant = self._config.tenant_id
        coercers = _coercers(feed.columns)
        tuples = [(tenant,) + _row_values(feed.columns, r, coercers) + (snap_date,) for r in rows]
        self._client.insert(f"{_q(db)}.{_q(table)}", tuples, column_names=col_names)
        return len(tuples)

    def _create_snapshot_table(self, db, table, columns, pk_cols, snap_col):
        # `tenant_id` is a plain column here, not part of the sorting key as it is on the
        # replica tables. A snapshot table accumulates a dated copy per day, so reordering
        # its key means dropping history that cannot be re-read from DB2. Add it to the key
        # the next time these tables are rebuilt for another reason.
        col_defs = ["`tenant_id` UInt16 DEFAULT 1"]
        col_defs += [
            f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable)}"
            for c in columns
        ]
        col_defs.append(f"{_q(snap_col)} Date")
        if pk_cols:
            order_by = "(" + ", ".join(_q(c) for c in pk_cols) + f", {_q(snap_col)})"
        else:
            order_by = f"({_q(snap_col)})"
        sql = (
            f"CREATE TABLE IF NOT EXISTS {_q(db)}.{_q(table)} (\n  "
            + ",\n  ".join(col_defs)
            + "\n)\n"
            + "ENGINE = ReplacingMergeTree\n"
            + f"PARTITION BY {_q(snap_col)}\n"
            + f"ORDER BY {order_by}"
        )
        self._client.command(sql)
        self._client.command(
            f"ALTER TABLE {_q(db)}.{_q(table)} ADD COLUMN IF NOT EXISTS `tenant_id` UInt16 DEFAULT 1"
        )

    def _begin_full_refresh(self, feed, ctx: RunContext) -> None:
        db = self._database(feed)
        stg = f"{feed.target_table}__stg"
        if feed.auto_create_target:
            self._client.command(f"CREATE DATABASE IF NOT EXISTS {_q(db)}")
        self._client.command(f"DROP TABLE IF EXISTS {_q(db)}.{_q(stg)}")
        if feed.primary_key_columns:
            order_by = "(" + ", ".join(_q(c) for c in feed.primary_key_columns) + ")"
        else:
            order_by = "tuple()"
        col_defs = [
            f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable)}"
            for c in feed.columns
        ]
        sql = (
            f"CREATE TABLE {_q(db)}.{_q(stg)} (\n  "
            + ",\n  ".join(col_defs)
            + "\n)\n"
            + "ENGINE = MergeTree\n"
            + f"ORDER BY {order_by}"
        )
        self._client.command(sql)
        logger.info("ClickHouse full_refresh: staging %s.%s ready", db, stg)

    def _write_full_refresh(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = self._database(feed)
        stg = f"{feed.target_table}__stg"
        col_names = [c.target_column for c in feed.columns]
        coercers = _coercers(feed.columns)
        tuples = [_row_values(feed.columns, r, coercers) for r in rows]
        self._client.insert(f"{_q(db)}.{_q(stg)}", tuples, column_names=col_names)
        return len(tuples)

    def _commit_full_refresh(self, feed, ctx: RunContext) -> None:
        db = self._database(feed)
        table = feed.target_table
        stg = f"{table}__stg"
        if self._table_exists(db, table):
            self._client.command(
                f"EXCHANGE TABLES {_q(db)}.{_q(table)} AND {_q(db)}.{_q(stg)}"
            )
            self._client.command(f"DROP TABLE {_q(db)}.{_q(stg)}")
            logger.info("ClickHouse full_refresh: swapped %s.%s", db, table)
        else:
            self._client.command(
                f"RENAME TABLE {_q(db)}.{_q(stg)} TO {_q(db)}.{_q(table)}"
            )
            logger.info("ClickHouse full_refresh: promoted staging to %s.%s", db, table)

    def _rollback_full_refresh(self, feed, ctx: RunContext) -> None:
        db = self._database(feed)
        stg = f"{feed.target_table}__stg"
        try:
            self._client.command(f"DROP TABLE IF EXISTS {_q(db)}.{_q(stg)}")
        except Exception:
            logger.warning("ClickHouse: rollback DROP TABLE failed", exc_info=True)

    def _table_exists(self, db: str, table: str) -> bool:
        result = self._client.command(f"EXISTS TABLE {_q(db)}.{_q(table)}")
        # clickhouse-connect returns an int (1 or 0) for EXISTS TABLE
        if isinstance(result, list) and result:
            row = result[0]
            if isinstance(row, (list, tuple)) and row:
                return bool(row[0])
            return bool(row)
        return bool(result)

    def _begin_incremental(self, feed, ctx: RunContext) -> None:
        if not feed.primary_key_columns:
            raise ValueError(
                f"Feed {feed.name} load_mode=incremental requires primary_key_columns"
            )
        db = self._database(feed)
        table = feed.target_table
        if feed.auto_create_target:
            self._client.command(f"CREATE DATABASE IF NOT EXISTS {_q(db)}")
            col_defs = [
                f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable)}"
                for c in feed.columns
            ]
            col_defs.append("`_version` DateTime64(3)")
            order_by = "(" + ", ".join(_q(c) for c in feed.primary_key_columns) + ")"
            sql = (
                f"CREATE TABLE IF NOT EXISTS {_q(db)}.{_q(table)} (\n  "
                + ",\n  ".join(col_defs)
                + "\n)\n"
                + "ENGINE = ReplacingMergeTree(_version)\n"
                + f"ORDER BY {order_by}"
            )
            self._client.command(sql)
            logger.info("ClickHouse incremental: %s.%s ready", db, table)

    def _write_incremental(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = self._database(feed)
        table = feed.target_table
        col_names = [c.target_column for c in feed.columns] + ["_version"]
        version = datetime.now(tz=timezone.utc)
        coercers = _coercers(feed.columns)
        tuples = [_row_values(feed.columns, r, coercers) + (version,) for r in rows]
        self._client.insert(f"{_q(db)}.{_q(table)}", tuples, column_names=col_names)
        return len(tuples)

    # ---- cdc seed ------------------------------------------------------
    #
    # The replica writers (ct-replica-current / ct-replica-raw) own the table
    # DDL. The seed only inserts, at version 0 so any change captured by CDC --
    # before, during or after the seed -- outranks it in the ReplacingMergeTree.

    @staticmethod
    def _cdc_tables(feed) -> list[str]:
        tables = [f"{feed.target_table}_current"]
        if getattr(feed, "keep_history", True):
            tables.append(f"{feed.target_table}_raw")
        return tables

    def _begin_cdc_seed(self, feed, ctx: RunContext) -> None:
        db = feed.target_schema
        missing = [t for t in self._cdc_tables(feed) if not self._table_exists(db, t)]
        if missing:
            raise RuntimeError(
                f"cdc seed: {db}.{', '.join(missing)} do(es) not exist yet. Enable the feed and wait "
                f"for ct-replica-current/ct-replica-raw to create the tables, then seed."
            )
        if (getattr(feed, "source_config", None) or {}).get("final_state") is True:
            # Seed rows carry version 0. A final_state feed shares its table with another
            # feed (the CSnx ship tables write over the plan tables), so on a table that
            # already has rows a seed would lose to every one of them and change nothing.
            current = f"{_q(db)}.{_q(feed.target_table + '_current')}"
            if int(self._client.command(f"SELECT count() FROM {current}") or 0) > 0:
                raise RuntimeError(
                    f"cdc seed: {feed.name} is a final_state feed and {db}.{feed.target_table}_current "
                    f"already has rows. Seed rows are version 0 and would lose to all of them. "
                    f"Backfill with a final-band copy instead (see "
                    f"docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md)."
                )
        ctx.seed_at = datetime.now(tz=timezone.utc)
        logger.info("ClickHouse cdc seed: %s.%s ready (tables=%s)", db, feed.target_table, self._cdc_tables(feed))

    def _write_cdc_seed(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = feed.target_schema
        base = feed.target_table
        cols = [c.target_column for c in feed.columns]
        seed_at = ctx.seed_at
        coercers = _coercers(feed.columns)
        values = [_row_values(feed.columns, r, coercers) for r in rows]

        # A seed row has no commit of its own: `_commit_ts` is the seed time, same as
        # `_captured_at`, so the whole seed lands in one `_raw` partition and ages out
        # together. Real changes carry the DB2 commit time from the IBMSNAP_UOW join.
        tenant = self._config.tenant_id
        current = [(tenant,) + v + (0, 0, seed_at, seed_at) for v in values]
        self._client.insert(
            f"{_q(db)}.{_q(base + '_current')}", current,
            column_names=["tenant_id"] + cols + ["_commitseq", "is_deleted", "_commit_ts", "_captured_at"],
        )
        if getattr(feed, "keep_history", True):
            raw = [(tenant,) + v + ("R", 0, 0, seed_at, seed_at) for v in values]
            self._client.insert(
                f"{_q(db)}.{_q(base + '_raw')}", raw,
                column_names=["tenant_id"] + cols + ["_op", "_commitseq", "_intentseq", "_commit_ts", "_captured_at"],
            )
        return len(rows)
