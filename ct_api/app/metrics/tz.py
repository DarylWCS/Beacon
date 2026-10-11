"""The tenant's time zone, which every measure view buckets in.

Buckets are tenant-local wall-clock stored as a time-zone-naive DateTime (plan A1).
That is only well defined for a zone without daylight saving: in a DST zone the
fall-back hour maps two UTC hours onto one bucket and the spring-forward hour is
empty. Such zones are refused until that rule is decided (D7).
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_TZ = "Africa/Johannesburg"
TENANT_TZ_KEY = "tenant_timezone"


class ZoneError(ValueError):
    """An unknown time zone, or one with daylight saving."""


def validate_zone(name: str) -> str:
    try:
        zone = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as e:
        raise ZoneError(f"unknown time zone {name!r}") from e
    year = datetime.now().year
    jan = datetime(year, 1, 1, tzinfo=zone).utcoffset()
    jul = datetime(year, 7, 1, tzinfo=zone).utcoffset()
    if jan != jul:
        raise ZoneError(f"{name} uses daylight saving; DST zones are not supported yet (D7)")
    return name


async def tenant_tz(db: AsyncSession, tenant_id: int | None = None) -> str:
    """The tenant's zone from the registry (one zone per tenant, D1). `tenant_id`
    defaults to this deployment's tenant. Before the registry is seeded, falls back to
    app_settings, else CT_TENANT_TZ, else Africa/Johannesburg."""
    from app.models.tenant import Tenant
    from app.tenancy import DEFAULT_TENANT_ID, legacy_timezone
    tenant = await db.get(Tenant, DEFAULT_TENANT_ID if tenant_id is None else tenant_id)
    if tenant is not None:
        return validate_zone(tenant.timezone)
    if tenant_id is not None:
        raise ZoneError(f"tenant {tenant_id} does not exist")
    return validate_zone(await legacy_timezone(db))
