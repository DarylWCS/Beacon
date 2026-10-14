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

from app.clickhouse import read_timeouts


@dataclass(frozen=True)
class ChResult:
    """Column names as well as rows: the assistant renders a table, not a tuple."""
    columns: tuple[str, ...]
    rows: list[tuple]
    elapsed_ms: int
    types: tuple[str, ...] = ()             # ClickHouse type names, same order as columns

    @property
    def row_count(self) -> int:
        return len(self.rows)


# Where to connect, when the Connections screen has chosen a server. Only the
# location is taken from it -- host, port, database, TLS. The credentials below are
# never overridden: `ct_ai` is a deliberately capped read-only login (see
# clickhouse/access/ct_ai_user.sql) and model-authored SQL must keep running as it,
# whatever a connection record happens to hold.
_location: dict | None = None

_LOCATION_KEYS = ("host", "port", "database", "secure")


def set_ch_ai_location(params: dict | None) -> None:
    """Point Beacon's SQL at the server chosen in the UI (or back to env, with None).

    Called alongside the /values client so the two cannot drift apart: before this,
    changing the event-storage connection moved /values but left Beacon querying
    whatever CLICKHOUSE_HOST said, and nothing surfaced the split.
    """
    global _location
    _location = {k: params[k] for k in _LOCATION_KEYS if k in params} if params else None
    _get_client.cache_clear()


# No session: a session admits one query at a time, and cards refresh in parallel
# ("Attempt to execute concurrent queries within the same session"). Nothing here
# relies on session state, and without one the client is safe across threads.
@lru_cache(maxsize=1)
def _get_client():
    where = _location or {
        "host": os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        "port": int(os.getenv("CLICKHOUSE_PORT", "8123")),
        "database": os.getenv("CLICKHOUSE_DATABASE", "ct_events"),
        "secure": os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    }
    return clickhouse_connect.get_client(
        autogenerate_session_id=False,
        **read_timeouts(),
        username=os.getenv("CLICKHOUSE_AI_USER", "ct_ai"),
        password=os.getenv("CLICKHOUSE_AI_PASSWORD", ""),
        **where,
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
        types=tuple(t.name for t in result.column_types),
    )


def get_ch_ai_query():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_ai_query
