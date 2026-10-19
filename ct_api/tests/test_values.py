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


@pytest.fixture(autouse=True)
async def _tenant(db_session):
    # /values reads as the current user, who must be in a tenant (tenancy phase 3)
    from app.tenancy import seed_tenants
    await seed_tenants(db_session)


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
    # every read is limited to the reader's tenant, bound rather than written into the SQL
    assert all("tenant_id = {tenant:UInt16}" in s for s in reads)
    assert all(p["tenant"] == 1 for s, p in rec.sql if "kv__status" not in s)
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


class SplitRecorder:
    """For filtered and per-group requests: answers each query shape explicitly."""

    def __init__(self, groups=(), filled=(), cells=(), dims=()):
        self.groups, self.filled, self.cells, self.dims = list(groups), list(filled), list(cells), list(dims)
        self.sql: list[tuple[str, dict]] = []

    def __call__(self, sql, params):
        self.sql.append((sql, params))
        if "kv__status" in sql:
            return []
        if "SELECT DISTINCT" in sql:
            return self.dims
        if "max(bucket)" in sql:
            return [(datetime(2026, 10, 3, 9),)]
        if "GROUP BY g, b" in sql:
            return self.cells
        if "GROUP BY g" in sql:
            return self.groups
        if "WITH FILL" in sql:
            return self.filled
        return [(5,)]


@pytest.mark.asyncio
async def test_filters_narrow_every_query(client, db_session):
    db_session.add_all([measure("fp", group_by=[{"field": "Warehouse", "as": "warehouse_code"},
                                                 {"field": "Section", "as": "section_code"}]),
                        Metric(id="fpm", display_name="FP", formula="fp", unit="")])
    await db_session.commit()
    rec = SplitRecorder()
    r = await _get(client, "/api/v1/values?metric=fpm&window=2h&bucket=1h"
                           "&filter=warehouse:01&filter=Section:03", rec)
    assert r.status_code == 200, r.text
    assert r.json()["filters"] == {"warehouse_code": "01", "section_code": "03"}
    reads = [(s, p) for s, p in rec.sql if "kv__status" not in s]
    assert reads and all("toString(warehouse_code) = {f0:String}" in s
                         and "toString(section_code) = {f1:String}" in s for s, _ in reads)
    assert all(p["f0"] == "01" and p["f1"] == "03" for _, p in reads)


@pytest.mark.asyncio
async def test_bad_filters_are_422(client, db_session):
    db_session.add_all([measure("bf"), Metric(id="bfm", display_name="BF", formula="bf", unit="")])
    await db_session.commit()
    base = "/api/v1/values?metric=bfm&window=2h&bucket=1h"
    r = await _get(client, base + "&filter=warehouse", SplitRecorder())
    assert r.status_code == 422 and "breakdown:value" in r.text
    r = await _get(client, base + "&filter=aisle:7", SplitRecorder())
    assert r.status_code == 422 and "not offered by measure 'bf'" in r.text
    r = await _get(client, base + "&filter=warehouse:1&filter=Warehouse:2", SplitRecorder())
    assert r.status_code == 422 and "only once" in r.text
    r = await _get(client, base + "&group_series=true", SplitRecorder())
    assert r.status_code == 422 and "group_series needs group_by" in r.text


@pytest.mark.asyncio
async def test_group_series_one_line_per_group(client, db_session):
    db_session.add_all([measure("gs", type="SUM"), measure("gd", type="SUM"),
                        Metric(id="gsm", display_name="GS", formula="gs / gd", unit="")])
    await db_session.commit()
    b1, b2 = datetime(2026, 10, 3, 8), datetime(2026, 10, 3, 9)
    rec = SplitRecorder(groups=[("01", 30), ("02", 10)],
                        filled=[(b1, 0), (b2, 0)],
                        cells=[("01", b1, 20), ("01", b2, 10), ("02", b2, 10)])
    r = await _get(client, "/api/v1/values?metric=gsm&window=2h&bucket=1h"
                           "&group_by=warehouse&group_series=true", rec)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["group_by"] == "warehouse_code"
    assert body["bucket_labels"] == ["2026-10-03T08:00:00", "2026-10-03T09:00:00"]
    # gs / gd with both measures answering the same cells: 1.0 where there is data
    assert [s["name"] for s in body["series"]] == ["01", "02"]
    assert body["series"][0]["values"] == [1.0, 1.0]
    assert body["series"][1]["values"] == [0.0, 1.0]       # 0 / 0 in the empty bucket
    split = [p for s, p in rec.sql if "GROUP BY g, b" in s]
    assert split and all(p["groups"] == ["01", "02"] for p in split)
    assert "groups" not in body and "spark" not in body


@pytest.mark.asyncio
async def test_dimension_values(client, db_session):
    db_session.add_all([measure("dv"), Metric(id="dvm", display_name="DV", formula="dv", unit="")])
    await db_session.commit()
    rec = SplitRecorder(dims=[("02",), ("01",), ("",)])
    r = await _get(client, "/api/v1/values/dimensions?metric=dvm&breakdown=warehouse", rec)
    assert r.status_code == 200, r.text
    assert r.json() == {"metric": "dvm", "breakdown": "warehouse", "column": "warehouse_code",
                        "values": ["01", "02"]}


@pytest.mark.asyncio
async def test_postgres_connection_is_released_before_clickhouse(client, db_session):
    """A card waiting on ClickHouse must not hold a pooled Postgres connection: while
    ClickHouse restarted, a board's worth of waiting cards drained the pool and every
    endpoint stalled."""
    db_session.add_all([measure("rel"), Metric(id="relm", display_name="R", formula="rel", unit="")])
    await db_session.commit()
    held = []

    class Watching(Recorder):
        def __call__(self, sql, params):
            held.append(db_session.in_transaction())
            return super().__call__(sql, params)

    for url in ("/api/v1/values?metric=relm&window=3h&bucket=1h",
                "/api/v1/values/dimensions?metric=relm&breakdown=warehouse"):
        held.clear()
        r = await _get(client, url, Watching(totals={"kv_rel": [1]}))
        assert r.status_code == 200, r.text
        assert held and not any(held), url


@pytest.mark.asyncio
async def test_same_weekday_baseline_averages_four_shifted_weeks(client, db_session):
    db_session.add_all([measure("p"), Metric(id="bm", display_name="B", formula="p", unit="")])
    await db_session.commit()
    # totals in query order: the window, the previous window, then weeks 1..4 back
    rec = Recorder(totals={"kv_p": [100, 90, 80, 70, 60, 50]},
                   series={"kv_p": [("b1", 10, 1), ("b2", 20, 1)]})
    body = (await _get(client, "/api/v1/values?metric=bm&window=2h&bucket=1h&compare=same_weekday_4w",
                       rec)).json()
    assert body["baseline"] == 65.0 and body["baseline_weeks"] == 4
    assert body["baseline_series"] == [10.0, 20.0]
    assert body["delta_baseline"] == 53.8
    r = await _get(client, "/api/v1/values?metric=bm&window=2h&bucket=1h&compare=same_weekday_4w"
                           "&group_by=Warehouse", Recorder())
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_a_baseline_week_without_data_is_left_out(client, db_session):
    db_session.add_all([measure("p"), Metric(id="bm2", display_name="B", formula="p", unit="")])
    await db_session.commit()
    rec = Recorder(totals={"kv_p": [100, 90, 0]}, series={"kv_p": [("b1", 0, 0), ("b2", 0, 0)]})
    body = (await _get(client, "/api/v1/values?metric=bm2&window=2h&bucket=1h&compare=same_weekday_4w",
                       rec)).json()
    assert body["baseline"] is None and body["baseline_weeks"] == 0


# ------------------------------------------------------------------ KPI value card

THR = {"red": "< 80", "amber": "< 95", "green": ">= 95"}


@pytest.mark.asyncio
@pytest.mark.parametrize("value,target,rag", [(670, 1000, "red"), (840, 1000, "amber"), (980, 1000, "green"),
                                              (10050, 15000, "red"), (12600, 15000, "amber")])
async def test_percent_of_target_rag_works_for_any_plan_size(client, db_session, value, target, rag):
    db_session.add_all([measure("act"), Metric(id="pr", display_name="P", formula="act", unit="", thresholds=THR)])
    await db_session.commit()
    body = (await _get(client, f"/api/v1/values?metric=pr&window=2h&bucket=1h&target=value:{target}"
                               f"&rag_basis=percent_of_target", Recorder(totals={"kv_act": [value]}))).json()
    assert body["rag"] == rag
    assert body["pct_of_target"] == round(value / target * 100, 1)


@pytest.mark.asyncio
async def test_percent_rag_without_a_target_is_none(client, db_session):
    db_session.add_all([measure("act"), Metric(id="pr0", display_name="P", formula="act", unit="", thresholds=THR)])
    await db_session.commit()
    body = (await _get(client, "/api/v1/values?metric=pr0&window=2h&bucket=1h&target=value:0"
                               "&rag_basis=percent_of_target", Recorder(totals={"kv_act": [5]}))).json()
    assert body["rag"] is None


async def _plan_case(db_session, monkeypatch, hour, shift=True, plan_type="SUM"):
    from datetime import date as _date, datetime as _dt
    import app.metrics.service as svc
    from app.models.parameter import Parameter
    monkeypatch.setattr(svc, "local_now", lambda tz: _dt(2026, 10, 15, hour, 0))
    db_session.add_all([
        measure("act", detail_level="1d"), measure("plan", type=plan_type, detail_level="1d"),
        Metric(id="released", display_name="Released", formula="act", unit="", thresholds=THR),
        Metric(id="plan_m", display_name="Plan", formula="plan", unit="")])
    if shift:
        db_session.add_all([
            Parameter(tenant_id=1, key="shift_start", value="06:00", effective_from=_date(2026, 9, 1)),
            Parameter(tenant_id=1, key="shift_end", value="22:00", effective_from=_date(2026, 9, 1))])
    await db_session.commit()


@pytest.mark.asyncio
async def test_the_plan_is_cut_to_the_elapsed_shift(client, db_session, monkeypatch):
    # Acceptance 4: 09:00, plan 1,500 over 06:00-22:00 -> 281.25 due; 300 released is green.
    await _plan_case(db_session, monkeypatch, 9)
    rec = Recorder(totals={"kv_act": [300], "kv_plan": [1500]}, series={"kv_plan": [("d", 1500, 1)]})
    body = (await _get(client, "/api/v1/values?metric=released&window=1d&bucket=1d&target=metric:plan_m"
                               "&elapsed_target=true&rag_basis=percent_of_target", rec)).json()
    assert body["target"] == 281.25 and body["target_full"] == 1500.0
    assert body["elapsed_share"] == 0.1875
    assert body["rag"] == "green" and body["pct_of_target"] == 106.7


@pytest.mark.asyncio
async def test_a_past_day_is_judged_against_the_whole_plan(client, db_session, monkeypatch):
    await _plan_case(db_session, monkeypatch, 9)
    rec = Recorder(totals={"kv_act": [300], "kv_plan": [1500]}, series={"kv_plan": [("d", 1500, 1)]})
    body = (await _get(client, "/api/v1/values?metric=released&window=1d&bucket=1d&target=metric:plan_m"
                               "&elapsed_target=true&as_of=2026-10-14", rec)).json()
    assert body["target"] == 1500.0 and body["elapsed_share"] == 1.0


@pytest.mark.asyncio
async def test_without_a_shift_the_plan_spreads_over_the_clock_day(client, db_session, monkeypatch):
    await _plan_case(db_session, monkeypatch, 12, shift=False)
    rec = Recorder(totals={"kv_act": [300], "kv_plan": [1500]}, series={"kv_plan": [("d", 1500, 1)]})
    body = (await _get(client, "/api/v1/values?metric=released&window=1d&bucket=1d&target=metric:plan_m"
                               "&elapsed_target=true", rec)).json()
    assert body["target"] == 750.0 and "No shift set" in body["target_note"]


@pytest.mark.asyncio
async def test_a_ratio_target_is_not_cut(client, db_session, monkeypatch):
    await _plan_case(db_session, monkeypatch, 9, plan_type="AVG")
    rec = Recorder(totals={"kv_act": [300], "kv_plan": [1500]}, series={"kv_plan": [("d", 1500, 1)]})
    body = (await _get(client, "/api/v1/values?metric=released&window=1d&bucket=1d&target=metric:plan_m"
                               "&elapsed_target=true", rec)).json()
    assert body["target"] == 1500.0 and "not a sum" in body["target_note"]


@pytest.mark.asyncio
async def test_a_trend_card_is_unchanged(client, db_session, monkeypatch):
    await _plan_case(db_session, monkeypatch, 9)
    rec = Recorder(totals={"kv_act": [300], "kv_plan": [1500]}, series={"kv_plan": [("d", 1500, 1)]})
    body = (await _get(client, "/api/v1/values?metric=released&window=1d&bucket=1d&target=metric:plan_m", rec)).json()
    assert body["target"] == 1500.0 and "elapsed_share" not in body and "pct_of_target" not in body


def test_a_value_binding_needs_a_target():
    from pydantic import ValidationError
    from app.schemas.atlas import MetricBinding
    with pytest.raises(ValidationError):
        MetricBinding(metric_id="m", window="1d", bucket="1d", variant="value")
    MetricBinding(metric_id="m", window="1d", bucket="1d", variant="value", target={"kind": "value", "value": 5})


def test_a_query_kpi_passes_the_value_variant_through():
    from app.atlas.query_shapes import shape_result
    out = shape_result("kpi", ["released", "plan", "rag"], [{"released": 1260, "plan": 1500, "rag": "amber"}],
                       {"values": ["released"], "target": "plan", "rag": "rag", "variant": "value"}, None)
    assert out["variant"] == "value" and out["show"] == "percent"
    assert out["target"] == 1500 and out["rag"] == "amber" and out["spark"] == []
