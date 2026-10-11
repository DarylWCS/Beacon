"""Thin synchronous ClickHouse query wrapper for the /values endpoint.

The client target is env-based by default, but can be overridden at runtime via
set_clickhouse_params() when the operator designates an event-storage ClickHouse
connection in the UI. _get_client is module-level (not inlined) so tests can
monkeypatch it; it is memoized and the cache is cleared whenever the override
changes.
"""

import os
from functools import lru_cache

import clickhouse_connect

# When not None, these kwargs (host/port/username/password/database/secure) are
# passed to clickhouse_connect.get_client instead of the CLICKHOUSE_* env values.
_override: dict | None = None


def set_clickhouse_params(params: dict | None) -> None:
    """Set (or clear, with None) the runtime ClickHouse target and drop the
    cached client so the next query reconnects to the new target."""
    global _override
    _override = params
    _get_client.cache_clear()


# No session: a session admits one query at a time, and cards refresh in parallel
# ("Attempt to execute concurrent queries within the same session"). Nothing here
# relies on session state, and without one the client is safe across threads.
@lru_cache(maxsize=1)
def _get_client():
    if _override is not None:
        return clickhouse_connect.get_client(**_override, autogenerate_session_id=False)
    return clickhouse_connect.get_client(
        autogenerate_session_id=False,
        host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "ct"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        database=os.getenv("CLICKHOUSE_DATABASE", "ct_events"),
        secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    )


def ch_query(sql: str, params: dict[str, object]) -> list[tuple]:
    return _get_client().query(sql, parameters=params).result_rows


def ch_admin():
    """The same client, for writes ct-api owns on that server (ct_admin.tenant_users)."""
    return _get_client()


def get_ch_admin():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_admin


def get_ch_query():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_query
