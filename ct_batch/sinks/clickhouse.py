"""ClickHouseSink — batch-feed sink writing to ClickHouse Cloud.

Supports all three load modes:
  - snapshot_append: ReplacingMergeTree partitioned by snapshot_date,
    DROP PARTITION today, INSERT.
  - full_refresh:    MergeTree staging swap via EXCHANGE TABLES.
  - incremental:     ReplacingMergeTree(_version), insert-only.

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


# ClickHouse temporal ranges. Date is UInt16 days from epoch; DateTime64 is
# wider. DB2 uses out-of-range sentinels (e.g. 1001-01-01 for "no date") that
# clickhouse-connect cannot encode ("Unable to create native array"). Clamp any
# out-of-range value to the 1970-01-01 epoch rather than failing the whole load.
_CH_DATE_MIN = date(1970, 1, 1)
_CH_DATE_MAX = date(2149, 6, 6)
_CH_DATETIME_MIN = date(1900, 1, 1)
_CH_DATETIME_MAX = date(2299, 12, 31)
_CH_EPOCH_DATETIME = datetime(1970, 1, 1)


def _coerce_temporal(v):
    """Coerce temporal values for ClickHouse insertion:
      - date/datetime outside ClickHouse's representable range -> 1970-01-01 epoch
      - datetime.time -> ISO string (ClickHouse has no time-of-day type; TIME
        columns map to String, and clickhouse-connect cannot encode a time object)
    Non-temporal values (and None) pass through unchanged.

    datetime is a subclass of date, so it is checked first. The range check uses
    the date component to stay agnostic to tz-aware vs naive datetimes.
    """
    if isinstance(v, datetime):
        d = v.date()
        if d < _CH_DATETIME_MIN or d > _CH_DATETIME_MAX:
            return _CH_EPOCH_DATETIME
        return v
    if isinstance(v, date):
        if v < _CH_DATE_MIN or v > _CH_DATE_MAX:
            return _CH_DATE_MIN
        return v
    if isinstance(v, time):
        # ClickHouse has no time-of-day type (TIME maps to String); render to
        # an ISO string so clickhouse-connect can encode it.
        return v.isoformat()
    return v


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
        raise ValueError(f"ClickHouseSink does not support load_mode={feed.load_mode!r}")

    def commit_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "full_refresh":
            return self._commit_full_refresh(feed, ctx)
        # snapshot_append and incremental commit per-batch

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
        col_names = [c.target_column for c in feed.columns] + [snap_col]
        snap_date = ctx.snapshot_date
        tuples = [
            tuple(_coerce_temporal(r.get(c.target_column)) for c in feed.columns) + (snap_date,)
            for r in rows
        ]
        self._client.insert(f"{_q(db)}.{_q(table)}", tuples, column_names=col_names)
        return len(tuples)

    def _create_snapshot_table(self, db, table, columns, pk_cols, snap_col):
        col_defs = [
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
        tuples = [tuple(_coerce_temporal(r.get(c.target_column)) for c in feed.columns) for r in rows]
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
        tuples = [
            tuple(_coerce_temporal(r.get(c.target_column)) for c in feed.columns) + (version,)
            for r in rows
        ]
        self._client.insert(f"{_q(db)}.{_q(table)}", tuples, column_names=col_names)
        return len(tuples)
