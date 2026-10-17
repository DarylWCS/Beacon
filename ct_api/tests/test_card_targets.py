"""A card's target on GET /values: a fixed value, the metric's green threshold, or
another metric read the same way as the card (chart-types plan, Phase 1)."""
from datetime import datetime

import pytest

from app.metrics import thresholds
from app.models.metric import Metric
from tests.test_values import Recorder, _get, measure, _tenant  # noqa: F401 -- fixture

BASE = "/api/v1/values?metric=picks_m&window=2h&bucket=1h"


async def _setup(db, **picks_metric):
    db.add_all([
        measure("picks", group_by=[{"field": "Warehouse", "as": "warehouse"},
                                   {"field": "Section", "as": "section"}]),
        measure("budget", detail_level="1h", group_by=[{"field": "Warehouse", "as": "warehouse"},
                                                     {"field": "Section", "as": "section"}]),
        measure("daily_budget", detail_level="1d"),
        Metric(id="picks_m", display_name="Picks", formula="picks", unit="", **picks_metric),
        Metric(id="budget_m", display_name="Budget picks", formula="budget", unit=""),
        Metric(id="daily_m", display_name="Daily budget", formula="daily_budget", unit=""),
    ])
    await db.commit()


@pytest.mark.asyncio
async def test_a_metric_target_gives_target_series_and_variance(client, db_session):
    await _setup(db_session)
    rec = Recorder(totals={"kv_picks": [120, 100], "kv_budget": [150, 140]},
                   series={"kv_picks": [(datetime(2026, 10, 3, 9), 50), (datetime(2026, 10, 3, 10), 70)],
                           "kv_budget": [(datetime(2026, 10, 3, 9), 75), (datetime(2026, 10, 3, 10), 75)]})
    r = await _get(client, BASE + "&target=metric:budget_m&filter=warehouse:01&board_filter=section:3", rec)
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["value"], b["target"], b["target_label"]) == (120.0, 150.0, "Budget picks")
    assert b["target_series"] == [75.0, 75.0]
    assert (b["variance"], b["variance_pct"]) == (-30.0, -20.0)
    assert b["target_note"] is None
    # the target is read with the card's own filters and board variables, as its tenant
    budget_reads = [p for s, p in rec.sql if "kv_budget" in s]
    assert budget_reads and all(p.get("f0") == "01" and p.get("f1") == "3" and p["tenant"] == 1
                                for p in budget_reads)


@pytest.mark.asyncio
async def test_an_unreadable_target_is_null_not_an_error(client, db_session):
    await _setup(db_session)
    rec = Recorder(totals={"kv_picks": [120]})
    r = await _get(client, BASE + "&target=metric:nope", rec)
    assert r.status_code == 200, r.text
    assert r.json()["target"] is None and "nope" in r.json()["target_note"]
    assert r.json()["value"] == 120.0 and r.json()["variance"] is None


@pytest.mark.asyncio
async def test_a_daily_target_on_an_hourly_card_explains_itself(client, db_session):
    await _setup(db_session)
    r = await _get(client, BASE + "&target=metric:daily_m", Recorder(totals={"kv_picks": [120]}))
    assert r.status_code == 200, r.text
    assert r.json()["target"] is None
    assert "Daily budget" in r.json()["target_note"]


@pytest.mark.asyncio
async def test_threshold_and_value_targets(client, db_session):
    await _setup(db_session, thresholds={"red": "< 90", "amber": "< 100", "green": ">= 100"})
    r = await _get(client, BASE + "&target=threshold", Recorder(totals={"kv_picks": [120]}))
    b = r.json()
    assert (b["target"], b["variance"], b["variance_pct"]) == (100.0, 20.0, 20.0)
    assert b["bands"] == [90.0, 100.0]
    r = await _get(client, BASE + "&target=value:0", Recorder(totals={"kv_picks": [120]}))
    assert (r.json()["target"], r.json()["variance_pct"]) == (0.0, None)


@pytest.mark.asyncio
async def test_threshold_target_without_a_green_rule(client, db_session):
    await _setup(db_session)
    r = await _get(client, BASE + "&target=threshold", Recorder(totals={"kv_picks": [120]}))
    assert r.json()["target"] is None and "green" in r.json()["target_note"]
    assert "bands" not in r.json()


@pytest.mark.asyncio
async def test_a_grouped_target_is_matched_by_label(client, db_session):
    await _setup(db_session)
    rec = Recorder(groups={"kv_picks": [("01", 50), ("02", 30)], "kv_budget": [("02", 40), ("09", 5)]})
    r = await _get(client, BASE + "&group_by=warehouse&target=metric:budget_m", rec)
    assert r.status_code == 200, r.text
    g = r.json()["groups"]
    assert g["labels"] == ["01", "02"] and g["target"] == [None, 40.0]


@pytest.mark.asyncio
async def test_a_bad_target_parameter_is_422(client, db_session):
    await _setup(db_session)
    r = await _get(client, BASE + "&target=budget", Recorder(totals={"kv_picks": [1]}))
    assert r.status_code == 422


def test_band_edges():
    assert thresholds.band_edges({"red": "< 95", "amber": "< 98", "green": ">= 98"}) == [95.0, 98.0]
    assert thresholds.band_edges({"red": "> 10"}) == [10.0]
    assert thresholds.band_edges(None) == [] and thresholds.band_edges({"red": "low"}) == []


@pytest.mark.asyncio
async def test_a_card_binding_keeps_its_target(client):
    from app.schemas.atlas import MetricBinding, target_param
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    cid = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "blank_kpi"})).json()["id"]
    binding = {"metric_id": "m", "window": "7d", "bucket": "1d",
               "target": {"kind": "metric", "metric_id": "budget_m"}, "horizontal": True, "sort": "desc"}
    r = await client.patch(f"/api/v1/cards/{cid}", json={"metric_binding": binding, "type": "bullet"})
    assert r.status_code == 200, r.text
    assert r.json()["type"] == "bullet"
    assert r.json()["metric_binding"]["target"] == {"kind": "metric", "metric_id": "budget_m"}
    bad = {**binding, "target": {"kind": "metric"}}
    assert (await client.patch(f"/api/v1/cards/{cid}", json={"metric_binding": bad})).status_code == 422
    assert target_param(MetricBinding(**{**binding, "target": {"kind": "value", "value": 95}}).target) == "value:95"
    assert target_param(MetricBinding(**{**binding, "target": {"kind": "threshold"}}).target) == "threshold"
    assert target_param(MetricBinding(**{**binding, "target": {"kind": "value", "value": 0}}).target) == "value:0"


# --------------------------------------------------------------------------- 0 is a target, None is none

H = [datetime(2026, 10, 3, 9), datetime(2026, 10, 3, 10)]


@pytest.mark.asyncio
async def test_a_target_of_zero_is_a_target(client, db_session):
    """A budget keyed as 0 (zero shorts) has rows, so it is 0, not "no target"."""
    await _setup(db_session)
    rec = Recorder(totals={"kv_picks": [5, 4], "kv_budget": [0, 0]},
                   series={"kv_picks": [(H[0], 2.0, 1), (H[1], 3.0, 1)],
                           "kv_budget": [(H[0], 0.0, 1), (H[1], 0.0, 1)]})
    b = (await _get(client, BASE + "&target=metric:budget_m", rec)).json()
    assert b["target"] == 0.0 and b["target_series"] == [0.0, 0.0]
    assert (b["variance"], b["variance_pct"]) == (5.0, None)      # no percentage of zero
    assert b["target_note"] is None


@pytest.mark.asyncio
async def test_no_budget_rows_is_no_target(client, db_session):
    """Nobody keyed a budget: the sum is 0 but there are no rows, so there is no target."""
    await _setup(db_session)
    rec = Recorder(totals={"kv_picks": [5, 4], "kv_budget": [0, 0]},
                   series={"kv_picks": [(H[0], 2.0, 1), (H[1], 3.0, 1)],
                           "kv_budget": [(H[0], 0.0, 0), (H[1], 0.0, 0)]})
    b = (await _get(client, BASE + "&target=metric:budget_m", rec)).json()
    assert b["target"] is None and b["target_series"] is None and b["variance"] is None
    assert b["target_note"] == "No Budget picks for this period."


@pytest.mark.asyncio
async def test_a_partly_keyed_budget_has_gaps_and_says_so(client, db_session):
    await _setup(db_session)
    rec = Recorder(totals={"kv_picks": [5, 4], "kv_budget": [3, 3]},
                   series={"kv_picks": [(H[0], 2.0, 1), (H[1], 3.0, 1)],
                           "kv_budget": [(H[0], 0.0, 0), (H[1], 3.0, 1)]})
    b = (await _get(client, BASE + "&target=metric:budget_m", rec)).json()
    assert b["target"] == 3.0 and b["target_series"] == [None, 3.0]
    assert b["target_note"] == "Budget picks covers 1 of 2 buckets in the window."


@pytest.mark.asyncio
async def test_grouped_zero_and_missing_targets_differ(client, db_session):
    await _setup(db_session)
    rec = Recorder(groups={"kv_picks": [("01", 5), ("02", 3)], "kv_budget": [("01", 0)]})
    g = (await _get(client, BASE + "&group_by=warehouse&target=metric:budget_m", rec)).json()["groups"]
    assert g["target"] == [0.0, None]                # 01 budgeted at zero, 02 not budgeted
