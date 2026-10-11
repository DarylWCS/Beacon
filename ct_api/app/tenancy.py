"""Who the request is for: the tenant registry seen from the rest of the API.

Design: docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.atlas.deps import DEFAULT_USER, current_user
from app.db import get_db
from app.models.tenant import Tenant, UserTenant

logger = logging.getLogger(__name__)

# The tenant this deployment captures for. Same variable, and the same value, as on
# cdc-service, the replica writers and ct-batch, which stamp it on every row.
DEFAULT_TENANT_ID = int(os.getenv("TENANT_ID", "1"))
DEFAULT_TENANT_NAME = os.getenv("CT_TENANT_NAME", "Clicks")


@dataclass(frozen=True)
class Scope:
    """What a request may read: one tenant, every company in it (D6)."""
    tenant_id: int
    tz: str


async def legacy_timezone(db: AsyncSession) -> str:
    """The zone before the registry existed: app_settings, else CT_TENANT_TZ, else the
    default. Seeds the first tenant and covers a database that has not been seeded."""
    from app.metrics.tz import DEFAULT_TZ, TENANT_TZ_KEY
    from app.models.app_setting import AppSetting
    row = (await db.execute(select(AppSetting).where(AppSetting.key == TENANT_TZ_KEY))).scalar_one_or_none()
    return (row.value if row and row.value else None) or os.getenv("CT_TENANT_TZ") or DEFAULT_TZ


async def seed_tenants(db: AsyncSession) -> None:
    """Idempotent: create the deployment's tenant and put the default user in it."""
    if await db.get(Tenant, DEFAULT_TENANT_ID) is None:
        db.add(Tenant(id=DEFAULT_TENANT_ID, name=DEFAULT_TENANT_NAME,
                      timezone=await legacy_timezone(db), enabled=True))
        await db.flush()
        logger.info("seeded tenant %s (%s)", DEFAULT_TENANT_ID, DEFAULT_TENANT_NAME)
    if await db.get(UserTenant, DEFAULT_USER) is None:
        db.add(UserTenant(user=DEFAULT_USER, tenant_id=DEFAULT_TENANT_ID))
    await db.commit()


async def enabled_tenant_zones(db: AsyncSession) -> dict[int, str]:
    """{tenant_id: zone} for every enabled tenant: the zones event measures bucket in.
    Before the registry is seeded, the deployment's tenant in the legacy zone."""
    rows = (await db.execute(select(Tenant).where(Tenant.enabled.is_(True)).order_by(Tenant.id))).scalars().all()
    if rows:
        return {t.id: t.timezone for t in rows}
    return {DEFAULT_TENANT_ID: await legacy_timezone(db)}


async def scope_for(db: AsyncSession, user: str) -> Scope:
    """The user's scope. No tenant, or a disabled one, is a 403: never 'all tenants'."""
    from app.metrics.tz import ZoneError, tenant_tz
    link = await db.get(UserTenant, user)
    if link is None:
        raise HTTPException(403, f"user {user!r} is not assigned to a tenant")
    tenant = await db.get(Tenant, link.tenant_id)
    if tenant is None or not tenant.enabled:
        raise HTTPException(403, f"tenant {link.tenant_id} is not enabled")
    try:
        return Scope(tenant_id=tenant.id, tz=await tenant_tz(db, tenant.id))
    except ZoneError as e:
        raise HTTPException(500, f"Tenant time zone: {e}")


async def current_scope(db: AsyncSession = Depends(get_db)) -> Scope:
    """FastAPI dependency: the scope of the current user."""
    return await scope_for(db, current_user())
