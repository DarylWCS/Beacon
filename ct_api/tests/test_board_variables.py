"""Beacon board variables: a board's Date and breakdown values fed to its cards."""
from datetime import date, datetime

import pytest

from app.atlas.board_vars import board_query_params, saved_values
from app.metrics.window import anchor, parse_bucket, parse_span, window_bounds
from app.models.metric import Metric
from tests.test_values import SplitRecorder, _get, measure, _tenant  # noqa: F401 -- fixture

NOW = datetime(2026, 10, 16, 14, 37)


# --------------------------------------------------------------------------- windows

def test_no_date_or_today_is_live():
    assert anchor(NOW, None) == (NOW, False)
    assert anchor(NOW, date(2026, 10, 16)) == (NOW, False)
    assert anchor(NOW, date(2026, 11, 1)) == (NOW, False)


def test_past_date_gives_a_complete_window_ending_that_day():
    end_at, complete = anchor(NOW, date(2026, 10, 10))
    b = window_bounds(end_at, parse_span("7d"), parse_bucket("1d"), complete)
    assert (b.cur_start, b.cur_end) == (datetime(2026, 10, 4), datetime(2026, 10, 11))
    assert (b.prev_start, b.prev_end) == (datetime(2026, 9, 27), datetime(2026, 10, 4))
    assert b.partial is False


def test_hourly_window_ends_at_midnight_after_the_date():
    end_at, complete = anchor(NOW, date(2026, 10, 10))
    b = window_bounds(end_at, parse_span("12h"), parse_bucket("1h"), complete)
    assert (b.cur_start, b.cur_end) == (datetime(2026, 10, 10, 12), datetime(2026, 10, 11))
    assert b.partial is False


def test_week_bucket_is_cut_at_the_date_not_the_end_of_its_week():
    # 2026-10-14 is a Wednesday: the week runs Mon 12th - Sun 18th, cut after Wednesday
    end_at, complete = anchor(NOW, date(2026, 10, 14))
    b = window_bounds(end_at, parse_span("1w"), parse_bucket("1w"), complete)
    assert (b.cur_start, b.cur_end) == (datetime(2026, 10, 12), datetime(2026, 10, 15))
    assert (b.prev_start, b.prev_end) == (datetime(2026, 10, 5), datetime(2026, 10, 8))
    assert b.partial is True


# --------------------------------------------------------------------------- /values

def _two_breakdowns(acc_id):
    return measure(acc_id, group_by=[{"field": "Warehouse", "as": "warehouse_code"},
                                     {"field": "Section", "as": "section_code"}])


@pytest.mark.asyncio
async def test_board_filter_applies_where_the_metric_offers_it(client, db_session):
    db_session.add_all([_two_breakdowns("bv"), Metric(id="bvm", display_name="BV", formula="bv", unit="")])
    await db_session.commit()
    rec = SplitRecorder()
    r = await _get(client, "/api/v1/values?metric=bvm&window=2h&bucket=1h"
                           "&board_filter=warehouse:01&board_filter=facility:1", rec)
    assert r.status_code == 200, r.text
    body = r.json()
    # facility is not a breakdown of this metric: skipped, not a 422
    assert body["filters"] == {"warehouse_code": "01"}
    assert body["board_filters"] == ["warehouse"]
    reads = [s for s, _ in rec.sql if "kv__status" not in s]
    assert reads and all("toString(warehouse_code) = {f0:String}" in s for s in reads)


@pytest.mark.asyncio
async def test_card_filter_and_group_by_win_over_the_board(client, db_session):
    db_session.add_all([_two_breakdowns("bw"), Metric(id="bwm", display_name="BW", formula="bw", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=bwm&window=2h&bucket=1h"
                           "&filter=warehouse:02&board_filter=warehouse:01", SplitRecorder())
    assert r.status_code == 200, r.text
    assert r.json()["filters"] == {"warehouse_code": "02"}
    assert "board_filters" not in r.json()

    r = await _get(client, "/api/v1/values?metric=bwm&window=2h&bucket=1h&group_by=section"
                           "&board_filter=section:03&board_filter=warehouse:01", SplitRecorder())
    assert r.status_code == 200, r.text
    assert r.json()["filters"] == {"warehouse_code": "01"}


@pytest.mark.asyncio
async def test_as_of_ends_the_window_at_that_day(client, db_session):
    db_session.add_all([measure("ba"), Metric(id="bam", display_name="BA", formula="ba", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=bam&window=7d&bucket=1d&as_of=2026-01-10",
                   SplitRecorder())
    assert r.status_code == 200, r.text
    w = r.json()["window"]
    assert (w["start"], w["end"], w["as_of"]) == ("2026-01-04T00:00:00", "2026-01-11T00:00:00", "2026-01-10")
    assert r.json()["partial_last_bucket"] is False

    r = await _get(client, "/api/v1/values?metric=bam&window=7d&bucket=1d&as_of=yesterday",
                   SplitRecorder())
    assert r.status_code == 422


# --------------------------------------------------------------------------- the board

@pytest.mark.asyncio
async def test_board_variables_save_and_validate(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    assert (await client.get("/api/v1/boards")).json()[0]["variables"] == []

    vars_ = [{"key": "date", "label": "Date", "value": "2026-10-10"},
             {"key": "facility", "label": "Facility", "value": "1"},
             {"key": "warehouse", "value": ""}]
    r = await client.put(f"/api/v1/boards/{bid}/variables", json={"variables": vars_})
    assert r.status_code == 200, r.text
    assert r.json()["variables"] == [
        {"key": "date", "label": "Date", "value": "2026-10-10"},
        {"key": "facility", "label": "Facility", "value": "1"},
        {"key": "warehouse", "label": None, "value": None},
    ]
    assert (await client.get("/api/v1/boards")).json()[0]["variables"][1]["value"] == "1"

    bad = [
        [{"key": "date", "value": "10/10/2026"}],
        [{"key": "facility"}, {"key": "facility"}],
        [{"key": "Facility Code"}],
    ]
    for body in bad:
        r = await client.put(f"/api/v1/boards/{bid}/variables", json={"variables": body})
        assert r.status_code == 422, body


@pytest.mark.asyncio
async def test_metric_binding_keeps_ignore_board(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    cid = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "blank_kpi"})).json()["id"]
    binding = {"metric_id": "m", "window": "7d", "bucket": "1d", "ignore_board": True}
    r = await client.patch(f"/api/v1/cards/{cid}", json={"metric_binding": binding})
    assert r.status_code == 200, r.text
    assert r.json()["metric_binding"]["ignore_board"] is True


# --------------------------------------------------------------------------- query cards

def test_query_placeholders_take_board_values():
    sql = ("SELECT 1 FROM t WHERE ({facility:String} = '' OR facility = {facility:String}) "
           "AND d <= {as_of:Date} AND w = {warehouse:String}")
    today = date(2026, 10, 16)
    assert board_query_params(sql, None, {"facility": "1"}, today) == {
        "facility": "1", "as_of": today, "warehouse": ""}
    assert board_query_params(sql, date(2026, 10, 1), {}, today)["as_of"] == date(2026, 10, 1)
    assert board_query_params(sql, date(2027, 1, 1), {}, today)["as_of"] == today
    assert board_query_params("SELECT 1", None, {"facility": "1"}, today) == {}


def test_saved_values_reads_the_stored_variables():
    assert saved_values([{"key": "date", "value": "2026-10-10"}, {"key": "facility", "value": " 1 "},
                         {"key": "warehouse", "value": None}, {"key": "date2", "value": ""}]) == (
        date(2026, 10, 10), {"facility": "1"})
    assert saved_values(None) == (None, {})
