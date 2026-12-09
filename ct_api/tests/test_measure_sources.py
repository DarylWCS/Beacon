"""Which views get a shared source table, and whether materialising one pays off.

Spec: docs/superpowers/specs/2026-12-09-shared-measure-source-tables-design.md
"""
import pytest

from app.metrics import sources
from app.metrics.sources import Consumer


def c(view, measure_id, refresh_minutes=60, time_column="ship_date"):
    return Consumer(view=view, measure_id=measure_id, refresh_minutes=refresh_minutes,
                    time_column=time_column)


# ------------------------------------------------------------------ the rollout gate

@pytest.mark.parametrize("value", [None, "", "   "])
def test_unset_means_nothing_is_materialised(value):
    """Phase 1: the machinery is in place and switched off, so nothing changes."""
    assert sources.parse_enabled(value) == frozenset()


def test_named_views_only():
    assert sources.parse_enabled("dv_a, dv_b") == frozenset({"dv_a", "dv_b"})
    assert sources.parse_enabled("dv_a,,  ,dv_b ") == frozenset({"dv_a", "dv_b"})


@pytest.mark.parametrize("value", ["auto", "AUTO", " Auto "])
def test_auto_means_every_eligible_view(value):
    assert sources.parse_enabled(value) is None


def test_gate_cannot_make_an_ineligible_view_eligible():
    """A named view with only one consumer stays on the live view."""
    assert sources.plan([c("dv_one", "m1")], "dv_one") == {}


def test_gate_narrows_to_the_views_named():
    consumers = [c("dv_a", "m1"), c("dv_a", "m2"), c("dv_b", "m3"), c("dv_b", "m4")]
    assert set(sources.plan(consumers, "dv_a")) == {"dv_a"}
    assert set(sources.plan(consumers, "auto")) == {"dv_a", "dv_b"}
    assert sources.plan(consumers, "") == {}


# ------------------------------------------------------------------ eligibility

def test_a_view_needs_two_consumers_to_be_worth_sharing():
    out = sources.eligible([c("dv_a", "m1"), c("dv_a", "m2"), c("dv_solo", "m3")])
    assert set(out) == {"dv_a"}
    assert out["dv_a"].consumers == ("m1", "m2")


def test_cadence_is_the_finest_consumer_so_nothing_gets_staler():
    out = sources.eligible([c("dv_a", "slow", 60), c("dv_a", "fast", 30), c("dv_a", "mid", 45)])
    assert out["dv_a"].cadence_minutes == 30


def test_time_column_only_when_every_consumer_shares_it():
    same = sources.eligible([c("dv_a", "m1", time_column="ship_date"),
                             c("dv_a", "m2", time_column="ship_date")])
    assert same["dv_a"].time_column == "ship_date"
    mixed = sources.eligible([c("dv_a", "m1", time_column="ship_date"),
                              c("dv_a", "m2", time_column="created_ts")])
    assert mixed["dv_a"].time_column is None


def test_plan_names_the_clickhouse_objects():
    plan = sources.eligible([c("dv_assignment_line", "m1"), c("dv_assignment_line", "m2")])["dv_assignment_line"]
    assert plan.table == "ct_metric.src_dv_assignment_line"
    assert plan.mv == "ct_metric.src_dv_assignment_line_mv"


# ------------------------------------------------------------------ does it pay off

def test_cost_per_hour():
    assert sources.cost_per_hour(30.0, 60) == 30.0
    assert sources.cost_per_hour(30.0, 30) == 60.0
    assert sources.cost_per_hour(2.0, 2) == 60.0
    with pytest.raises(ValueError):
        sources.cost_per_hour(1.0, 0)


def _plan(views):
    return sources.eligible(views)[views[0].view]


def test_the_measured_dv_assignment_line_case_pays_off():
    """The numbers from the spec: 4 measures, one every 30 min and three hourly.
    696 MV-s/hour against the view, 172 against the table."""
    consumers = [c("dv_assignment_line", "pick_units", 60),
                 c("dv_assignment_line", "pick_units_picked", 30),
                 c("dv_assignment_line", "repicks_created", 60),
                 c("dv_assignment_line", "repicks_completed", 60)]
    plan = _plan(consumers)
    assert plan.cadence_minutes == 30
    assert sources.pays_off(
        plan, build_seconds=74.8,
        view_seconds={"pick_units": 358.2, "pick_units_picked": 113.9,
                      "repicks_created": 32.1, "repicks_completed": 78.4},
        table_seconds={"pick_units": 2.8, "pick_units_picked": 8.8,
                       "repicks_created": 1.0, "repicks_completed": 1.4},
        refresh_minutes={"pick_units": 60, "pick_units_picked": 30,
                         "repicks_created": 60, "repicks_completed": 60})


def test_a_cheap_view_on_a_fine_cadence_does_not_pay_off():
    """dv_assignment: six measures, but the view costs about a second and the finest
    consumer runs every two minutes, so the source would rebuild 30 times an hour.
    Sharing a view is not on its own a reason to materialise it."""
    consumers = [c("dv_assignment", f"m{i}", 2) for i in range(6)]
    plan = _plan(consumers)
    assert plan.cadence_minutes == 2
    assert not sources.pays_off(
        plan, build_seconds=20.0,
        view_seconds={f"m{i}": 1.5 for i in range(6)},
        table_seconds={f"m{i}": 0.3 for i in range(6)},
        refresh_minutes={f"m{i}": 2 for i in range(6)})


def test_a_saving_inside_the_margin_is_refused():
    consumers = [c("dv_a", "m1", 60), c("dv_a", "m2", 60)]
    plan = _plan(consumers)
    args = dict(view_seconds={"m1": 50.0, "m2": 50.0}, table_seconds={"m1": 5.0, "m2": 5.0},
                refresh_minutes={"m1": 60, "m2": 60})
    # before = 100 s/hour. after = build + 10.
    assert sources.pays_off(plan, build_seconds=40.0, **args)       # 50 < 100 × 0.7
    assert not sources.pays_off(plan, build_seconds=65.0, **args)   # 75 > 70, inside the margin
    assert sources.pays_off(plan, build_seconds=65.0, margin=0.0, **args)


def test_an_unmeasured_consumer_is_never_materialised_on_a_guess():
    plan = _plan([c("dv_a", "m1", 60), c("dv_a", "m2", 60)])
    assert not sources.pays_off(
        plan, build_seconds=1.0, view_seconds={"m1": 500.0}, table_seconds={"m1": 1.0},
        refresh_minutes={"m1": 60, "m2": 60})


def test_margin_must_be_a_fraction():
    plan = _plan([c("dv_a", "m1"), c("dv_a", "m2")])
    with pytest.raises(ValueError):
        sources.pays_off(plan, build_seconds=1.0, view_seconds={}, table_seconds={},
                         refresh_minutes={}, margin=1.0)


# ------------------------------------------------------------------ schema check

def test_source_objects_are_registered_with_their_dependencies():
    from app.schema.registry import source_objects
    table, mv = source_objects(["dv_putaway_task"])
    assert table.id == "table:ct_metric.src_dv_putaway_task"
    assert mv.id == "materialized_view:ct_metric.src_dv_putaway_task_mv"
    assert table.depends_on == ["view:ct_reporting.dv_putaway_task"]
    assert mv.depends_on == ["table:ct_metric.src_dv_putaway_task",
                             "view:ct_reporting.dv_putaway_task"]
    assert (table.origin, table.origin_ref) == ("measure", "dv_putaway_task")


async def test_built_sources_are_recorded_for_the_schema_check(monkeypatch):
    """Without this a source is only ever compared with whatever the first check found,
    so the first rebuild — a changed cadence, a changed view — reads as drift for ever."""
    from app.metrics import builder as mb
    seen = {}

    async def fake_record(db, conn, ids):
        seen["conn"], seen["ids"] = conn, ids

    async def fake_conn(db):
        return "conn-1"

    monkeypatch.setattr("app.schema.record.record_quietly", fake_record)
    monkeypatch.setattr("app.schema.build.event_connection_id", fake_conn)

    await mb._record_sources_for_schema_check(None, ["dv_putaway_pallet", "dv_putaway_task"])
    assert seen["conn"] == "conn-1"
    assert seen["ids"] == [
        "table:ct_metric.src_dv_putaway_pallet",
        "materialized_view:ct_metric.src_dv_putaway_pallet_mv",
        "table:ct_metric.src_dv_putaway_task",
        "materialized_view:ct_metric.src_dv_putaway_task_mv"]


async def test_nothing_is_recorded_when_no_source_was_built(monkeypatch):
    from app.metrics import builder as mb
    called = []
    monkeypatch.setattr("app.schema.record.record_quietly",
                        lambda *a, **k: called.append(a))
    await mb._record_sources_for_schema_check(None, [])
    assert called == []
