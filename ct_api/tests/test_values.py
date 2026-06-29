# ct_api/tests/test_values.py
import pytest
from app.main import app
from app.clickhouse import get_ch_query
from app.models.metric import Metric
from app.models.accumulator import Accumulator


def _fake_ch(rows_for_total, series_rows):
    """Return total rows for total queries, series rows for series queries."""
    def run(sql, params):
        return series_rows if "toStartOfInterval" in sql else rows_for_total
    return run


@pytest.mark.asyncio
async def test_values_returns_value_delta_spark(client, db_session):
    db_session.add(Accumulator(
        id="picks", display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}],
        filter="", group_by=[],
    ))
    db_session.add(Metric(id="pick_count", display_name="Pick count", formula="picks", unit=""))
    await db_session.commit()

    # total query -> 120; series -> 3 buckets
    app.dependency_overrides[get_ch_query] = lambda: _fake_ch([(120,)], [("b1", 40), ("b2", 30), ("b3", 50)])
    try:
        resp = await client.get("/api/v1/values?metric=pick_count&window=3h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["metric"] == "pick_count"
    assert body["display_name"] == "Pick count"
    assert body["value"] == 120.0
    assert body["delta"] == 0.0  # current total == prev total (fake returns same)
    assert body["delta_label"] == "vs prev 3h"
    assert body["spark"] == [40.0, 30.0, 50.0]


@pytest.mark.asyncio
async def test_values_unknown_metric_404(client):
    resp = await client.get("/api/v1/values?metric=nope&window=24h&bucket=1h")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_values_bad_window_422(client, db_session):
    db_session.add(Metric(id="m", display_name="M", formula="x", unit=""))
    await db_session.commit()
    resp = await client.get("/api/v1/values?metric=m&window=banana&bucket=1h")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_values_missing_accumulator_500(client, db_session):
    db_session.add(Metric(id="m2", display_name="M2", formula="ghost", unit=""))
    await db_session.commit()
    app.dependency_overrides[get_ch_query] = lambda: _fake_ch([(1,)], [])
    try:
        resp = await client.get("/api/v1/values?metric=m2&window=24h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    assert resp.status_code == 500


@pytest.mark.asyncio
async def test_values_delta_uses_previous_window(client, db_session):
    db_session.add(Accumulator(
        id="picks2", display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}],
        filter="", group_by=[],
    ))
    db_session.add(Metric(id="pick_count2", display_name="Pick count", formula="picks2", unit=""))
    await db_session.commit()

    totals = iter([[(120,)], [(100,)]])  # 1st total call = current=120, 2nd = previous=100

    def run(sql, params):
        if "toStartOfInterval" in sql:
            return [("b1", 60), ("b2", 60)]
        return next(totals)

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=pick_count2&window=2h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["value"] == 120.0
    assert body["delta"] == 20.0  # (120-100)/100*100


@pytest.mark.asyncio
async def test_values_clickhouse_error_503(client, db_session):
    db_session.add(Accumulator(
        id="picks3", display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}],
        filter="", group_by=[],
    ))
    db_session.add(Metric(id="pc3", display_name="PC", formula="picks3", unit=""))
    await db_session.commit()

    def boom(sql, params):
        raise ConnectionError("clickhouse down")

    app.dependency_overrides[get_ch_query] = lambda: boom
    try:
        resp = await client.get("/api/v1/values?metric=pc3&window=24h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_values_bad_accumulator_type_500(client, db_session):
    db_session.add(Accumulator(
        id="weird", display_name="Weird", type="MEDIAN",
        event_sources=[{"event_type": "Perform a Pick", "field": "x"}],
        filter="", group_by=[],
    ))
    db_session.add(Metric(id="pc4", display_name="PC4", formula="weird", unit=""))
    await db_session.commit()

    app.dependency_overrides[get_ch_query] = lambda: (lambda sql, params: [(1,)])
    try:
        resp = await client.get("/api/v1/values?metric=pc4&window=24h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    assert resp.status_code == 500


@pytest.mark.asyncio
async def test_values_ratio_formula_per_bucket(client, db_session):
    db_session.add(Accumulator(
        id="num", display_name="Num", type="SUM",
        event_sources=[{"event_type": "Picks", "field": "n"}], filter="", group_by=[],
    ))
    db_session.add(Accumulator(
        id="den", display_name="Den", type="SUM",
        event_sources=[{"event_type": "Hours", "field": "h"}], filter="", group_by=[],
    ))
    db_session.add(Metric(id="ratio", display_name="Ratio", formula="num / den", unit="/hr"))
    await db_session.commit()

    def run(sql, params):
        is_series = "toStartOfInterval" in sql
        if "picks_raw" in sql:
            return [("b1", 50), ("b2", 50)] if is_series else [(100,)]
        if "hours_raw" in sql:
            return [("b1", 2), ("b2", 2)] if is_series else [(4,)]
        return [(0,)]

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=ratio&window=2h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["value"] == 25.0          # 100 / 4
    assert body["spark"] == [25.0, 25.0]  # per-bucket 50/2


@pytest.mark.asyncio
async def test_values_series_includes_bucket_labels(client, db_session):
    from datetime import datetime
    db_session.add(Accumulator(
        id="bl_picks", display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}], filter="", group_by=[]))
    db_session.add(Metric(id="bl_m", display_name="Picks", formula="bl_picks", unit=""))
    await db_session.commit()

    def run(sql, params):
        if "toStartOfInterval" in sql:
            return [(datetime(2026, 6, 28, 10), 5), (datetime(2026, 6, 28, 11), 7)]
        return [(12,)]

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=bl_m&window=2h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    body = resp.json()
    assert resp.status_code == 200, resp.text
    assert body["bucket_labels"] == ["2026-06-28T10:00:00", "2026-06-28T11:00:00"]
    assert len(body["bucket_labels"]) == len(body["spark"])


@pytest.mark.asyncio
async def test_values_grouped_single_accumulator(client, db_session):
    db_session.add(Accumulator(
        id="g_picks", display_name="Picks", type="SUM",
        event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"}], filter="", group_by=[]))
    db_session.add(Metric(id="g_m", display_name="Picks by WH", formula="g_picks", unit=""))
    await db_session.commit()

    def run(sql, params):
        assert "GROUP BY g" in sql  # grouped mode only
        return [("WH-A", 30), ("WH-B", 50), ("WH-C", 10)]

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=g_m&window=24h&bucket=1h&group_by=Warehouse")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    body = resp.json()
    assert resp.status_code == 200, resp.text
    assert body["groups"]["labels"] == ["WH-B", "WH-A", "WH-C"]  # sorted by value desc
    assert body["groups"]["values"] == [50.0, 30.0, 10.0]
    assert "spark" not in body  # grouped mode omits the scalar/series block


@pytest.mark.asyncio
async def test_values_grouped_ratio_per_category(client, db_session):
    db_session.add(Accumulator(id="g_num", display_name="N", type="SUM",
        event_sources=[{"event_type": "Picks", "field": "n"}], filter="", group_by=[]))
    db_session.add(Accumulator(id="g_den", display_name="D", type="SUM",
        event_sources=[{"event_type": "Hours", "field": "h"}], filter="", group_by=[]))
    db_session.add(Metric(id="g_ratio", display_name="Ratio", formula="g_num / g_den", unit=""))
    await db_session.commit()

    def run(sql, params):
        if "picks_raw" in sql:
            return [("WH-A", 100), ("WH-B", 40)]
        if "hours_raw" in sql:
            return [("WH-A", 4), ("WH-B", 8)]
        return []

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=g_ratio&window=24h&bucket=1h&group_by=Warehouse")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    body = resp.json()
    assert resp.status_code == 200, resp.text
    # WH-A = 100/4 = 25, WH-B = 40/8 = 5  -> sorted desc
    assert body["groups"]["labels"] == ["WH-A", "WH-B"]
    assert body["groups"]["values"] == [25.0, 5.0]


@pytest.mark.asyncio
async def test_values_grouped_empty_group_by_422(client, db_session):
    db_session.add(Metric(id="g_e", display_name="E", formula="x", unit=""))
    await db_session.commit()
    resp = await client.get("/api/v1/values?metric=g_e&window=24h&bucket=1h&group_by=")
    assert resp.status_code == 422
