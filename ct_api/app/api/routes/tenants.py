"""The tenant registry: tenants, their companies, and which tenant each user is in.

Tenants are disabled, never deleted: their id is on every stored row. A company never
moves between tenants, so there is no way to change a company's tenant_id.
"""
import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.atlas.deps import current_user
from app.clickhouse import get_ch_admin, get_ch_query
from app.db import get_db
from app.metrics.ddl import REPORTING_DB
from app.metrics.tz import ZoneError, validate_zone
from app.models.tenant import Tenant, TenantCompany, TenantReader, UserTenant
from app.schemas.tenant import (
    CompanyResponse, CompanyUpsert, DiscoverResponse, ReaderResponse, ReaderSyncResponse,
    ReaderUpdate, ScopeResponse, TenantCreate, TenantResponse, TenantUpdate, UserTenantResponse,
    UserTenantUpdate, check_company_code,
)
from app.tenant_sync import sync_tenant_readers
from app.tenancy import Scope, current_scope

router = APIRouter(prefix="/tenants", tags=["tenants"])

TZ_NOTE = ("Every event measure buckets in the tenant's zone. Rebuild them with "
           "POST /api/v1/accumulators/build.")


def _zone(name: str) -> str:
    try:
        return validate_zone(name.strip())
    except ZoneError as e:
        raise HTTPException(422, str(e))


async def _tenant(db: AsyncSession, tenant_id: int) -> Tenant:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(404, "Tenant not found")
    return tenant


async def _companies(db: AsyncSession, tenant_id: int) -> list[TenantCompany]:
    return list((await db.execute(
        select(TenantCompany).where(TenantCompany.tenant_id == tenant_id)
        .order_by(TenantCompany.company_code))).scalars())


# ------------------------------------------------------------------ scope

@router.get("/scope", response_model=ScopeResponse)
async def get_scope(scope: Scope = Depends(current_scope), db: AsyncSession = Depends(get_db)):
    """The current user's tenant: what every read is limited to."""
    tenant = await _tenant(db, scope.tenant_id)
    return ScopeResponse(user=current_user(), tenant_id=tenant.id, tenant_name=tenant.name,
                         timezone=scope.tz)


# ------------------------------------------------------------------ isolation check

@router.get("/policy-check")
async def get_policy_check(db: AsyncSession = Depends(get_db)):
    """The last nightly tenant isolation check (null before the first run)."""
    from app.tenant_check import last_result
    return await last_result(db)


@router.post("/policy-check")
async def run_policy_check(db: AsyncSession = Depends(get_db), ch=Depends(get_ch_query)):
    """Run the tenant isolation check now: tables without a tenant_scope policy and reader
    accounts without a tenant. A failure raises the Beacon alert; a pass clears it."""
    from app.tenant_check import run_check
    return await run_check(db, ch)


# ------------------------------------------------------------------ users
# Declared before /{tenant_id} so "users" is never read as a tenant id.

@router.get("/users", response_model=list[UserTenantResponse])
async def list_user_tenants(db: AsyncSession = Depends(get_db)):
    return list((await db.execute(select(UserTenant).order_by(UserTenant.user))).scalars())


@router.put("/users/{user}", response_model=UserTenantResponse)
async def set_user_tenant(user: str, data: UserTenantUpdate, db: AsyncSession = Depends(get_db)):
    await _tenant(db, data.tenant_id)
    link = await db.get(UserTenant, user)
    if link is None:
        link = UserTenant(user=user, tenant_id=data.tenant_id)
        db.add(link)
    else:
        link.tenant_id = data.tenant_id
    await db.commit()
    await db.refresh(link)
    return link


@router.delete("/users/{user}", status_code=204)
async def remove_user_tenant(user: str, db: AsyncSession = Depends(get_db)):
    link = await db.get(UserTenant, user)
    if link is None:
        raise HTTPException(404, "User has no tenant")
    await db.delete(link)
    await db.commit()


# ------------------------------------------------------------------ ClickHouse readers
# Accounts that read ct_reporting directly. The tenant row policies look them up in
# ct_admin.tenant_users, which every change here rewrites; an unlisted account reads
# nothing through ct_reporting.

_CH_USER_RE = re.compile(r"^[A-Za-z0-9_.@:-]{1,100}$")


async def _readers(db: AsyncSession) -> list[TenantReader]:
    return list((await db.execute(select(TenantReader).order_by(TenantReader.clickhouse_user))).scalars())


async def _synced(db: AsyncSession, ch_admin) -> ReaderSyncResponse:
    error = await sync_tenant_readers(db, ch_admin)
    return ReaderSyncResponse(readers=await _readers(db), synced=not error, sync_error=error)


@router.get("/readers", response_model=list[ReaderResponse])
async def list_readers(db: AsyncSession = Depends(get_db)):
    return await _readers(db)


@router.put("/readers/{clickhouse_user}", response_model=ReaderSyncResponse)
async def set_reader(clickhouse_user: str, data: ReaderUpdate, db: AsyncSession = Depends(get_db),
                     ch_admin=Depends(get_ch_admin)):
    if not _CH_USER_RE.match(clickhouse_user):
        raise HTTPException(422, f"{clickhouse_user!r} is not a ClickHouse user name")
    await _tenant(db, data.tenant_id)
    reader = await db.get(TenantReader, clickhouse_user)
    if reader is None:
        db.add(TenantReader(clickhouse_user=clickhouse_user, tenant_id=data.tenant_id))
    else:
        reader.tenant_id = data.tenant_id
    await db.commit()
    return await _synced(db, ch_admin)


@router.delete("/readers/{clickhouse_user}", response_model=ReaderSyncResponse)
async def remove_reader(clickhouse_user: str, db: AsyncSession = Depends(get_db),
                        ch_admin=Depends(get_ch_admin)):
    reader = await db.get(TenantReader, clickhouse_user)
    if reader is None:
        raise HTTPException(404, "Reader not found")
    await db.delete(reader)
    await db.commit()
    return await _synced(db, ch_admin)


@router.post("/readers/sync", response_model=ReaderSyncResponse)
async def sync_readers(db: AsyncSession = Depends(get_db), ch_admin=Depends(get_ch_admin)):
    """Rewrite ct_admin.tenant_users from the registry (after a failed sync, or a new server)."""
    return await _synced(db, ch_admin)


# ------------------------------------------------------------------ tenants

@router.get("", response_model=list[TenantResponse])
async def list_tenants(db: AsyncSession = Depends(get_db)):
    return list((await db.execute(select(Tenant).order_by(Tenant.id))).scalars())


@router.get("/{tenant_id}", response_model=TenantResponse)
async def get_tenant(tenant_id: int, db: AsyncSession = Depends(get_db)):
    return await _tenant(db, tenant_id)


@router.post("", response_model=TenantResponse, status_code=201)
async def create_tenant(data: TenantCreate, db: AsyncSession = Depends(get_db)):
    if await db.get(Tenant, data.id) is not None:
        raise HTTPException(409, f"Tenant {data.id} already exists")
    tenant = Tenant(id=data.id, name=data.name.strip(), timezone=_zone(data.timezone),
                    enabled=data.enabled)
    db.add(tenant)
    await db.commit()
    await db.refresh(tenant)
    return tenant


@router.put("/{tenant_id}", response_model=TenantResponse)
async def update_tenant(tenant_id: int, data: TenantUpdate, db: AsyncSession = Depends(get_db),
                        ch_admin=Depends(get_ch_admin)):
    tenant = await _tenant(db, tenant_id)
    changes = data.model_dump(exclude_unset=True)
    zone_changed = False
    if changes.get("timezone") is not None:
        zone = _zone(changes["timezone"])
        zone_changed = zone != tenant.timezone
        tenant.timezone = zone
    if changes.get("name") is not None:
        tenant.name = changes["name"].strip()
    enabled_changed = changes.get("enabled") is not None and changes["enabled"] != tenant.enabled
    if changes.get("enabled") is not None:
        tenant.enabled = changes["enabled"]
    if "insight_daily_tokens" in changes:
        tenant.insight_daily_tokens = changes["insight_daily_tokens"]
    await db.commit()
    if enabled_changed:            # a disabled tenant's readers must stop reading at once
        await sync_tenant_readers(db, ch_admin)
    await db.refresh(tenant)
    return TenantResponse.model_validate(tenant).model_copy(
        update={"note": TZ_NOTE if zone_changed else ""})


# ------------------------------------------------------------------ companies

@router.get("/{tenant_id}/companies", response_model=list[CompanyResponse])
async def list_companies(tenant_id: int, db: AsyncSession = Depends(get_db)):
    await _tenant(db, tenant_id)
    return await _companies(db, tenant_id)


@router.put("/{tenant_id}/companies/{company_code}", response_model=CompanyResponse)
async def upsert_company(tenant_id: int, company_code: str, data: CompanyUpsert,
                         db: AsyncSession = Depends(get_db)):
    await _tenant(db, tenant_id)
    try:
        code = check_company_code(company_code)
    except ValueError as e:
        raise HTTPException(422, str(e))
    company = await db.get(TenantCompany, (tenant_id, code))
    if company is None:
        company = TenantCompany(tenant_id=tenant_id, company_code=code)
        db.add(company)
    company.name = data.name.strip()
    company.enabled = data.enabled
    await db.commit()
    await db.refresh(company)
    return company


@router.delete("/{tenant_id}/companies/{company_code}", status_code=204)
async def remove_company(tenant_id: int, company_code: str, db: AsyncSession = Depends(get_db)):
    company = await db.get(TenantCompany, (tenant_id, company_code))
    if company is None:
        raise HTTPException(404, "Company not found")
    await db.delete(company)
    await db.commit()


@router.post("/{tenant_id}/companies/discover", response_model=DiscoverResponse)
async def discover_companies(tenant_id: int, db: AsyncSession = Depends(get_db),
                             ch=Depends(get_ch_query)):
    """Add every company the tenant's warehouses carry (ct_reporting.dv_warehouse) that
    the registry does not list yet. Names stay blank for an admin to fill in."""
    await _tenant(db, tenant_id)
    sql = (f"SELECT DISTINCT toString(company_code) FROM {REPORTING_DB}.dv_warehouse "
           f"WHERE tenant_id = {{t:UInt16}} ORDER BY 1")
    try:
        rows = await asyncio.to_thread(ch, sql, {"t": tenant_id})
    except Exception as e:
        raise HTTPException(503, f"ClickHouse query failed: {e}")
    known = {c.company_code for c in await _companies(db, tenant_id)}
    added = []
    for (code,) in rows:
        code = (code or "").strip()
        if not code or code in known:
            continue
        try:
            check_company_code(code)
        except ValueError:
            continue
        db.add(TenantCompany(tenant_id=tenant_id, company_code=code, name="", enabled=True))
        known.add(code)
        added.append(code)
    await db.commit()
    return DiscoverResponse(added=added, companies=await _companies(db, tenant_id))
