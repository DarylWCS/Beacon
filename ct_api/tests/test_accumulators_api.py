import pytest
from sqlalchemy import select

from app.clickhouse import get_ch_query
from app.main import app
from app.metrics.ch_builder import get_builder
from app.models.accumulator import Accumulator
from tests.metric_fakes import FakeClickHouse

SHIPPED = {"id": "shipped_qty", "display_name": "Shipped Qty", "type": "SUM", "source_kind": "view",
           "source_view": "dv_shipment_line", "value_column": "shipped_qty",
           "time_column": "header_ship_date",
           "group_by": [{"field": "company_code"}, {"field": "facility_code"}, {"field": "warehouse_code"}]}
PICKS = {"id": "pick_qty", "display_name": "Pick Qty", "type": "SUM",
         "event_sources": [{"event_type": "Perform a Pick", "field": "Pick Qty"}],
         "group_by": [{"field": "Warehouse", "as": "warehouse_code"}]}


@pytest.fixture
def ch(client):
    fake = FakeClickHouse()
    app.dependency_overrides[get_ch_query] = lambda: fake.ch_query
    app.dependency_overrides[get_builder] = lambda: fake.builder
    return fake


async def _row(db, acc_id):
    db.expire_all()
    return (await db.execute(select(Accumulator).where(Accumulator.id == acc_id))).scalar_one_or_none()


# ------------------------------------------------------------------ create

@pytest.mark.asyncio
async def test_create_view_measure_builds_it(client, ch):
    r = await client.post("/api/v1/accumulators", json=SHIPPED)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["build_status"], body["built_mode"], body["detail_level"]) == ("live", "view", "1d")
    assert body["view_name"] == "ct_reporting.kv_shipped_qty"
    assert body["effective_preaggregate"] is False
    # company_code is implied on every measure, so the explicit entry is dropped on save
    assert body["group_by"] == [{"field": "facility_code", "as": "facility_code"},
                                {"field": "warehouse_code", "as": "warehouse_code"}]
    assert ch.commands and ch.commands[0].startswith("CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty")


@pytest.mark.asyncio
async def test_create_event_measure(client, ch):
    r = await client.post("/api/v1/accumulators", json=PICKS)
    assert r.status_code == 201, r.text
    assert r.json()["build_status"] == "live"
    assert r.json()["group_by"] == [{"field": "Warehouse", "as": "warehouse_code"}]


@pytest.mark.asyncio
async def test_unknown_column_is_422_and_nothing_is_saved(client, ch, db_session):
    r = await client.post("/api/v1/accumulators", json={**SHIPPED, "value_column": "nope"})
    assert r.status_code == 422 and "no column 'nope'" in r.text
    assert await _row(db_session, "shipped_qty") is None
    assert ch.commands == []


@pytest.mark.asyncio
async def test_bad_filter_is_422(client, ch):
    r = await client.post("/api/v1/accumulators", json={**SHIPPED, "filter": "nope = 1"})
    assert r.status_code == 422 and "Invalid filter" in r.text


@pytest.mark.asyncio
async def test_rate_is_refused(client, ch):
    r = await client.post("/api/v1/accumulators", json={**PICKS, "type": "RATE"})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_duplicate_id_and_name(client, ch):
    assert (await client.post("/api/v1/accumulators", json=SHIPPED)).status_code == 201
    assert (await client.post("/api/v1/accumulators", json=SHIPPED)).status_code == 409
    r = await client.post("/api/v1/accumulators", json={**PICKS, "display_name": "shipped qty"})
    assert r.status_code == 409 and "already used" in r.text


@pytest.mark.asyncio
async def test_clickhouse_down_while_checking_is_503(client, ch):
    ch.catalog_down = True
    r = await client.post("/api/v1/accumulators", json=SHIPPED)
    assert r.status_code == 503


@pytest.mark.asyncio
async def test_build_failure_is_saved_with_the_error(client, ch):
    ch.fail_on = "CREATE OR REPLACE VIEW"
    r = await client.post("/api/v1/accumulators", json=SHIPPED)
    assert r.status_code == 201
    assert r.json()["build_status"] == "error" and "refused" in r.json()["build_error"]


# ------------------------------------------------------------------ update

@pytest.mark.asyncio
async def test_update_bumps_version_only_when_the_number_changes(client, ch):
    await client.post("/api/v1/accumulators", json=SHIPPED)
    r = await client.put("/api/v1/accumulators/shipped_qty", json={"owner": "Daryl"})
    assert r.json()["definition_version"] == 1 and r.json()["owner"] == "Daryl"
    r = await client.put("/api/v1/accumulators/shipped_qty", json={"filter": "shipped_qty > 0"})
    assert r.status_code == 200, r.text
    assert r.json()["definition_version"] == 2 and r.json()["changed_at"]
    assert "(shipped_qty > 0)" in ch.commands[-1]


@pytest.mark.asyncio
async def test_update_that_breaks_the_definition_is_422_and_keeps_the_row(client, ch, db_session):
    await client.post("/api/v1/accumulators", json=SHIPPED)
    r = await client.put("/api/v1/accumulators/shipped_qty", json={"value_column": "customer_code"})
    assert r.status_code == 422 and "numeric" in r.text
    assert (await _row(db_session, "shipped_qty")).value_column == "shipped_qty"


@pytest.mark.asyncio
async def test_switching_to_a_view_source(client, ch):
    await client.post("/api/v1/accumulators", json=PICKS)
    r = await client.put("/api/v1/accumulators/pick_qty", json={
        "source_kind": "view", "event_sources": [], "source_view": "dv_shipment_line",
        "value_column": "shipped_qty", "time_column": "header_ship_date",
        "group_by": [{"field": "warehouse_code"}]})
    assert r.status_code == 200, r.text
    assert r.json()["source_kind"] == "view" and r.json()["definition_version"] == 2


# ------------------------------------------------------------------ delete

@pytest.mark.asyncio
async def test_delete_refused_while_a_metric_uses_it(client, ch):
    await client.post("/api/v1/accumulators", json=SHIPPED)
    await client.post("/api/v1/metrics", json={"id": "m", "display_name": "M",
                                                "formula": "shipped_qty * 2", "unit": ""})
    r = await client.delete("/api/v1/accumulators/shipped_qty")
    assert r.status_code == 409 and "m" in r.json()["detail"]


@pytest.mark.asyncio
async def test_delete_drops_the_objects(client, ch, db_session):
    await client.post("/api/v1/accumulators", json=SHIPPED)
    ch.commands.clear()
    assert (await client.delete("/api/v1/accumulators/shipped_qty")).status_code == 204
    assert ch.commands == ["DROP VIEW IF EXISTS ct_reporting.kv_shipped_qty",
                           "DROP VIEW IF EXISTS ct_metric.agg_shipped_qty_mv",
                           "DROP TABLE IF EXISTS ct_metric.agg_shipped_qty"]
    assert await _row(db_session, "shipped_qty") is None


# ------------------------------------------------------------------ metrics switch modes

@pytest.mark.asyncio
async def test_a_metric_turns_preaggregation_on(client, ch):
    await client.post("/api/v1/accumulators", json=SHIPPED)
    r = await client.post("/api/v1/metrics", json={"id": "fill", "display_name": "Fill",
                                                    "formula": "shipped_qty / 2", "unit": ""})
    assert r.status_code == 201, r.text
    assert r.json()["rebuilt_measures"] == ["shipped_qty"]
    assert r.json()["breakdowns"] == ["company_code", "facility_code", "warehouse_code"]
    assert r.json()["detail_level"] == "1d"
    acc = (await client.get("/api/v1/accumulators/shipped_qty")).json()
    assert (acc["built_mode"], acc["effective_preaggregate"], acc["effective_refresh_minutes"]) == ("preagg", True, 60)

    await client.delete("/api/v1/metrics/fill")
    acc = (await client.get("/api/v1/accumulators/shipped_qty")).json()
    assert (acc["built_mode"], acc["effective_preaggregate"]) == ("view", False)


@pytest.mark.asyncio
async def test_a_metric_may_share_a_measure_name(client, ch):
    await client.post("/api/v1/accumulators", json=SHIPPED)
    r = await client.post("/api/v1/metrics", json={"id": "shipped", "display_name": "Shipped Qty",
                                                    "formula": "shipped_qty", "unit": ""})
    assert r.status_code == 201, r.text


# ------------------------------------------------------------------ other routes

@pytest.mark.asyncio
async def test_sources_preview_ddl_and_build(client, ch):
    sources = (await client.get("/api/v1/accumulators/sources?fresh=true")).json()
    assert sources[0]["name"] == "dv_shipment_line"

    r = await client.post("/api/v1/accumulators/preview", json=SHIPPED)
    assert r.status_code == 200, r.text
    assert r.json()["sql"].startswith("SELECT") and r.json()["detail_level"] == "1d"
    assert ch.commands == []                                  # preview never writes

    await client.post("/api/v1/accumulators", json=SHIPPED)
    ddl = (await client.get("/api/v1/accumulators/shipped_qty/ddl")).text
    assert ddl.startswith("CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty")

    out = (await client.post("/api/v1/accumulators/build")).json()
    # No view has two pre-aggregated measures here, and the rollout gate is unset anyway,
    # so no shared source table is built (app/metrics/sources.py).
    assert out == {"built": ["shipped_qty"], "errors": {},
                   "sources": {"built": [], "dropped": [], "errors": {}}}
