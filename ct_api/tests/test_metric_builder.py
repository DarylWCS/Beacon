import pytest

from app.metrics import builder as mb
from app.models.accumulator import Accumulator
from app.models.metric import Metric
from tests.metric_fakes import FakeClickHouse

WH = [{"field": "company_code"}, {"field": "facility_code"}, {"field": "warehouse_code"}]


def shipped(**kw):
    base = dict(id="shipped_qty", display_name="Shipped Qty", type="SUM", source_kind="view",
                event_sources=[], source_view="dv_shipment_line", value_column="shipped_qty",
                time_column="header_ship_date", detail_level="1h", is_snapshot=False,
                filter="", group_by=WH, preaggregate=None, build_status="draft",
                definition_version=1)
    return Accumulator(**{**base, **kw})


def picks(**kw):
    base = dict(id="pick_qty", display_name="Pick Qty", type="SUM", source_kind="event",
                event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"}],
                time_column="timestamp", detail_level="1h", is_snapshot=False, filter="",
                group_by=[{"field": "Warehouse", "as": "warehouse_code"}], preaggregate=None,
                build_status="draft", definition_version=1)
    return Accumulator(**{**base, **kw})


@pytest.fixture
def ch():
    return FakeClickHouse()


async def _add(db, *rows):
    for r in rows:
        db.add(r)
    await db.commit()
    return rows[0]


async def _build(db, ch, acc):
    return await mb.build_measure(db, acc, ch.builder, ch.ch_query)


# ------------------------------------------------------------------ plain view

@pytest.mark.asyncio
async def test_unused_measure_builds_a_plain_view(db_session, ch):
    acc = await _add(db_session, shipped())
    await _build(db_session, ch, acc)
    assert (acc.build_status, acc.built_mode, acc.build_error) == ("live", "view", None)
    assert acc.built_at is not None
    assert len(ch.commands) == 1
    assert ch.commands[0].startswith("CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty")


@pytest.mark.asyncio
async def test_date_column_makes_the_measure_daily(db_session, ch):
    acc = await _add(db_session, shipped(detail_level="1h"))
    await _build(db_session, ch, acc)
    assert acc.detail_level == "1d"
    assert mb.effective_refresh_minutes(acc) == 60


@pytest.mark.asyncio
async def test_event_measure_builds(db_session, ch):
    acc = await _add(db_session, picks())
    await _build(db_session, ch, acc)
    assert acc.build_status == "live", acc.build_error
    assert "FROM ct_events.perform_a_pick_raw FINAL" in ch.commands[0]


# ------------------------------------------------------------------ pre-aggregation

@pytest.mark.asyncio
async def test_measure_used_by_a_metric_is_preaggregated(db_session, ch):
    acc = await _add(db_session, shipped(),
                     Metric(id="m", display_name="M", formula="shipped_qty", unit=""))
    await _build(db_session, ch, acc)
    assert (acc.build_status, acc.built_mode) == ("live", "preagg")
    kinds = [c.split("\n")[0][:60] for c in ch.commands]
    assert kinds[0].startswith("CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty")   # plain first
    assert any(c.startswith("CREATE TABLE IF NOT EXISTS ct_metric.agg_shipped_qty") for c in ch.commands)
    # the tenant row policy comes with the table, before the view that fills it
    table_at = next(i for i, c in enumerate(ch.commands) if c.startswith("CREATE TABLE IF NOT EXISTS ct_metric.agg_"))
    assert ch.commands[table_at + 1].startswith("CREATE ROW POLICY OR REPLACE tenant_scope ON ct_metric.agg_shipped_qty")
    assert ch.commands[-2] == "REFRESH ct_metric.agg_shipped_qty_mv"
    assert ch.commands[-1].endswith("FROM ct_metric.agg_shipped_qty")   # every tenant; no stamped filter
    mv = next(c for c in ch.commands if c.startswith("CREATE MATERIALIZED VIEW"))
    assert "REFRESH EVERY 60 MINUTE" in mv                 # daily measure
    assert "COMMENT 'ddl:" in mv


@pytest.mark.asyncio
async def test_unchanged_preaggregated_measure_is_not_rebuilt(db_session, ch):
    acc = await _add(db_session, shipped(),
                     Metric(id="m", display_name="M", formula="shipped_qty", unit=""))
    await _build(db_session, ch, acc)
    ch.commands.clear()
    await _build(db_session, ch, acc)
    assert len(ch.commands) == 1 and "FROM ct_metric.agg_shipped_qty" in ch.commands[0]


@pytest.mark.asyncio
async def test_changed_preaggregated_measure_serves_the_plain_view_while_it_rebuilds(db_session, ch):
    acc = await _add(db_session, shipped(),
                     Metric(id="m", display_name="M", formula="shipped_qty", unit=""))
    await _build(db_session, ch, acc)
    ch.commands.clear()
    acc.filter = "shipped_qty > 0"
    await _build(db_session, ch, acc)
    assert ch.commands[0].startswith("CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty")
    assert "(shipped_qty > 0)" in ch.commands[0]
    assert ch.commands[1] == "DROP VIEW IF EXISTS ct_metric.agg_shipped_qty_mv"
    assert "FROM ct_metric.agg_shipped_qty" in ch.commands[-1]


@pytest.mark.asyncio
async def test_failed_refresh_keeps_serving_the_plain_view(db_session, ch):
    acc = await _add(db_session, shipped(preaggregate=True))
    ch.refresh_error = "Code: 241. Memory limit exceeded"
    await _build(db_session, ch, acc)
    assert acc.build_status == "error"
    assert "served from the plain view" in acc.build_error and "Memory limit" in acc.build_error
    assert acc.built_mode == "view"
    assert ch.commands[-1] == "DROP TABLE IF EXISTS ct_metric.agg_shipped_qty"
    kv = [c for c in ch.commands if c.startswith("CREATE OR REPLACE VIEW")]
    assert len(kv) == 1 and "FROM ct_metric" not in kv[0]


@pytest.mark.asyncio
async def test_forced_off_drops_the_preaggregation(db_session, ch):
    acc = await _add(db_session, shipped(preaggregate=True))
    await _build(db_session, ch, acc)
    ch.commands.clear()
    acc.preaggregate = False
    await _build(db_session, ch, acc)
    assert acc.built_mode == "view"
    assert ch.commands == [ch.commands[0], "DROP VIEW IF EXISTS ct_metric.agg_shipped_qty_mv",
                           "DROP TABLE IF EXISTS ct_metric.agg_shipped_qty"]


# ------------------------------------------------------------------ failures keep what is deployed

@pytest.mark.asyncio
async def test_probe_failure_runs_no_ddl(db_session, ch):
    acc = await _add(db_session, shipped())
    ch.fail_on = "DESCRIBE"
    await _build(db_session, ch, acc)
    assert acc.build_status == "error" and "refused" in acc.build_error
    assert ch.commands == []


@pytest.mark.asyncio
async def test_unknown_column_is_recorded(db_session, ch):
    acc = await _add(db_session, shipped(value_column="nope"))
    await _build(db_session, ch, acc)
    assert acc.build_status == "error" and "no column 'nope'" in acc.build_error
    assert ch.commands == []


@pytest.mark.asyncio
async def test_catalogue_down_is_recorded(db_session, ch):
    acc = await _add(db_session, shipped())
    ch.catalog_down = True
    await _build(db_session, ch, acc)
    assert acc.build_error.startswith("ClickHouse unreachable")


# ------------------------------------------------------------------ rules

@pytest.mark.asyncio
async def test_rebuild_changed_modes(db_session, ch):
    a = await _add(db_session, shipped())
    await _build(db_session, ch, a)
    before = await mb.referenced_measure_ids(db_session)
    db_session.add(Metric(id="fill", display_name="Fill", formula="shipped_qty / 2", unit=""))
    await db_session.commit()
    assert await mb.rebuild_changed_modes(db_session, ch.builder, ch.ch_query, before) == ["shipped_qty"]
    assert a.built_mode == "preagg"


def test_effective_rules():
    assert mb.effective_preaggregate(shipped(), {"shipped_qty"}) is True
    assert mb.effective_preaggregate(shipped(), set()) is False
    assert mb.effective_preaggregate(shipped(preaggregate=False), {"shipped_qty"}) is False
    assert mb.effective_refresh_minutes(shipped(refresh_minutes=5)) == 5
    assert mb.effective_refresh_minutes(picks()) == 2


@pytest.mark.asyncio
async def test_reconcile_compares_view_with_source(db_session, ch):
    acc = await _add(db_session, shipped())
    await _build(db_session, ch, acc)
    ch.scalar = 2250377.0
    out = await mb.reconcile(db_session, acc, ch.builder, ch.ch_query, days=30)
    assert out["equal"] is True
    assert "FROM ct_reporting.kv_shipped_qty" in out["sql_view"]
    assert "sum(shipped_qty)" in out["sql_source"] and "kv_" not in out["sql_source"]
    assert "INTERVAL 30 DAY" in out["sql_view"]


@pytest.mark.asyncio
async def test_reconcile_refuses_other_types(db_session, ch):
    acc = await _add(db_session, shipped(type="MAX"))
    with pytest.raises(mb.DefinitionError):
        await mb.reconcile(db_session, acc, ch.builder, ch.ch_query)


@pytest.mark.asyncio
async def test_list_sources_orders_dv_then_rv_then_events(db_session, ch):
    from app.models.event_type import EventType
    db_session.add(EventType(name="Perform a Pick", description=""))
    await db_session.commit()
    ch.catalog[("ct_reporting", "rv_scwt_task")] = {"task_id": "Int64"}
    out = await mb.list_sources(db_session, ch.ch_query, fresh=True)
    assert [s["name"] for s in out] == ["dv_shipment_line", "dv_task", "rv_scwt_task", "Perform a Pick"]
    assert out[-1]["kind"] == "event" and out[-1]["table"] == "perform_a_pick_raw"
    qty = next(c for c in out[0]["columns"] if c["name"] == "shipped_qty")
    assert qty["numeric"] and not qty["temporal"]
