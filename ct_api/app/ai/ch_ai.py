"""ClickHouse access for model-authored SQL.

A second client, deliberately. app/clickhouse.py connects as `ct`, which can write and
run DDL, and serves /values. This one connects as `ct_ai`, which is read-only, capped,
and granted SELECT on exactly three databases (clickhouse/access/ct_ai_user.sql). The
assistant can never borrow the other one's rights because it never sees that client.

Mirrors app/clickhouse.py's shape -- module-level `_get_client` so tests can monkeypatch
it, and a `get_ch_ai_query` dependency so an endpoint test can override it outright.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from functools import lru_cache

import clickhouse_connect


@dataclass(frozen=True)
class ChResult:
    """Column names as well as rows: the assistant renders a table, not a tuple."""
    columns: tuple[str, ...]
    rows: list[tuple]
    elapsed_ms: int

    @property
    def row_count(self) -> int:
        return len(self.rows)


@lru_cache(maxsize=1)
def _get_client():
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_AI_USER", "ct_ai"),
        password=os.getenv("CLICKHOUSE_AI_PASSWORD", ""),
        database=os.getenv("CLICKHOUSE_DATABASE", "ct_events"),
        secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    )


def ch_ai_query(sql: str, params: dict | None = None) -> ChResult:
    """Run already-validated SQL. Exceptions propagate: the caller turns a ClickHouse
    error into a tool result the model can read and correct, which is the whole point
    of letting it retry."""
    started = time.monotonic()
    result = _get_client().query(sql, parameters=params or {})
    return ChResult(
        columns=tuple(result.column_names),
        rows=list(result.result_rows),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )


def get_ch_ai_query():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_ai_query
