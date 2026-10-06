"""Resolve the UI-designated ClickHouse connection for local (/values) use.

ct-api owns the Fernet key, so it decrypts the designated connection's secrets
in-process (no HTTP hop) and pushes the target into app.clickhouse.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clickhouse
from app.ai import ch_ai
from app.metrics import ch_builder
from app.crypto import decrypt_secrets
from app.models.app_setting import AppSetting, EVENT_CH_KEY
from app.models.connection import Connection


def _as_int(value, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _as_bool(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


async def resolve_event_clickhouse_params(db: AsyncSession) -> dict | None:
    """Return clickhouse_connect.get_client kwargs for the designated event
    connection, or None when unset / invalid (caller falls back to env)."""
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        return None
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if not conn or not conn.enabled or conn.conn_type != "clickhouse":
        return None
    p = conn.params or {}
    s = decrypt_secrets(conn.secrets_encrypted or "")
    return {
        "host": p.get("host", ""),
        "port": _as_int(p.get("port"), 8443),
        "username": p.get("user", ""),
        "password": s.get("password", ""),
        "database": p.get("database", "ct_events"),
        "secure": _as_bool(p.get("secure"), True),
    }


async def refresh_event_clickhouse(db: AsyncSession) -> None:
    """Resolve the designated connection and push it into both ClickHouse clients.

    ct-api holds three: /values connects as `ct`, Beacon's SQL as the capped `ct_ai`,
    and the measure builder as `ct_metric_builder`. All must point at the same server, or a dashboard card and the assistant answer
    the same question from different databases. Each keeps its own credentials.
    """
    params = await resolve_event_clickhouse_params(db)
    clickhouse.set_clickhouse_params(params)
    ch_ai.set_ch_ai_location(params)
    ch_builder.set_builder_location(params)
