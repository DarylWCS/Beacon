"""Chart types, Phase 2: has_data for heatmaps, stacked bars with "Other", exception
tables on query and report cards (docs/superpowers/plans/2026-10-16-beacon-chart-types.md)."""
from datetime import datetime

import pytest

from app.ai.ch_ai import ChResult, get_ch_ai_query
from app.atlas.query_shapes import ShapeError, shape_result
from app.main import app
from app.metrics.window import to_has_data
from app.models.ai_catalog import AiCatalogTable
from app.models.metric import Metric
from app.reports import engine
from tests.test_values import Recorder, SplitRecorder, _get, measure, _tenant  # noqa: F401 -- fixture

T = [datetime(2026, 10, 3, h) for h in (8, 9, 10)]


# --------------------------------------------------------------------------- has_data

def test_has_data_tells_a_gap_from_a_zero():
    assert to_has_data([(T[0], 0.0, 0), (T[1], 0.0, 3), (T[2], 5.0, 1)], 4) == [False, False, True, True]
    assert to_has_data([(T[0], 1.0)], 1) == [True]            # an older row shape: data


@pytest.mark.asyncio
async def test_values_return_has_data_beside_spark(client, db_session):
    db_session.add_all([measure("picks"), Metric(id="pm", display_name="P", formula="picks", unit="")])
    await db_session.commit()
    rec = Recorder(totals={"kv_picks": [5]},
                   series={"kv_picks": [(T[0], 0.0, 0), (T[1], 0.0, 2), (T[2], 5.0, 1)]})
    body = (await _get(client, "/api/v1/values?metric=pm&window=3h&bucket=1h", rec)).json()
    assert body["spark"] == [0.0, 0.0, 5.0]
    assert body["has_data"] == [False, True, True]
    series_sql = [s for s, _ in rec.sql if "WITH FILL" in s]
    assert series_sql and all("count() AS r" in s for s in series_sql)


# --------------------------------------------------------------------------- stacked

def _stack_rec(totals_by_bucket):
    groups = [(f"0{i}", 100 - i * 10) for i in range(1, 8)]           # 7 warehouses
    top5 = [g for g, _ in groups[:5]]
    cells = [(g, T[0], 10.0) for g in top5]
    return SplitRecorder(groups=groups, filled=[(T[0], totals_by_bucket, 9)], cells=cells), top5


@pytest.mark.asyncio
async def test_stack_is_the_top_five_and_other(client, db_session):
    db_session.add_all([measure("picks", type="SUM"), Metric(id="pm", display_name="P", formula="picks", unit="")])
    await db_session.commit()
    rec, top5 = _stack_rec(80.0)
    r = await _get(client, "/api/v1/values?metric=pm&window=1h&bucket=1h&group_by=warehouse&stack=true", rec)
    assert r.status_code == 200, r.text
    series = r.json()["series"]
    assert [s["name"] for s in series] == top5 + ["Other"]
    assert series[-1]["values"] == [30.0]                    # 80 total - 5 x 10 named
    assert series[-1]["other"] is True


@pytest.mark.asyncio
async def test_no_other_when_the_named_groups_are_everything(client, db_session):
    db_session.add_all([measure("picks"), Metric(id="pm", display_name="P", formula="picks", unit="")])
    await db_session.commit()
    rec, top5 = _stack_rec(50.0)
    series = (await _get(client, "/api/v1/values?metric=pm&window=1h&bucket=1h&group_by=warehouse&stack=true",
                         rec)).json()["series"]
    assert [s["name"] for s in series] == top5


@pytest.mark.asyncio
async def test_a_ratio_cannot_be_stacked(client, db_session):
    db_session.add_all([measure("a"), measure("b"), Metric(id="rm", display_name="Rate", formula="a / b", unit="")])
    await db_session.commit()
    r = await _get(client, "/api/v1/values?metric=rm&window=1h&bucket=1h&group_by=warehouse&stack=true", SplitRecorder())
    assert r.status_code == 422 and "cannot be stacked" in r.text
    r = await _get(client, "/api/v1/values?metric=rm&window=1h&bucket=1h&stack=true", SplitRecorder())
    assert r.status_code == 422 and "group_by" in r.text


# --------------------------------------------------------------------------- card checks

@pytest.mark.asyncio
async def test_card_types_refuse_bindings_they_cannot_draw(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    cid = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "blank_kpi"})).json()["id"]
    hourly = {"metric_id": "m", "window": "7d", "bucket": "1h"}
    r = await client.patch(f"/api/v1/cards/{cid}", json={"type": "heatmap", "metric_binding": {**hourly, "group_by": "warehouse"}})
    assert r.status_code == 422 and "cannot be grouped" in r.text
    r = await client.patch(f"/api/v1/cards/{cid}", json={"type": "heatmap", "metric_binding": {**hourly, "bucket": "1d"}})
    assert r.status_code == 422 and "hourly" in r.text
    r = await client.patch(f"/api/v1/cards/{cid}", json={"type": "heatmap", "metric_binding": hourly})
    assert r.status_code == 200, r.text
    r = await client.patch(f"/api/v1/cards/{cid}", json={"type": "stacked_bar", "metric_binding": hourly})
    assert r.status_code == 422 and "group_by" in r.text


# --------------------------------------------------------------------------- query shapes

def test_heatmap_pivots_rows_by_columns_with_gaps_as_null():
    rows = [{"hour": "06:00", "day": "Mon", "picks": 5}, {"hour": "06:00", "day": "Tue", "picks": 7},
            {"hour": "07:00", "day": "Tue", "picks": 9}]
    out = shape_result("heatmap", ["hour", "day", "picks"], rows, {"label": "hour", "column": "day"})
    assert out["rows"] == ["06:00", "07:00"] and out["cols"] == ["Mon", "Tue"]
    assert out["values"] == [[5.0, 7.0], [None, 9.0]]
    with pytest.raises(ShapeError, match="shape.column"):
        shape_result("heatmap", ["hour", "day", "picks"], rows, {"label": "hour"})


def test_stacked_bar_folds_columns_past_five_into_other():
    cols = ["day"] + [f"c{i}" for i in range(8)]
    rows = [{"day": "Mon", **{f"c{i}": i + 1 for i in range(8)}}]
    out = shape_result("stacked_bar", cols, rows, {})
    assert [s["name"] for s in out["series"]] == ["c0", "c1", "c2", "c3", "c4", "Other"]
    assert out["series"][-1]["values"] == [6.0 + 7.0 + 8.0]


def test_exception_table_breached_only_red_first_and_counted():
    rows = [{"id": 1, "status": "Green"}, {"id": 2, "status": "amber"}, {"id": 3, "status": "red"},
            {"id": 4, "status": None}]
    shape = {"rag": "status"}
    out = shape_result("table", ["id", "status"], rows, shape, only="breached")
    assert [r["id"] for r in out["rows"]] == ["3", "2"] and out["hiddenCount"] == 2
    assert next(c for c in out["cols"] if c["k"] == "status")["type"] == "rag"
    every = shape_result("table", ["id", "status"], rows, shape)
    assert [r["id"] for r in every["rows"]] == ["3", "2", "1", "4"] and "hiddenCount" not in every


@pytest.mark.asyncio
async def test_card_query_toggle_shows_every_row_without_saving(client, db_session, monkeypatch):
    from app.ai import ch_ai
    from app.models.atlas import Board, Card
    db_session.add(AiCatalogTable(database="ct_master", table_name="v_x", kind="other"))
    db_session.add(Board(id="b1", name="B", owner="maya"))
    db_session.add(Card(id="q1", board_id="b1", key="ai_query", type="table", title="T", span=2, position=0, data={},
                        query_binding={"sql": "SELECT id, status FROM ct_master.v_x", "columns": [],
                                       "shape": {"rag": "status"}, "only": "breached"}))
    await db_session.commit()
    monkeypatch.setattr(ch_ai, "ch_ai_query", lambda sql, params=None: ChResult(
        ("id", "status"), [(1, "green"), (2, "red")], 1, ("Int32", "String")))
    r = await client.get("/api/v1/cards/q1/query")
    assert r.status_code == 200, r.text
    assert len(r.json()["rows"]) == 1 and r.json()["hiddenCount"] == 1
    r = await client.get("/api/v1/cards/q1/query?only=all")
    assert len(r.json()["rows"]) == 2
    card = (await client.get("/api/v1/boards")).json()[0]["cards"][0]
    assert card["query_binding"]["only"] == "breached"


# --------------------------------------------------------------------------- report cards

def test_report_engine_breached_filter_rag_order_and_hidden_count():
    cols = [{"k": "id", "label": "Id"}, {"k": "status", "label": "Status"}]
    b = engine.build("SELECT 1", [], {}, columns=cols, sort=None, limit=10, rag_column="status",
                     only="breached", rag_first=True)
    assert "IN ('red', 'amber')" in b.sql and "ORDER BY multiIf(" in b.sql
    c = engine.build("SELECT 1", [], {}, columns=cols, sort=None, limit=0, rag_column="status", count_hidden=True)
    assert c.sql.startswith("SELECT count()") and "NOT IN ('red', 'amber')" in c.sql and "LIMIT" not in c.sql
    with pytest.raises(engine.ReportError, match="RAG column"):
        engine.build("SELECT 1", [], {}, columns=cols, sort=None, limit=1, rag_column="nope")


class ReportCh:
    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, sql, params=None):
        self.calls.append(sql)
        if sql.startswith("SELECT count()"):
            return ChResult(("c",), [(188,)], 1, ("UInt64",))
        rows = [] if "LIMIT 0" in sql else [(3, "red"), (2, "amber")]
        return ChResult(("id", "status"), rows, 1, ("Int32", "String"))


@pytest.mark.asyncio
async def test_report_run_breached_only_reports_the_hidden_count(client, db_session):
    db_session.add(AiCatalogTable(database="ct_reporting", table_name="dv_x", kind="other"))
    await db_session.commit()
    ch = ReportCh()
    app.dependency_overrides[get_ch_ai_query] = lambda: ch
    try:
        r = await client.post("/api/v1/reports", json={"id": "late", "name": "Late",
                                                        "sql": "SELECT id, status FROM ct_reporting.dv_x"})
        assert r.status_code == 201, r.text
        r = await client.post("/api/v1/reports/late/run", json={"rag_column": "status", "only": "breached"})
        assert r.status_code == 200, r.text
        assert r.json()["hidden_count"] == 188 and len(r.json()["rows"]) == 2
        r = await client.post("/api/v1/reports/late/run", json={"rag_column": "status", "only": "all"})
        assert r.json()["hidden_count"] is None
    finally:
        app.dependency_overrides.pop(get_ch_ai_query, None)


@pytest.mark.asyncio
async def test_report_binding_breached_needs_a_rag_column(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    cid = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "blank_report"})).json()["id"]
    r = await client.patch(f"/api/v1/cards/{cid}", json={"report_binding": {"report_id": "late", "only": "breached"}})
    assert r.status_code == 422
    r = await client.patch(f"/api/v1/cards/{cid}", json={"report_binding": {"report_id": "late", "only": "breached",
                                                                            "rag_column": "status"}})
    assert r.status_code == 200, r.text
