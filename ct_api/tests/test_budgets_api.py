"""Budgets API: CRUD, tenant scoping, overlap rules (plan B10), key changes (B7), soft
delete and revival (B6), versioned sync (B8, B9), pending status (B15), bulk upload,
resync, reconcile, and the measure refresh after a save (B11)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.budgets import sync
from app.budgets.seed import seed_budget_activities
from app.main import app
from app.metrics.ch_builder import get_builder
from app.models.accumulator import Accumulator
from app.models.budget import Budget
from app.models.tenant import Tenant, TenantCompany
from app.tenancy import seed_tenants
from tests.budget_fakes import FakeBudgetBuilder

URL = "/api/v1/budgets"
MONTH = dict(company_code="CLICK", facility_code="1", warehouse_code="01", activity_code="picks",
             period_type="month", period_start="2026-10-01", budget_value="1000")


@pytest_asyncio.fixture
async def fake(client, db_session):
    await seed_tenants(db_session)
    db_session.add(TenantCompany(tenant_id=1, company_code="CLICK", name="Clicks"))
    db_session.add(Tenant(id=2, name="Other", timezone="Africa/Johannesburg", enabled=True))
    db_session.add(TenantCompany(tenant_id=2, company_code="OTH", name="Other"))
    await db_session.commit()
    await seed_budget_activities(db_session)
    sync.forget_ensured()
    f = FakeBudgetBuilder()
    app.dependency_overrides[get_builder] = lambda: f
    return f


async def _create(client, **over):
    r = await client.post(URL, json={**MONTH, **over})
    return r


# ------------------------------------------------------------------ create / read

async def test_create_pushes_and_marks_synced(client, fake):
    r = await _create(client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["sync"] == {"status": "synced", "error": None}
    b = body["budget"]
    assert b["tenant_id"] == 1 and b["section_code"] == "" and b["source"] == "manual"
    assert b["period_end"] == "2026-11-01" and Decimal(b["daily_value"]) == Decimal("32.258")
    assert b["synced_at"] is not None and b["updated_by"] == "maya"
    # ensure() ran the table and its tenant policy before the first insert
    assert fake.commands[0].startswith("CREATE TABLE IF NOT EXISTS ct_plan.budget_values")
    assert "CREATE ROW POLICY OR REPLACE tenant_scope ON ct_plan.budget_values" in fake.commands[1]
    [row] = fake.live_rows()
    assert row["budget_value"] == Decimal("1000") and row["sync_version"] == 1 and row["budget_id"] == b["id"]
    r = await client.get(f"{URL}/{b['id']}")
    assert r.status_code == 200 and r.json()["period_label"] == "Oct 2026"


async def test_create_for_another_tenant_is_refused(client, fake):
    r = await _create(client, tenant_id=2, company_code="OTH")
    assert r.status_code == 403


async def test_unknown_activity_and_company_are_422(client, fake):
    r = await _create(client, activity_code="nope")
    assert r.status_code == 422 and "unknown activity" in r.json()["detail"]["message"]
    r = await _create(client, company_code="MED")
    assert r.status_code == 422 and "not registered" in r.json()["detail"]["message"]


async def test_duplicate_key_is_409_with_the_id(client, fake):
    first = (await _create(client)).json()["budget"]["id"]
    r = await _create(client, budget_value="5")
    assert r.status_code == 409 and r.json()["detail"]["problems"][0]["conflicts_with"] == first


async def test_other_tenants_rows_are_invisible(client, fake, db_session):
    db_session.add(Budget(tenant_id=2, company_code="OTH", facility_code="1", warehouse_code="01",
                          section_code="", activity_code="picks", period_type="day",
                          period_start=date(2026, 10, 1), budget_value=Decimal(1), sync_version=1))
    await db_session.commit()
    other = (await db_session.execute(select(Budget).where(Budget.tenant_id == 2))).scalar_one()
    assert (await client.get(URL)).json() == []
    assert (await client.get(f"{URL}/{other.id}")).status_code == 404


# ------------------------------------------------------------------ overlap rules (B10)

@pytest.mark.parametrize("over,clash", [
    (dict(period_type="day", period_start="2026-10-15"), True),          # day inside the month
    (dict(period_type="week", period_start="2026-09-28"), True),         # week runs into October
    (dict(period_type="week", period_start="2026-09-21"), False),        # week ends in September
    (dict(period_type="day", period_start="2026-10-15", section_code="03"), True),  # section vs whole
    (dict(period_type="day", period_start="2026-10-15", activity_code="pick_capacity"), False),
    (dict(period_type="day", period_start="2026-10-15", warehouse_code="02"), False)])
async def test_overlaps_with_a_whole_warehouse_month(client, fake, over, clash):
    assert (await _create(client)).status_code == 201
    r = await _create(client, **over)
    assert r.status_code == (409 if clash else 201), r.text
    if clash:
        assert "counted twice" in r.json()["detail"]["message"]


async def test_overlap_messages_name_the_other_budget(client, fake):
    assert (await _create(client)).status_code == 201
    r = await _create(client, period_type="day", period_start="2026-10-15")
    assert r.json()["detail"]["message"] == (
        "overlaps the existing Oct 2026 budget (month, whole warehouse); the two would be counted twice")
    r = await client.post(f"{URL}/bulk", params={"dry_run": True}, json={"rows": [
        dict(MONTH, warehouse_code="02", section_code="03", period_type="week", period_start="2026-10-12"),
        dict(MONTH, warehouse_code="02", period_type="day", period_start="2026-10-14")]})
    assert [p["message"] for p in r.json()["problems"]] == [
        "overlaps row 1 of this upload, the w/c 12 Oct 2026 budget (week, section 03); "
        "the two would be counted twice"]


async def test_two_sections_never_clash(client, fake):
    assert (await _create(client, section_code="03")).status_code == 201
    r = await _create(client, section_code="04", period_type="day", period_start="2026-10-15")
    assert r.status_code == 201


async def test_a_deleted_budget_does_not_clash(client, fake):
    bid = (await _create(client)).json()["budget"]["id"]
    assert (await client.delete(f"{URL}/{bid}")).status_code == 200
    r = await _create(client, period_type="day", period_start="2026-10-15")
    assert r.status_code == 201


# ------------------------------------------------------------------ update / delete (B6, B7, B8)

async def test_put_changes_value_and_bumps_version(client, fake):
    bid = (await _create(client)).json()["budget"]["id"]
    r = await client.put(f"{URL}/{bid}", json={"budget_value": "2000", "notes": "revised"})
    assert r.status_code == 200 and r.json()["sync"]["status"] == "synced"
    [row] = fake.live_rows()
    assert row["budget_value"] == Decimal("2000") and row["sync_version"] == 2


async def test_put_with_a_key_field_is_422(client, fake):
    bid = (await _create(client)).json()["budget"]["id"]
    r = await client.put(f"{URL}/{bid}", json={"budget_value": "5", "period_start": "2026-11-01"})
    assert r.status_code == 422 and "create it again" in r.text


async def test_put_without_a_change_pushes_nothing(client, fake):
    bid = (await _create(client)).json()["budget"]["id"]
    n = len(fake.inserts)
    r = await client.put(f"{URL}/{bid}", json={"budget_value": "1000"})
    assert r.status_code == 200 and len(fake.inserts) == n


async def test_delete_is_soft_and_recreate_revives_the_same_row(client, fake, db_session):
    bid = (await _create(client)).json()["budget"]["id"]
    r = await client.delete(f"{URL}/{bid}")
    assert r.status_code == 200 and r.json()["sync"]["status"] == "synced"
    assert fake.live_rows() == []                              # is_deleted = 1 won
    assert (await client.get(URL)).json() == []
    assert (await client.get(f"{URL}/{bid}")).status_code == 404
    row = await db_session.get(Budget, bid)
    assert row.deleted_at is not None                          # tombstone kept (B6)
    r = await _create(client, budget_value="1500")
    assert r.status_code == 201 and r.json()["budget"]["id"] == bid
    [live] = fake.live_rows()
    assert live["budget_value"] == Decimal("1500") and live["sync_version"] == 3


# ------------------------------------------------------------------ pending sync (B9, B15)

async def test_failed_push_is_pending_and_resync_finishes_it(client, fake):
    fake.fail = True
    r = await _create(client)
    assert r.status_code == 201
    assert r.json()["sync"]["status"] == "pending" and "refused" in r.json()["sync"]["error"]
    assert r.json()["budget"]["synced_at"] is None
    assert [b["id"] for b in (await client.get(URL, params={"unsynced": True})).json()] == [r.json()["budget"]["id"]]
    fake.fail = False
    r = await client.post(f"{URL}/resync")
    assert r.json() == {"pushed": 1, "failed": 0, "purged": 0, "error": None}
    assert (await client.get(URL, params={"unsynced": True})).json() == []
    assert len(fake.live_rows()) == 1


async def test_a_failed_delete_is_resynced(client, fake):
    bid = (await _create(client)).json()["budget"]["id"]
    fake.fail = True
    assert (await client.delete(f"{URL}/{bid}")).json()["sync"]["status"] == "pending"
    assert len(fake.live_rows()) == 1                          # ClickHouse still has it
    fake.fail = False
    assert (await client.post(f"{URL}/resync")).json()["pushed"] == 1
    assert fake.live_rows() == []


async def test_a_re_edit_after_a_failed_push_stays_pending(client, fake, db_session):
    bid = (await _create(client)).json()["budget"]["id"]       # synced
    fake.fail = True
    await client.put(f"{URL}/{bid}", json={"budget_value": "2000"})
    assert (await db_session.get(Budget, bid)).synced_at is None
    fake.fail = False
    await client.post(f"{URL}/resync")
    assert fake.live_rows()[0]["budget_value"] == Decimal("2000")


async def test_mark_synced_skips_a_row_written_during_the_push(client, fake, db_session):
    bid = (await _create(client)).json()["budget"]["id"]
    row = await db_session.get(Budget, bid)
    row.sync_version, row.synced_at = 5, None                  # a newer write landed
    await db_session.commit()
    await sync.mark_synced(db_session, [(bid, 4)])
    assert (await db_session.get(Budget, bid)).synced_at is None


async def test_resync_purges_old_synced_tombstones(client, fake, db_session):
    bid = (await _create(client)).json()["budget"]["id"]
    await client.delete(f"{URL}/{bid}")
    row = await db_session.get(Budget, bid)
    row.deleted_at = datetime.now(timezone.utc) - timedelta(days=31)
    await db_session.commit()
    assert (await client.post(f"{URL}/resync")).json()["purged"] == 1
    db_session.expire_all()
    assert await db_session.get(Budget, bid) is None


# ------------------------------------------------------------------ bulk

ROWS = [dict(MONTH, warehouse_code="01"), dict(MONTH, warehouse_code="02"),
        dict(MONTH, warehouse_code="03", period_type="week", period_start="2026-10-12", budget_value="70")]


async def test_bulk_dry_run_writes_nothing(client, fake):
    r = await client.post(f"{URL}/bulk", params={"dry_run": True}, json={"rows": ROWS})
    assert r.json()["created"] == 3 and r.json()["dry_run"] is True
    assert (await client.get(URL)).json() == [] and fake.inserts == []


async def test_bulk_upserts_and_counts(client, fake):
    r = await client.post(f"{URL}/bulk", json={"rows": ROWS})
    assert r.status_code == 200, r.text
    assert (r.json()["created"], r.json()["sync"]["status"]) == (3, "synced")
    rows2 = [dict(ROWS[0], budget_value="1100"), ROWS[1]]
    r = await client.post(f"{URL}/bulk", json={"rows": rows2})
    assert (r.json()["created"], r.json()["updated"], r.json()["unchanged"]) == (0, 1, 1)
    assert {b["source"] for b in (await client.get(URL)).json()} == {"upload"}
    assert len(fake.live_rows()) == 3


async def test_bulk_is_all_or_nothing(client, fake):
    bad = ROWS + [dict(MONTH, warehouse_code="01", period_type="day", period_start="2026-10-20")]
    r = await client.post(f"{URL}/bulk", json={"rows": bad})
    assert r.status_code == 409
    [p] = r.json()["problems"]
    assert p["row_index"] == 4 and "row 1" in p["message"]
    assert (await client.get(URL)).json() == []


async def test_bulk_reports_duplicates_in_the_file(client, fake):
    r = await client.post(f"{URL}/bulk", params={"dry_run": True}, json={"rows": [ROWS[0], ROWS[0]]})
    assert "appears twice" in r.json()["problems"][0]["message"]


# ------------------------------------------------------------------ reconcile, refresh, misc

async def test_reconcile_compares_the_copy(client, fake):
    await _create(client)
    await _create(client, warehouse_code="02", budget_value="500")
    r = (await client.get(f"{URL}/reconcile")).json()
    assert r["ok"] is True and r["periods_checked"] == 1
    next(iter(fake.copy.values()))["budget_value"] = Decimal("999")   # the copy drifts
    r = (await client.get(f"{URL}/reconcile")).json()
    assert r["ok"] is False and Decimal(r["mismatches"][0]["postgres"]) == Decimal("1500")


async def test_save_refreshes_live_preaggregated_budget_measures(client, fake, db_session):
    db_session.add_all([
        Accumulator(id="budget_picks", display_name="Budget picks", type="SUM", source_kind="view",
                    source_view="dv_budget", value_column="budget_value", time_column="budget_date",
                    build_status="live", built_mode="preagg"),
        Accumulator(id="other", display_name="Other", type="SUM", source_kind="view",
                    source_view="dv_task", value_column="x", time_column="t",
                    build_status="live", built_mode="preagg")])
    await db_session.commit()
    await _create(client)
    for task in list(sync._background):
        await task
    assert fake.refreshed == ["ct_metric.agg_budget_picks_mv"]


async def test_list_filters_by_overlap(client, fake):
    await _create(client)                                               # October month
    await _create(client, warehouse_code="02", period_type="day", period_start="2026-09-30")
    got = (await client.get(URL, params={"from": "2026-10-10", "to": "2026-10-20"})).json()
    assert [b["warehouse_code"] for b in got] == ["01"]


async def test_template_and_ddl(client, fake):
    r = await client.get(f"{URL}/template.csv")
    assert r.text.splitlines()[0] == ("company_code,facility_code,warehouse_code,section_code,"
                                      "activity_code,period_type,period_start,budget_value,notes")
    r = await client.get(f"{URL}/ddl")
    assert "ReplacingMergeTree(sync_version, is_deleted)" in r.text and "tenant_scope" in r.text


async def test_warehouses_degrade_without_clickhouse(client, fake):
    r = (await client.get(f"{URL}/warehouses")).json()
    assert r["available"] is False and r["warehouses"] == []


# ------------------------------------------------------------------ activities

async def test_activities_seeded_and_editable(client, fake):
    codes = [a["code"] for a in (await client.get("/api/v1/budget-activities")).json()]
    assert codes == sorted(["picks", "pick_units", "received_pallets", "received_cases",
                            "pick_capacity", "receiving_capacity"])
    r = await client.put("/api/v1/budget-activities/received_pallets",
                         json={"compare_measure_id": "received_pallets"})
    assert r.json()["compare_measure_id"] == "received_pallets"


async def test_activity_in_use_cannot_be_deleted(client, fake):
    await _create(client)
    assert (await client.delete("/api/v1/budget-activities/picks")).status_code == 409
    assert (await client.delete("/api/v1/budget-activities/received_cases")).status_code == 204


async def test_seed_is_insert_only(client, fake, db_session):
    await client.put("/api/v1/budget-activities/picks", json={"display_name": "Edited"})
    assert await seed_budget_activities(db_session) == 0
    assert (await client.get("/api/v1/budget-activities/picks")).json()["display_name"] == "Edited"
