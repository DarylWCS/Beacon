"""Measure and metric tools.

The valuable cases are the refusals. Every one of them is a wrong card the model would
otherwise have built and the user would have had to notice was wrong.
"""
import pytest
from sqlalchemy import select

from app.ai.ch_ai import ChResult
from app.ai.tools import ToolContext, all_tools
from app.ai.tools.metrics import (
    bind_card, create_measure, create_metric, list_board_cards, list_measures,
    list_metrics, preview_metric,
)
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogColumn, AiCatalogTable
from app.models.atlas import Board, Card
from app.models.event_type import EventField, EventType
from app.models.metric import Metric


def fake_ch(value=42):
    def run(sql, params=None):
        if "toStartOfInterval" in sql:
            return [("b1", value), ("b2", value)]
        if " g," in sql or "GROUP BY g" in sql:
            return [("DC1", value), ("DC2", value / 2)]
        return [(value,)]
    return run


@pytest.fixture
async def seeded(db_session):
    from app.tenancy import seed_tenants
    await seed_tenants(db_session)        # preview_metric reads in the asker's tenant
    pick = EventType(name="Perform a Pick", description="A single item pick.")
    pick.fields = [
        EventField(name="Pick Qty", type="number"),
        EventField(name="Warehouse", type="string"),
        EventField(name="Employee", type="string"),
    ]
    line = EventType(name="Shipment Line", description="A planned shipment line.")
    line.fields = [
        EventField(name="Accepted Qty", type="number"),
        EventField(name="Warehouse", type="string"),
    ]
    stringy = EventType(name="Legacy Event", description="Has a text quantity.")
    stringy.fields = [EventField(name="Bad Qty", type="string")]
    db_session.add_all([pick, line, stringy])

    db_session.add(Accumulator(id="pick_count", display_name="Picks", type="COUNT",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}],
                               filter="", group_by=[], build_status="live", built_mode="view"))
    db_session.add(Metric(id="picks", display_name="Picks", formula="pick_count", unit=""))

    # Catalogue row so the numeric guard can see the real ClickHouse type.
    t = AiCatalogTable(database="ct_events", table_name="legacy_event_raw",
                       kind="event_raw", search_text="legacy event raw")
    t.columns = [AiCatalogColumn(name="bad_qty", ch_type="Nullable(String)", ordinal=0,
                                 role="measure", cast_hint="toFloat64OrNull(bad_qty)",
                                 search_text="bad qty")]
    db_session.add(t)

    board = Board(id="b1", name="Ops", owner="maya")
    db_session.add(board)
    await db_session.commit()
    return db_session


def ctx_for(db, ch=None):
    return ToolContext(db=db, ch_ai=ch or fake_ch(), owner="maya", board_id="b1")


# ------------------------------------------------------------------ registry

def test_write_tools_are_marked_and_filterable():
    write = {t.name for t in all_tools() if t.definition.needs_write}
    assert {"create_measure", "create_metric", "bind_card"} <= write
    read_only = {t.name for t in all_tools(include_write=False)}
    assert "bind_card" not in read_only
    assert "search_catalog" in read_only


def test_bind_card_is_not_strict_but_closed():
    # Strict since 2026-09; not strict since the KPI value card's variant / show (the
    # strict grammar then dropped target_metric_id from every call). Still closed.
    tool = next(t for t in all_tools() if t.name == "bind_card")
    assert tool.definition.strict is False
    assert tool.definition.json_schema["additionalProperties"] is False


# ------------------------------------------------------------------ reading

@pytest.mark.asyncio
async def test_list_metrics_and_measures(seeded):
    assert (await list_metrics(ctx_for(seeded)))["metrics"][0]["id"] == "picks"
    assert (await list_measures(ctx_for(seeded)))["measures"][0]["id"] == "pick_count"


# ------------------------------------------------------------------ create_measure

@pytest.mark.asyncio
async def test_create_measure_happy_path(seeded):
    out = await create_measure(ctx_for(seeded), id="pick_qty_sum", display_name="Picked units",
                               type="SUM",
                               event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"}])
    assert out["created"] == "measure"
    got = (await seeded.execute(
        select(Accumulator).where(Accumulator.id == "pick_qty_sum"))).scalar_one()
    assert got.type == "SUM"


@pytest.mark.asyncio
async def test_create_measure_rejects_rate_with_an_alternative(seeded):
    out = await create_measure(ctx_for(seeded), id="r", display_name="R", type="RATE",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}])
    assert "RATE is not a measure type" in out["error"]


@pytest.mark.asyncio
async def test_create_measure_rejects_an_unknown_event_type_and_lists_the_real_ones(seeded):
    out = await create_measure(ctx_for(seeded), id="x", display_name="X", type="COUNT",
                               event_sources=[{"event_type": "Nope", "field": ""}])
    assert "Unknown event type" in out["error"]
    assert "Perform a Pick" in out["error"]


@pytest.mark.asyncio
async def test_create_measure_rejects_an_unknown_field_and_lists_the_real_ones(seeded):
    out = await create_measure(ctx_for(seeded), id="x", display_name="X", type="SUM",
                               event_sources=[{"event_type": "Perform a Pick", "field": "Nope"}])
    assert "no field" in out["error"]
    assert "Pick Qty" in out["error"]


@pytest.mark.asyncio
async def test_sum_over_a_text_column_is_refused_with_the_cast_to_use(seeded):
    """The pick_qty defect as a guard rail: this would fail at render time otherwise."""
    out = await create_measure(ctx_for(seeded), id="bad", display_name="Bad", type="SUM",
                               event_sources=[{"event_type": "Legacy Event", "field": "Bad Qty"}])
    assert "error" in out
    assert "toFloat64OrNull(bad_qty)" in out["error"]


@pytest.mark.asyncio
async def test_count_needs_no_field(seeded):
    out = await create_measure(ctx_for(seeded), id="c2", display_name="C2", type="COUNT",
                               event_sources=[{"event_type": "Legacy Event", "field": ""}])
    assert out["created"] == "measure"


@pytest.mark.asyncio
async def test_sum_without_a_field_is_refused(seeded):
    out = await create_measure(ctx_for(seeded), id="s", display_name="S", type="SUM",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}])
    assert "needs a field" in out["error"]


@pytest.mark.asyncio
async def test_duplicate_measure_id_is_refused(seeded):
    out = await create_measure(ctx_for(seeded), id="pick_count", display_name="Dup",
                               type="COUNT",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}])
    assert "already exists" in out["error"]


@pytest.mark.asyncio
async def test_filter_over_a_shared_field_is_accepted(seeded):
    out = await create_measure(
        ctx_for(seeded), id="dc1_picks", display_name="DC1 picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}],
        filter="warehouse = 'DC1'")   # slugged, as the compiled SQL emits
    assert out["created"] == "measure"


@pytest.mark.asyncio
async def test_filter_naming_an_unshared_field_is_refused(seeded):
    """Employee exists on Perform a Pick but not on Shipment Line."""
    out = await create_measure(
        ctx_for(seeded), id="two_src", display_name="Two", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""},
                       {"event_type": "Shipment Line", "field": ""}],
        filter="employee = 'DJF'")
    assert "did not parse" in out["error"]


# ------------------------------------------------------------------ create_metric

@pytest.mark.asyncio
async def test_create_metric_happy_path(seeded):
    out = await create_metric(ctx_for(seeded), id="m1", display_name="M1",
                              formula="pick_count", unit="")
    assert out["created"] == "metric"
    assert out["references"] == ["pick_count"]


@pytest.mark.asyncio
async def test_create_metric_accepts_the_function_grammar(seeded):
    out = await create_metric(ctx_for(seeded), id="m2", display_name="M2",
                              formula="IF(pick_count > 0, pick_count / 2, 0)")
    assert out["created"] == "metric"


@pytest.mark.asyncio
async def test_create_metric_rejects_an_unknown_measure(seeded):
    out = await create_metric(ctx_for(seeded), id="m3", display_name="M3", formula="ghost")
    assert "Unknown measure" in out["error"]


@pytest.mark.asyncio
async def test_create_metric_rejects_sql_flavoured_syntax(seeded):
    out = await create_metric(ctx_for(seeded), id="m4", display_name="M4",
                              formula="SUM(pick_count) OVER ()")
    assert "did not parse" in out["error"]


@pytest.mark.asyncio
async def test_create_metric_rejects_a_constant(seeded):
    out = await create_metric(ctx_for(seeded), id="m5", display_name="M5", formula="42")
    assert "references no measures" in out["error"]


# ------------------------------------------------------------------ preview

@pytest.mark.asyncio
async def test_preview_reports_a_value(seeded):
    out = await preview_metric(ctx_for(seeded), metric_id="picks", window="24h", bucket="1h")
    assert "verdict" in out and out["verdict"].startswith("value")


@pytest.mark.asyncio
async def test_preview_says_when_every_bucket_is_zero(seeded):
    out = await preview_metric(ctx_for(seeded, fake_ch(0)), metric_id="picks",
                               window="24h", bucket="1h")
    assert "every bucket is zero" in out["verdict"]


@pytest.mark.asyncio
async def test_preview_on_an_unknown_metric_is_an_error_not_a_raise(seeded):
    out = await preview_metric(ctx_for(seeded), metric_id="nope", window="24h", bucket="1h")
    assert "error" in out


@pytest.mark.asyncio
async def test_preview_rejects_a_bad_window(seeded):
    out = await preview_metric(ctx_for(seeded), metric_id="picks", window="banana", bucket="1h")
    assert "error" in out


# ------------------------------------------------------------------ bind_card

@pytest.mark.asyncio
async def test_bind_kpi_card(seeded):
    out = await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="Picks",
                          metric_id="picks", window="24h", bucket="1h")
    assert out["created"] == "card"
    card = (await seeded.execute(select(Card))).scalar_one()
    assert card.metric_binding["metric_id"] == "picks"
    assert "group_by" not in card.metric_binding


@pytest.mark.asyncio
async def test_bar_card_requires_group_by(seeded):
    out = await bind_card(ctx_for(seeded), board_id="b1", type="bar", title="By whse",
                          metric_id="picks", window="24h", bucket="1h")
    assert "needs group_by" in out["error"]


@pytest.mark.asyncio
async def test_kpi_card_rejects_group_by(seeded):
    out = await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="Picks",
                          metric_id="picks", window="24h", bucket="1h", group_by="warehouse")
    assert "single value" in out["error"]


@pytest.mark.asyncio
async def test_line_card_may_split_and_any_card_may_filter(seeded):
    out = await bind_card(ctx_for(seeded), board_id="b1", type="line", title="By whse",
                          metric_id="picks", window="24h", bucket="1h", group_by="warehouse",
                          filters=[{"breakdown": "section", "value": "03"}])
    assert "error" not in out, out
    assert out["metric_binding"]["group_by"] == "warehouse"
    assert out["metric_binding"]["filters"] == {"section": "03"}
    dup = await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="K",
                          metric_id="picks", window="24h", bucket="1h",
                          filters=[{"breakdown": "section", "value": "03"},
                                   {"breakdown": "section", "value": "04"}])
    assert "only once" in dup["error"]


@pytest.mark.asyncio
async def test_table_type_is_redirected_to_the_right_tool(seeded):
    out = await bind_card(ctx_for(seeded), board_id="b1", type="table", title="T",
                          metric_id="picks", window="24h", bucket="1h")
    assert "create_query_card" in out["error"]


@pytest.mark.asyncio
async def test_bind_card_rejects_an_unknown_metric_and_board(seeded):
    assert "Unknown metric" in (await bind_card(
        ctx_for(seeded), board_id="b1", type="kpi", title="T",
        metric_id="nope", window="24h", bucket="1h"))["error"]
    assert "Unknown board" in (await bind_card(
        ctx_for(seeded), board_id="nope", type="kpi", title="T",
        metric_id="picks", window="24h", bucket="1h"))["error"]


@pytest.mark.asyncio
async def test_new_card_appends_after_a_gap_in_positions(seeded):
    """Positions can have gaps after a delete; len(cards) would collide."""
    seeded.add(Card(board_id="b1", key="x", type="kpi", title="Existing",
                    span=1, position=7, data={}))
    await seeded.commit()
    await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="New",
                    metric_id="picks", window="24h", bucket="1h")
    cards = (await seeded.execute(select(Card))).scalars().all()
    assert max(c.position for c in cards) == 8


@pytest.mark.asyncio
async def test_list_board_cards_shows_bindings(seeded):
    await bind_card(ctx_for(seeded), board_id="b1", type="bar", title="Mix",
                    metric_id="picks", window="24h", bucket="1h", group_by="warehouse")
    out = await list_board_cards(ctx_for(seeded), board_id="b1")
    assert out["cards"][0]["metric_binding"]["group_by"] == "warehouse"
    assert out["cards"][0]["has_query"] is False


@pytest.mark.asyncio
async def test_bind_card_no_longer_offers_donut(seeded):
    out = await bind_card(ctx_for(seeded), board_id="b1", type="donut", title="Mix",
                          metric_id="picks", window="24h", bucket="1h", group_by="warehouse")
    assert "error" in out and "bullet" in out["error"]


@pytest.mark.asyncio
async def test_bind_card_bar_is_across_and_sorted_and_takes_a_target(seeded):
    from app.models.atlas import Card
    out = await bind_card(ctx_for(seeded), board_id="b1", type="bar", title="By wh",
                          metric_id="picks", window="24h", bucket="1h", group_by="warehouse",
                          target_metric_id="picks")
    card = await seeded.get(Card, out["card_id"])
    assert card.metric_binding["horizontal"] is True and card.metric_binding["sort"] == "desc"
    assert card.metric_binding["target"] == {"kind": "metric", "metric_id": "picks"}
    bad = await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="K", metric_id="picks",
                          window="24h", bucket="1h", target_metric_id="nope")
    assert "Unknown target metric" in bad["error"]


@pytest.mark.asyncio
async def test_bind_card_heatmap_and_stacked_bar_rules(seeded):
    ok = await bind_card(ctx_for(seeded), board_id="b1", type="heatmap", title="H", metric_id="picks",
                         window="7d", bucket="1h")
    assert ok.get("card_id"), ok
    grouped = await bind_card(ctx_for(seeded), board_id="b1", type="heatmap", title="H", metric_id="picks",
                              window="7d", bucket="1h", group_by="warehouse")
    assert "hour and day" in grouped["error"]
    daily = await bind_card(ctx_for(seeded), board_id="b1", type="heatmap", title="H", metric_id="picks",
                            window="7d", bucket="1d")
    assert "bucket 1h" in daily["error"]
    stack = await bind_card(ctx_for(seeded), board_id="b1", type="stacked_bar", title="S", metric_id="picks",
                            window="7d", bucket="1d")
    assert "group_by" in stack["error"]


@pytest.mark.asyncio
async def test_bind_card_makes_a_progress_card_only_with_a_target(seeded):
    seeded.add(Metric(id="plan_m", display_name="Plan", formula="pick_count", unit=""))
    await seeded.commit()
    out = await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="Picks vs plan",
                          metric_id="picks", window="1d", bucket="1d", variant="value")
    assert "needs target_metric_id" in out["error"]
    out = await bind_card(ctx_for(seeded), board_id="b1", type="kpi", title="Picks vs plan",
                          metric_id="picks", window="1d", bucket="1d", variant="value",
                          target_metric_id="plan_m")
    card = (await seeded.execute(select(Card).where(Card.id == out["card_id"]))).scalar_one()
    assert card.metric_binding["variant"] == "value" and card.metric_binding["show"] == "percent"
