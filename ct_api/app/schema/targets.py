"""ClickHouse clients for schema targets, from their `connections` row.

A target is read with the connection's own credentials (on Cloud that is `default`).
Unlike the dashboard clients there is no short read timeout: a check reads every system
table of an estate, and an idle Cloud service can take minutes to wake (the tenant check
timed out at 45 s on 19 Oct 2026).
"""
from __future__ import annotations

import os

import clickhouse_connect
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.connection import Connection
from app.models.schema import SchemaTarget

TIMEOUT_S = int(os.getenv("CT_SCHEMA_TIMEOUT_S", "300"))


class TargetError(Exception):
    """The target's connection cannot be used (missing, disabled, not ClickHouse)."""


def connection_params(conn: Connection) -> dict:
    """clickhouse_connect.get_client kwargs for a ClickHouse connection. No database:
    a check must work on a server where none of ours exist yet."""
    if conn.conn_type != "clickhouse":
        raise TargetError(f"connection {conn.name!r} is {conn.conn_type}, not clickhouse")
    if not conn.enabled:
        raise TargetError(f"connection {conn.name!r} is disabled")
    # Imported here, not at module level: ct-api imports this module at start-up, and a
    # name bound then would miss a reload of app.crypto (the test suite reloads it).
    from app.crypto import decrypt_secrets
    from app.event_connection import _as_bool, _as_int
    p = conn.params or {}
    s = decrypt_secrets(conn.secrets_encrypted or "")
    return {
        "host": p.get("host", ""),
        "port": _as_int(p.get("port"), 8443),
        "username": p.get("user", ""),
        "password": s.get("password", ""),
        "secure": _as_bool(p.get("secure"), True),
    }


async def target_params(db: AsyncSession, target: SchemaTarget) -> dict:
    conn = await db.get(Connection, target.connection_id)
    if conn is None:
        raise TargetError(f"target {target.name!r}: its connection no longer exists")
    return connection_params(conn)


class TargetClient:
    """The few calls the schema manager makes, so tests can pass a fake."""

    def __init__(self, params: dict):
        self.user = params.get("username") or "default"
        self._client = clickhouse_connect.get_client(
            **params, autogenerate_session_id=False,
            connect_timeout=TIMEOUT_S, send_receive_timeout=TIMEOUT_S)

    def query(self, sql: str, params: dict | None = None) -> list[tuple]:
        return self._client.query(sql, parameters=params or {}).result_rows

    def command(self, sql: str) -> None:
        self._client.command(sql)

    def insert(self, table: str, rows: list[tuple], columns: list[str]) -> None:
        """Same shape as app/metrics/ch_builder.Builder.insert, so a writer that takes a
        builder (the metric support tables at bootstrap) can be handed a target instead."""
        self._client.insert(table, rows, column_names=columns)

    @property
    def raw(self):
        """The clickhouse_connect client, for the few writers that need insert()."""
        return self._client


async def client_for(db: AsyncSession, target: SchemaTarget) -> TargetClient:
    return TargetClient(await target_params(db, target))
