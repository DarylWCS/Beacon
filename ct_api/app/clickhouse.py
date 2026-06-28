"""Thin synchronous ClickHouse query wrapper.

The endpoint calls ch_query via asyncio.to_thread so the async loop is not
blocked. _get_client is module-level (not inlined) so tests can monkeypatch it.
"""

import os
from functools import lru_cache

import clickhouse_connect


@lru_cache(maxsize=1)
def _get_client():
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "ct"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        database=os.getenv("CLICKHOUSE_DATABASE", "ct_events"),
        secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    )


def ch_query(sql: str, params: dict[str, object]) -> list[tuple]:
    return _get_client().query(sql, parameters=params).result_rows


def get_ch_query():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_query
