"""Chart types, Phase 3: waterfall, the last-year series, the chart examples."""
from datetime import datetime

import pytest

from app.atlas import seed
from app.atlas.query_shapes import ShapeError, shape_result
from app.models.metric import Metric
from tests.test_values import Recorder, _get, measure, _tenant  # noqa: F401 -- fixture


def test_waterfall_six_rows_are_five_deltas_and_a_total():
    rows = [{"step": s, "h": v} for s, v in
            [("Release", 3.5), ("Pick", 6), ("Pack", 1.5), ("Stage", 2), ("Load", 1), ("Order to dispatch", 14)]]
    out = shape_result("waterfall", ["step", "h"], rows, {"unit": "h"})
    assert [s["kind"] for s in out["steps"]] == ["delta"] * 5 + ["total"]
    assert out["steps"][0] == {"name": "Release", "value": 3.5, "kind": "delta"}
    named = shape_result("waterfall", ["step", "h"], rows, {"total_rows": ["Pick", "Order to dispatch"]})
    assert [s["kind"] for s in named["steps"]].count("total") == 2
    with pytest.raises(ShapeError, match="total_rows"):
        shape_result("waterfall", ["step", "h"], rows, {"total_rows": ["Nope"]})


@pytest.mark.asyncio
async def test_last_year_is_a_series_beside_the_totals(client, db_session):
    db_session.add_all([measure("picks"), Metric(id="pm", display_name="P", formula="picks", unit="")])
    await db_session.commit()
    t = [datetime(2026, 10, 3, h) for h in (9, 10)]
    rec = Recorder(totals={"kv_picks": [10]}, series={"kv_picks": [(t[0], 4.0, 1), (t[1], 6.0, 1)]})
    body = (await _get(client, "/api/v1/values?metric=pm&window=2h&bucket=1h&compare=last_year", rec)).json()
    assert body["series_ly"] == [4.0, 6.0] and len(body["series_ly"]) == len(body["spark"])
    starts = sorted(p["start"] for s, p in rec.sql if "WITH FILL" in s)
    assert starts[0].year == 2025 and starts[-1].year == 2026     # a year earlier, the same window
    plain = (await _get(client, "/api/v1/values?metric=pm&window=2h&bucket=1h", Recorder(totals={"kv_picks": [1]}))).json()
    assert "series_ly" not in plain


@pytest.mark.asyncio
async def test_a_waterfall_takes_no_metric(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    cid = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "blank_kpi"})).json()["id"]
    r = await client.patch(f"/api/v1/cards/{cid}", json={"type": "waterfall", "metric_binding":
                                                         {"metric_id": "m", "window": "7d", "bucket": "1d"}})
    assert r.status_code == 422 and "stored query" in r.text


def test_every_new_type_has_a_sample_card_in_the_library():
    keys = {i["key"] for g in seed.LIBRARY for i in g["items"]}
    for key, card_type in [("ex_bullet", "bullet"), ("ex_hbar", "bar"), ("ex_heatmap", "heatmap"),
                           ("ex_stacked", "stacked_bar"), ("ex_waterfall", "waterfall"), ("ex_exceptions", "table")]:
        assert key in keys
        assert seed.instantiate(key)["type"] == card_type
    heat = seed.instantiate("ex_heatmap")["data"]
    assert len(heat["values"]) == len(heat["rows"]) and any(v is None for r in heat["values"] for v in r)


@pytest.mark.asyncio
async def test_examples_board_binds_what_exists_once(client, db_session):
    db_session.add_all([Metric(id="pick_shippers_m", display_name="Picks", formula="picks_shippers", unit=""),
                        Metric(id="pick_rate", display_name="Rate", formula="a / b", unit="")])
    await db_session.commit()
    r = await client.post("/api/v1/boards/examples")
    assert r.status_code == 200, r.text
    board = r.json()
    types = [c["type"] for c in board["cards"]]
    # pick_shippers_m cards, the heatmap on pick_rate, the samples; no receipts or fill-rate metric here
    assert types == ["kpi", "line", "bullet", "heatmap", "stacked_bar", "waterfall", "table"]
    kpi = board["cards"][0]["metric_binding"]
    assert kpi["target"] is None                      # budget_picks_m does not exist here: dropped
    assert board["cards"][1]["metric_binding"]["compare_last_year"] is True
    again = await client.post("/api/v1/boards/examples")
    assert again.json()["id"] == board["id"]
    assert len((await client.get("/api/v1/boards")).json()) == 1
