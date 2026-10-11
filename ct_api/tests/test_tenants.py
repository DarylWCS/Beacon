import pytest

from app.clickhouse import get_ch_query
from app.main import app
from app.metrics.tz import ZoneError, tenant_tz
from app.models.app_setting import AppSetting
from app.models.tenant import Tenant, UserTenant
from app.tenancy import DEFAULT_TENANT_ID, scope_for, seed_tenants


@pytest.mark.asyncio
async def test_seed_takes_the_old_setting_and_is_idempotent(db_session):
    db_session.add(AppSetting(key="tenant_timezone", value="UTC"))
    await db_session.commit()
    await seed_tenants(db_session)
    await seed_tenants(db_session)
    tenant = await db_session.get(Tenant, DEFAULT_TENANT_ID)
    assert tenant.timezone == "UTC" and tenant.enabled
    assert (await db_session.get(UserTenant, "maya")).tenant_id == DEFAULT_TENANT_ID


@pytest.mark.asyncio
async def test_tenant_tz_per_tenant(db_session):
    # Not seeded: the deployment's tenant falls back to the default zone.
    assert await tenant_tz(db_session) == "Africa/Johannesburg"
    db_session.add_all([Tenant(id=1, name="A", timezone="UTC"),
                        Tenant(id=2, name="B", timezone="Asia/Kolkata")])
    await db_session.commit()
    assert await tenant_tz(db_session) == "UTC"
    assert await tenant_tz(db_session, 2) == "Asia/Kolkata"
    with pytest.raises(ZoneError):
        await tenant_tz(db_session, 9)


@pytest.mark.asyncio
async def test_scope_fails_closed(db_session):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        await scope_for(db_session, "nobody")
    assert e.value.status_code == 403
    db_session.add_all([Tenant(id=2, name="B", timezone="UTC", enabled=False),
                        UserTenant(user="bob", tenant_id=2)])
    await db_session.commit()
    with pytest.raises(HTTPException) as e:
        await scope_for(db_session, "bob")
    assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_tenant_crud(client):
    r = await client.post("/api/v1/tenants", json={"id": 2, "name": "Second", "timezone": "Asia/Kolkata"})
    assert r.status_code == 201 and r.json()["timezone"] == "Asia/Kolkata"
    assert (await client.post("/api/v1/tenants", json={"id": 2, "name": "X", "timezone": "UTC"})).status_code == 409
    r = await client.post("/api/v1/tenants", json={"id": 3, "name": "DST", "timezone": "Europe/London"})
    assert r.status_code == 422 and "daylight saving" in r.text
    assert (await client.post("/api/v1/tenants", json={"id": 70000, "name": "Big", "timezone": "UTC"})).status_code == 422

    r = await client.put("/api/v1/tenants/2", json={"timezone": "UTC"})
    assert r.status_code == 200 and "Rebuild" in r.json()["note"]
    r = await client.put("/api/v1/tenants/2", json={"name": "Renamed"})
    assert r.json()["name"] == "Renamed" and r.json()["note"] == ""
    assert [t["id"] for t in (await client.get("/api/v1/tenants")).json()] == [2]
    assert (await client.get("/api/v1/tenants/9")).status_code == 404


@pytest.mark.asyncio
async def test_companies_are_per_tenant(client):
    for tid in (1, 2):
        await client.post("/api/v1/tenants", json={"id": tid, "name": f"T{tid}", "timezone": "UTC"})
    # The same cpy_cd in two tenants is two companies.
    assert (await client.put("/api/v1/tenants/1/companies/01", json={"name": "Clicks"})).status_code == 200
    assert (await client.put("/api/v1/tenants/2/companies/01", json={"name": "Other"})).status_code == 200
    r = await client.put("/api/v1/tenants/1/companies/01", json={"name": "Clicks SA", "enabled": False})
    assert r.json() == {"tenant_id": 1, "company_code": "01", "name": "Clicks SA", "enabled": False}
    assert [c["name"] for c in (await client.get("/api/v1/tenants/2/companies")).json()] == ["Other"]
    assert (await client.put("/api/v1/tenants/1/companies/bad code", json={})).status_code == 422
    assert (await client.delete("/api/v1/tenants/1/companies/01")).status_code == 204
    assert (await client.get("/api/v1/tenants/1/companies")).json() == []


@pytest.mark.asyncio
async def test_discover_adds_missing_companies(client):
    await client.post("/api/v1/tenants", json={"id": 1, "name": "T1", "timezone": "UTC"})
    await client.put("/api/v1/tenants/1/companies/01", json={"name": "Clicks"})
    seen = {}

    def fake_ch(sql, params):
        seen["sql"], seen["params"] = sql, params
        return [("01",), ("02",), ("",), ("03",)]

    app.dependency_overrides[get_ch_query] = lambda: fake_ch
    r = await client.post("/api/v1/tenants/1/companies/discover")
    assert r.status_code == 200
    assert r.json()["added"] == ["02", "03"]
    assert [c["company_code"] for c in r.json()["companies"]] == ["01", "02", "03"]
    assert "dv_warehouse" in seen["sql"] and seen["params"] == {"t": 1}


@pytest.mark.asyncio
async def test_discover_reports_clickhouse_failure(client):
    await client.post("/api/v1/tenants", json={"id": 1, "name": "T1", "timezone": "UTC"})
    r = await client.post("/api/v1/tenants/1/companies/discover")
    assert r.status_code == 503


@pytest.mark.asyncio
async def test_users_and_scope(client):
    assert (await client.get("/api/v1/tenants/scope")).status_code == 403
    await client.post("/api/v1/tenants", json={"id": 1, "name": "T1", "timezone": "Asia/Kolkata"})
    assert (await client.put("/api/v1/tenants/users/maya", json={"tenant_id": 9})).status_code == 404
    assert (await client.put("/api/v1/tenants/users/maya", json={"tenant_id": 1})).status_code == 200
    r = await client.get("/api/v1/tenants/scope")
    assert r.json() == {"user": "maya", "tenant_id": 1, "tenant_name": "T1", "timezone": "Asia/Kolkata"}
    assert (await client.get("/api/v1/tenants/users")).json() == [{"user": "maya", "tenant_id": 1}]
    assert (await client.delete("/api/v1/tenants/users/maya")).status_code == 204
    assert (await client.get("/api/v1/tenants/scope")).status_code == 403
