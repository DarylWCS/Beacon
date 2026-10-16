"""ClickHouse access for building measure views, as `ct_metric_builder`.

A third client, deliberately. app/clickhouse.py connects as `ct` and serves /values;
app/ai/ch_ai.py connects as the capped read-only `ct_ai`. This one can create and drop
views in ct_reporting and tables in ct_metric, and nothing on ct_master
(clickhouse/access/ct_metric_builder.sql). It is the definer of every kv_ view, so
what it can read is what those views can read.

Location follows the event ClickHouse connection chosen in the Config UI, like ct_ai
(decision D9): views are built on the server /values reads. Credentials never come from
the connection record.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

import clickhouse_connect

_location: dict | None = None
_LOCATION_KEYS = ("host", "port", "secure")


def set_builder_location(params: dict | None) -> None:
    global _location
    _location = {k: params[k] for k in _LOCATION_KEYS if k in params} if params else None
    _get_client.cache_clear()


def builder_location_key() -> str:
    """Which server the builder writes to, for callers that remember per-server state
    (app/budgets/sync.py ensures its table once per server)."""
    where = _location or {"host": os.getenv("CLICKHOUSE_HOST", "clickhouse"),
                          "port": os.getenv("CLICKHOUSE_PORT", "8123")}
    return f"{where.get('host')}:{where.get('port')}"


# No session: a session admits one query at a time, and cards refresh in parallel
# ("Attempt to execute concurrent queries within the same session"). Nothing here
# relies on session state, and without one the client is safe across threads.
@lru_cache(maxsize=1)
def _get_client():
    where = _location or {
        "host": os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        "port": int(os.getenv("CLICKHOUSE_PORT", "8123")),
        "secure": os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    }
    return clickhouse_connect.get_client(
        autogenerate_session_id=False,
        username=os.getenv("CLICKHOUSE_BUILDER_USER", "ct_metric_builder"),
        password=os.getenv("CLICKHOUSE_BUILDER_PASSWORD", ""),
        **where,
    )


@dataclass
class Builder:
    """What builder.py needs from ClickHouse. A test passes a fake with the same methods."""

    def command(self, sql: str) -> None:
        _get_client().command(sql)

    def query(self, sql: str, params: dict | None = None) -> list[tuple]:
        return _get_client().query(sql, parameters=params or {}).result_rows

    def insert(self, table: str, rows: list[tuple], columns: list[str]) -> None:
        """Rows into a table the builder owns (budgets, app/budgets/sync.py)."""
        _get_client().insert(table, rows, column_names=columns)

    def refresh_and_wait(self, mv: str) -> str:
        """Run one refresh of a refreshable MV now and wait for it to finish.

        Returns '' on success, or the refresh's error text. SYSTEM WAIT VIEW blocks until
        the refresh it was asked for completes and raises if that refresh failed, so there
        is no polling and no chance of reading the previous refresh's result."""
        self.command(f"SYSTEM REFRESH VIEW {mv}")
        try:
            self.command(f"SYSTEM WAIT VIEW {mv}")
        except Exception as e:  # noqa: BLE001 -- the refresh's own error is the message we want
            return str(e)
        return ""


def get_builder() -> Builder:
    """FastAPI dependency; overridden in tests via app.dependency_overrides."""
    return Builder()
