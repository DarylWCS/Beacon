"""GET /values over the measure views (plan Phase 2, Tasks 7 and 8)."""
from datetime import datetime

import pytest

from app.clickhouse import get_ch_query
from app.main import app
from app.models.accumulator import Accumulator
from app.models.metric import Metric


def measure(acc_id, **kw):
    base = dict(id=acc_id, display_name=acc_id.title(), type="COUNT", source_kind="event",
                event_sources=[{"event_type": "Perform a Pick", "field": ""}], filter="",
                group_by=[{"field": "Warehouse", "as": "warehouse_code"}],
                detail_level="1h", build_status="live", built_mode="view")
    return Accumulator(**{**base, **kw})


class Recorder:
    """Answers by query kind and remembers every statement."""

    def __init__(self, totals=None, series=None, groups=None, status=None, latest=None):
        self.totals = totals or {}          # view -> list of totals, consumed in order
        self.series = series or {}          # view -> rows
        self.groups = groups or {}          # view -> rows
        self.status = status or []
        self.latest = latest
        self.sql: list[tuple[str, dict]] = []

    def __call__(self, sql, params):
        self.sql.append((sql, params))
        if "kv__status" in sql:
            return self.status
        view = next((v for v in list(self.totals) + list(self.series) + list(self.groups) if v in sql), None)
        if "max(bucket)" in sql:
            return [(self.latest,)]
        if "GROUP BY g" in sql:
            return self.groups.get(view, [])
        if "WITH FILL" in sql:
            return self.series.get(view, [])
        vals = self.totals.get(view, [0])
        return [(vals.pop(0) if len(vals) > 1 else vals[0],)]


async def _get(client, url, rec):
    app.dependency_overrides[get_ch_query] = lambda: rec
    return await client.get(url)


@pytest.mark.asyncio
async def test_value_delta_spark_and_freshness(client, db_session):
    db_session.add(measure("picks"))
    db_session.add(Metric(id="pick_count", display_name="Pick count", formula="picks", unit=""))
    await db_session.commit()
    rec = Recorder(totals={"kv_picks": [120, 100]},
                   series={"kv_picks": [(datetime(2026, 10, 3, 8), 40), (datetime(2026, 10, 3, 9), 30),
                                        (datetime(2026, 10, 3, 10), 50)]},
                   latest=datetime(2026, 10, 3, 10))
    r = await _get(client, "/api/v1/values?metric=pick_count&window=3h&bucket=1h", rec)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["value"] == 120.0 and body["delta"] == 20.0
    assert body["delta_label"] == "vs same point, prev 3h"
    assert body["spark"] == [40.0, 30.0, 50.0]
    assert body["bucket_labels"][-1] == "2026-10-03T10:00:00"
    assert body["partial_last_bucket"] is True
    assert body["latest_bucket"] == "2026-10-03T10:00:00"
    assert body["window"]["timezone"] == "Africa/Johannesburg"
    assert body["as_of"] and body["stale"] is False            # plain views: as of now

    reads = [s for s, _ in rec.sql if "kv__status" not in s]
    assert all("FROM ct_reporting.kv_picks" in s for s in reads)
    assert all("use_query_cache = 1" in s for s in reads)
    assert not any("_raw" in s for s, _ in rec.sql)
    cur, prev = rec.sql[1][1], rec.sql[2][1]                    # after the status query
    assert cur["end"] > cur["start"] and prev["end"] - prev["start"] <= cur["end"] - cur["start"]


@pytest.mark.asyncio
async def test_freshness_from_preaggregated_measures(client, db_session):
    db_session.add(measure("picks", built_mode="preagg"))
    db_session.add(Metric(id="m", display_name="M", formula="picks", unit=""))
    await db_session.commit()
    rec = Recorder(totals={"kv_picks": [1]},
                   status=[("picks", "preagg", datetime(2026, 10, 3, 8, 40), 400, 1)])
    body = (await _get(client, "/api/v1/values?metric=m&window=2h&bucket=1h", rec)).json()
    assert body["as_of"] == "2026-10-03T10:40:00"                # UTC 08:40 -> Johannesburg
    assert body["age_seconds"] == 400 and body["stale"] is True


@pytest.mark.asyncio
async def test_ratio_formula_across_two_views(client, db_session):
    db_session.add_all([measure("num", type="SUM"), measure("den", type="SUM"),
                        Metric(id="ratio", display_name="Ratio", formula="num / den", unit="/hr")])
    await db_session.commit()
    rec = Recorder(totals={"kv_num": [100], "kv_den": [4]},
                   series={"kv_num": [("b1", 50), ("b2", 50)], "kv_den": [("b1", 2), ("b2", 2)]})
    body = (await _get(client, "/api/v1/values?metric=ratio&window=2h&bucket=1h", rec)).json()
    assert body["value"] == 25.0 and body["spark"] == [25.0, 25.0]
    assert any("sum(total) AS v FROM ct_reporting.kv_num" in s for s, _ in rec.sql)


@pytest.mark.asyncio
async def test_thresholds_colour_the_value(client, db_session):
    db_session.add_all([measure("fill"), Metric(id="f", display_name="F", formula="fill", unit="%",
                        thresholds={"red": "< 95", "amber": "< 98", "green": ">= 98"})])
    await db_session.commit()
    body = (await _get(client, "/api/v1/values?metric=f&window=2h&bucket=1h",
                       Recorder(totals={"kv_fill": [96.5]}))).json()
    assert body["rag"] == "amber"


@pytest.mark.asyncio
async def test_last_year_comparison(client, db_session):
    db_session.add_all([measure("p"), Metric(id="ly", display_name="LY", formula="p", unit="",
                                             compare_last_year=True)])
    await db_session.commit()
    rec = Recorder(totals={"kv_p": [110, 100, 88]})
    body = (await _get(client, "/api/v1/values?metric=ly&window=2h&bucket=1h", rec)).json()
    assert body["value_ly"] == 88.0 and body["delta_yoy"] == 25.0
    body = (await _get(client, "/api/v1/values?metric=ly&window=2h&bucket=1h&compare=none",
                       Recorder(totals={"kv_p": [1]}))).json()
    assert "value_ly" not in body


@pytest.mark.asyncio
async def test_grouped_resolves_display_name_breakdowns(client, db_session):
    db_session.add_all([measure("g"), Metric(id="gm", display_name="G", formula="g", unit="",
                                             thresholds={"red": "< 20"})])
    await db_session.commit()
    rec = Recorder(groups={"kv_g": [("WH-A", 30), ("WH-B", 50), ("WH-C", 10)]})
    r = await _get(client, "/api/v1/values?metric=gm&window=24h&bucket=1h&group_by=Warehouse", rec)
    body = r.json()
    assert r.status_code == 200, r.text
    assert body["group_by"] == "warehouse_code"
    assert body["groups"]["labels"] == ["WH-B", "WH-A", "WH-C"]
    assert body["groups"]["rag"] == [None, None, "red"]
    assert "SELECT warehouse_code AS g" in rec.sql[-1][0]
    assert "spark" not in body


@pytest.mark.asyncio
async def test_breakdown_not_shared_is_422(client, db_session):
    db_session.add_all([measure("a"), measure("b", group_by=[{"field": "Section"}]),
                        Metric(id="ab", display_name="AB", formula="a + b", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=ab&window=24h&bucket=1h&group_by=Warehouse", Recorder())
    assert r.status_code == 422 and "not offered by measure 'b'" in r.text


@pytest.mark.asyncio
async def test_bucket_finer_than_the_measure_is_422(client, db_session):
    db_session.add_all([measure("daily", detail_level="1d"),
                        Metric(id="d", display_name="D", formula="daily", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=d&window=24h&bucket=1h", Recorder())
    assert r.status_code == 422 and "finer than the measure's detail level 1d" in r.text


@pytest.mark.asyncio
async def test_weekly_bucket(client, db_session):
    db_session.add_all([measure("w", detail_level="1d"), Metric(id="wk", display_name="W", formula="w", unit="")])
    await db_session.commit()
    rec = Recorder(totals={"kv_w": [7]})
    r = await _get(client, "/api/v1/values?metric=wk&window=12w&bucket=1w", rec)
    assert r.status_code == 200, r.text
    assert len(r.json()["spark"]) == 12
    assert any("toStartOfWeek(bucket, 1)" in s and "INTERVAL 1 WEEK" in s for s, _ in rec.sql)


@pytest.mark.asyncio
async def test_measure_without_a_view_is_500(client, db_session):
    db_session.add_all([measure("draft", build_status="draft", built_mode=None),
                        Metric(id="dm", display_name="DM", formula="draft", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=dm&window=2h&bucket=1h", Recorder())
    assert r.status_code == 500 and "no live view" in r.text


@pytest.mark.asyncio
async def test_failed_rebuild_still_serves_the_deployed_view(client, db_session):
    db_session.add_all([measure("e", build_status="error", build_error="boom", built_mode="view"),
                        Metric(id="em", display_name="EM", formula="e", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=em&window=2h&bucket=1h", Recorder(totals={"kv_e": [3]}))
    assert r.status_code == 200 and r.json()["value"] == 3.0


@pytest.mark.asyncio
async def test_errors(client, db_session):
    db_session.add_all([measure("p3"), Metric(id="pc3", display_name="PC", formula="p3", unit=""),
                        measure("weird", type="MEDIAN"), Metric(id="pc4", display_name="W", formula="weird", unit=""),
                        Metric(id="ghost", display_name="G", formula="nobody", unit="")])
    await db_session.commit()

    def boom(sql, params):
        if "kv__status" in sql:
            return []
        raise ConnectionError("clickhouse down")

    assert (await _get(client, "/api/v1/values?metric=pc3&window=24h&bucket=1h", boom)).status_code == 503
    assert (await _get(client, "/api/v1/values?metric=pc4&window=24h&bucket=1h", Recorder())).status_code == 500
    assert (await _get(client, "/api/v1/values?metric=ghost&window=24h&bucket=1h", Recorder())).status_code == 500
    assert (await _get(client, "/api/v1/values?metric=nope&window=24h&bucket=1h", Recorder())).status_code == 404
    assert (await _get(client, "/api/v1/values?metric=pc3&window=banana&bucket=1h", Recorder())).status_code == 422
    assert (await _get(client, "/api/v1/values?metric=pc3&window=24h&bucket=1h&group_by=", Recorder())).status_code == 422
    assert (await _get(client, "/api/v1/values?metric=pc3&window=24h&bucket=1h&compare=x", Recorder())).status_code == 422
