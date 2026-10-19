"""The tenant ct-odata serves: the one its ClickHouse user is registered to read.

The tenant_scope row policy decides what that user sees (tenancy phase 4); ct-odata also
filters on the tenant itself. A service account reads every tenant, an unregistered one
reads nothing, so either is a problem ct-odata reports instead of serving data.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.ddl import TENANT_SERVICE_USERS
from app.models.tenant import TenantReader


async def tenant_of(db: AsyncSession, clickhouse_user: str | None) -> tuple[int | None, str | None]:
    """(tenant_id, None) for a registered reader, else (None, why not)."""
    if clickhouse_user is None:
        return None, "no OData connection designated"
    if clickhouse_user in TENANT_SERVICE_USERS:
        return None, (f"the OData connection signs in as {clickhouse_user or '(blank)'!s}, a service "
                      "account that reads every tenant; use a reader account such as ct_odata_reader")
    reader = await db.get(TenantReader, clickhouse_user)
    if reader is None:
        return None, (f"{clickhouse_user} is not registered to a tenant; "
                      f"PUT /api/v1/tenants/readers/{clickhouse_user}")
    return reader.tenant_id, None
