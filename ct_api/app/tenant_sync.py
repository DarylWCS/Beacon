"""Copy the tenant reader registry to ClickHouse for the tenant row policies.

ct_admin.tenant_users is a ReplacingMergeTree(version, is_deleted): every sync writes a
new version of each reader of an enabled tenant and a deletion for every user that is no
longer one, so the mapping the dictionary reads is never empty mid-update. Readers of a
disabled tenant are removed, so they read nothing (fail closed). The objects are created
by scripts/clickhouse/reporting/reporting_70_tenant_scope.py (admin).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant import Tenant, TenantReader

log = logging.getLogger("ct_api.tenant_sync")

TABLE = "ct_admin.tenant_users"
DICTIONARY = "ct_admin.tenant_of_user"


async def wanted_mapping(db: AsyncSession) -> dict[str, int]:
    rows = (await db.execute(
        select(TenantReader.clickhouse_user, TenantReader.tenant_id)
        .join(Tenant, Tenant.id == TenantReader.tenant_id)
        .where(Tenant.enabled.is_(True)))).all()
    return {user: int(tenant) for user, tenant in rows}


def _write(client, wanted: dict[str, int]) -> None:
    current = {r[0] for r in client.query(
        f"SELECT user FROM {TABLE} FINAL WHERE is_deleted = 0").result_rows}
    now = datetime.now(timezone.utc)
    rows = [(user, tenant, now, 0) for user, tenant in sorted(wanted.items())]
    rows += [(user, 0, now, 1) for user in sorted(current - set(wanted))]
    if rows:
        client.insert(TABLE, rows, column_names=["user", "tenant_id", "version", "is_deleted"])
    client.command(f"SYSTEM RELOAD DICTIONARY {DICTIONARY}")


async def sync_tenant_readers(db: AsyncSession, ch_admin) -> str:
    """Write the registry to ClickHouse. Returns '' on success, else the error (logged);
    the registry change itself stands and the next sync catches up."""
    wanted = await wanted_mapping(db)
    try:
        await asyncio.to_thread(_write, ch_admin(), wanted)
        return ""
    except Exception as e:  # noqa: BLE001
        log.warning("tenant reader sync to %s failed: %s", TABLE, e)
        return str(e).splitlines()[0][:500] if str(e) else type(e).__name__
