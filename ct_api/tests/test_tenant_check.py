from datetime import datetime, timezone

import pytest

from app.clickhouse import get_ch_query
from app.main import app
from app.metrics import tenant_scope
from app.tenant_check import ALERT_ID, seconds_until


def fake_ch(tables, policies, readers=(), mapped=()):
    answers = {tenant_scope.TENANT_TABLES_SQL: list(tables), tenant_scope.POLICIES_SQL: list(policies),
               tenant_scope.READERS_SQL: [(r,) for r in readers], tenant_scope.MAPPED_SQL: [(m,) for m in mapped]}
    return lambda sql, params=None: answers[sql]


TABLES = [("ct_master", "scwt_task_raw"), ("ct_metric", "agg_x")]


def test_evaluate():
    r = tenant_scope.evaluate(TABLES, [("ct_metric", "agg_x")], [("test_analyst",), ("ct_ai",), ("new_bi",)],
                              [("test_analyst",)])
    assert r == {"ok": False, "tables_checked": 2, "missing_policies": ["ct_master.scwt_task_raw"],
                 "unmapped_readers": ["new_bi"]}                 # ct_ai is a service user, not unmapped
    assert tenant_scope.evaluate(TABLES, TABLES, [], [])["ok"] is True


def test_budget_copy_is_in_scope():
    """ct_plan.budget_values feeds dv_budget, which Power BI reads (budgets plan B5)."""
    assert "'ct_plan'" in tenant_scope.TENANT_TABLES_SQL
    r = tenant_scope.evaluate([("ct_plan", "budget_values")], [], [], [])
    assert r["missing_policies"] == ["ct_plan.budget_values"]



def test_refresh_tmp_tables_are_not_tenant_tables():
    """A refreshable view's `.tmp.inner_id.<uuid>` table exists only during a run."""
    assert "NOT startsWith(t.name, '.tmp')" in tenant_scope.TENANT_TABLES_SQL

async def _alerts(client):
    return {a["id"]: a for a in (await client.get("/api/v1/alerts")).json()}


@pytest.mark.asyncio
async def test_gap_raises_an_alert_and_a_pass_clears_it(client):
    app.dependency_overrides[get_ch_query] = lambda: fake_ch(TABLES, [("ct_metric", "agg_x")], ["new_bi"])
    r = (await client.post("/api/v1/tenants/policy-check")).json()
    assert r["ok"] is False and r["missing_policies"] == ["ct_master.scwt_task_raw"]
    alerts = await _alerts(client)
    a = alerts[ALERT_ID]
    assert a["sev"] == "high" and a["unread"] is True and "ct_master.scwt_task_raw" in a["detail"]["summary"]
    assert "new_bi" in a["detail"]["summary"]
    assert len(alerts) > 1                     # Beacon's starter alerts were still seeded
    assert (await client.get("/api/v1/tenants/policy-check")).json()["missing_policies"] == ["ct_master.scwt_task_raw"]

    await client.patch(f"/api/v1/alerts/{ALERT_ID}/read")
    await client.post("/api/v1/tenants/policy-check")              # still failing: unread again
    assert (await _alerts(client))[ALERT_ID]["unread"] is True

    app.dependency_overrides[get_ch_query] = lambda: fake_ch(TABLES, TABLES)
    assert (await client.post("/api/v1/tenants/policy-check")).json()["ok"] is True
    assert ALERT_ID not in await _alerts(client)


@pytest.mark.asyncio
async def test_unreachable_clickhouse_is_a_failure(client):
    r = (await client.post("/api/v1/tenants/policy-check")).json()      # conftest: offline ClickHouse
    assert r["ok"] is False and "no ClickHouse" in r["error"]
    assert (await _alerts(client))[ALERT_ID]["title"] == "Tenant isolation check could not run"


def test_seconds_until_next_run():
    now = datetime(2026, 10, 11, 0, 0, tzinfo=timezone.utc)          # 02:00 in Johannesburg
    assert seconds_until("02:30", "Africa/Johannesburg", now) == 30 * 60
    assert seconds_until("01:00", "Africa/Johannesburg", now) == 23 * 3600
