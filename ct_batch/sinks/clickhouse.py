"""ClickHouseSink — batch-feed sink writing to ClickHouse Cloud.

Supports all three load modes:
  - snapshot_append: ReplacingMergeTree partitioned by snapshot_date,
    DROP PARTITION today, INSERT.
  - full_refresh:    MergeTree staging swap via EXCHANGE TABLES.
  - incremental:     ReplacingMergeTree(_version), insert-only.

`feed.target_schema` maps to a ClickHouse database; `feed.target_table`
maps to a ClickHouse table. Identifiers are always backtick-quoted
because feed names come from user input.
"""

import logging
import re
from datetime import datetime, date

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

    def _begin_snapshot_append(self, feed, ctx): raise NotImplementedError
    def _write_snapshot_append(self, feed, ctx, rows): raise NotImplementedError
    def _begin_full_refresh(self, feed, ctx): raise NotImplementedError
    def _write_full_refresh(self, feed, ctx, rows): raise NotImplementedError
    def _commit_full_refresh(self, feed, ctx): raise NotImplementedError
    def _rollback_full_refresh(self, feed, ctx): raise NotImplementedError
    def _begin_incremental(self, feed, ctx): raise NotImplementedError
    def _write_incremental(self, feed, ctx, rows): raise NotImplementedError
