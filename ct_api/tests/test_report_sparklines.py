"""Sparkline columns in reports: arrays drawn as they are, and series columns with their
own query, run once per page for the page's keys (app/reports/engine.py)."""
import csv
import io
from datetime import date

import pytest

from app.ai.ch_ai import ChResult, get_ch_ai_query
from app.main import app
from app.models.ai_catalog import AiCatalogTable
from app.reports import engine
from app.reports.engine import ReportError

COLS = ("item", "description")
TYPES = ("String", "String")
ROWS = [("A1", "Apples"), ("B2", "Bananas"), (None, "No code")]

SERIES_SQL = ("SELECT item_code AS key, toStartOfWeek(ship_date, 1) AS bucket, sum(qty) AS value "
              "FROM ct_reporting.dv_ship WHERE item_code IN {keys:Array(String)} "
              "AND ship_date >= {from:Date} AND ship_date < {to:Date} GROUP BY key, bucket")
SPARK = {"k": "sales", "label": "Sales, 4 weeks", "format": "spark",
         "series": {"key": "item", "bucket": "week", "points": 4, "sql": SERIES_SQL}}
DEF = {"id": "items", "name": "Items", "sql": "SELECT item_code AS item, description FROM ct_reporting.dv_item",
       "columns": [SPARK]}


class FakeCh:
    """Answers the main query, the series query (and both for no rows when describing)."""

    def __init__(self, series_rows=None, series_error=None):
        self.series_rows = series_rows if series_rows is not None else []
        self.series_error = series_error
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, sql, params=None):
        self.calls.append((sql, params or {}))
        if "AS series" in sql:
            if self.series_error:
                raise RuntimeError(self.series_error)
            rows = [] if "LIMIT 0" in sql else self.series_rows
            return ChResult(("key", "bucket", "value"), rows, 2, ("String", "Date", "Float64"))
        rows = [] if "LIMIT 0" in sql else ROWS
        return ChResult(COLS, rows, 3, TYPES)

    def series_calls(self):
        return [(s, p) for s, p in self.calls if "AS series" in s and "LIMIT 0" not in s]


@pytest.fixture
async def catalogue(db_session):
    for t in ("dv_item", "dv_ship"):
        db_session.add(AiCatalogTable(database="ct_reporting", table_name=t, kind="other"))
    await db_session.commit()
    yield
    app.dependency_overrides.pop(get_ch_ai_query, None)


def use(ch):
    app.dependency_overrides[get_ch_ai_query] = lambda: ch
    return ch


# --------------------------------------------------------------------------- engine

def test_window_ends_with_the_bucket_in_progress():
    # Friday 16 Oct 2026: weeks start on Monday, the last is this week, so far
    start, end, starts = engine.series_window("week", 4, date(2026, 10, 16))
    assert starts == [date(2026, 9, 21), date(2026, 9, 28), date(2026, 10, 5), date(2026, 10, 12)]
    assert (start, end) == (date(2026, 9, 21), date(2026, 10, 19))


def test_month_and_day_windows_cross_year_ends():
    start, end, starts = engine.series_window("month", 3, date(2026, 1, 20))
    assert starts == [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1)]
    assert end == date(2026, 2, 1)
    _, end, _ = engine.series_window("month", 2, date(2026, 12, 5))
    assert end == date(2027, 1, 1)
    start, end, starts = engine.series_window("day", 3, date(2024, 3, 1))
    assert starts == [date(2024, 2, 28), date(2024, 2, 29), date(2024, 3, 1)]


def test_assemble_fills_missing_points_with_zero():
    starts = [date(2026, 10, 5), date(2026, 10, 12)]
    rows = [("A1", date(2026, 10, 12), 7.0), ("A1", date(2026, 9, 1), 99.0), ("B2", date(2026, 10, 5), 2.0)]
    assert engine.assemble_series(rows, starts) == {"A1": [0.0, 7.0], "B2": [2.0, 0.0]}


def test_series_binds_keys_as_an_array_not_text():
    window = engine.series_window("week", 4, date(2026, 10, 16))
    built = engine.build_series(SPARK["series"], ["A1", "x'); DROP"], window, [], {})
    assert "DROP" not in built.sql
    assert built.params == {"keys": ["A1", "x'); DROP"], "from": date(2026, 9, 21), "to": date(2026, 10, 19)}


def test_definition_checks():
    returned = [{"k": "item", "label": "Item", "format": "text"}]
    ok = returned + [SPARK]
    engine.check_definition(DEF["sql"], [], ok)
    bad_key = returned + [{**SPARK, "series": {**SPARK["series"], "key": "nope"}}]
    with pytest.raises(ReportError, match="keyed on 'nope'"):
        engine.check_definition(DEF["sql"], [], bad_key)
    no_keys = returned + [{**SPARK, "series": {**SPARK["series"], "sql": "SELECT 1 AS key, today() AS bucket, 1 AS value"}}]
    with pytest.raises(ReportError, match="keys:Array"):
        engine.check_definition(DEF["sql"], [], no_keys)
    stray = returned + [{**SPARK, "series": {**SPARK["series"], "sql": SERIES_SQL + " AND x = {wh:String}"}}]
    with pytest.raises(ReportError, match="wh"):
        engine.check_definition(DEF["sql"], [], stray)
    with pytest.raises(ReportError, match="cannot filter on a sparkline"):
        engine.check_definition(DEF["sql"], [{"name": "s", "label": "S", "type": "text", "column": "sales"}], ok)


def test_an_array_column_is_a_sparkline():
    cols = engine.infer_columns(("trend",), ("Array(Nullable(Float64))",))
    assert cols[0]["format"] == "spark"
    assert engine.cell([1, None, 2.5]) == [1.0, 0.0, 2.5]


def test_a_sparkline_cannot_be_sorted():
    with pytest.raises(ReportError, match="sparkline"):
        engine.build("SELECT 1", [], {}, columns=[{"k": "trend", "label": "T", "format": "spark"}],
                     sort={"column": "trend", "dir": "asc"}, limit=10)


# --------------------------------------------------------------------------- API

@pytest.mark.asyncio
async def test_a_series_column_survives_saving_and_resaving(client, catalogue):
    use(FakeCh())
    r = await client.post("/api/v1/reports", json=DEF)
    assert r.status_code == 201, r.text
    assert [c["k"] for c in r.json()["columns"]] == ["item", "description", "sales"]
    # re-saving relearns the columns from the query, which never returns `sales`
    body = {k: v for k, v in r.json().items() if k in DEF or k in ("params", "category")}
    body.pop("id")
    r = await client.put("/api/v1/reports/items", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["columns"][-1]["series"]["key"] == "item"


@pytest.mark.asyncio
async def test_run_queries_the_series_once_for_the_page_keys(client, catalogue):
    ch = use(FakeCh(series_rows=[("A1", date(2026, 10, 12), 5.0), ("B2", date(2026, 10, 5), 3.0)]))
    assert (await client.post("/api/v1/reports", json=DEF)).status_code == 201
    r = await client.post("/api/v1/reports/items/run", json={"as_of": "2026-10-16"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(ch.series_calls()) == 1
    _, params = ch.series_calls()[0]
    assert params["keys"] == ["A1", "B2"]
    assert body["series_buckets"]["sales"] == ["2026-09-21", "2026-09-28", "2026-10-05", "2026-10-12"]
    rows = {r_[0]: r_[2] for r_ in body["rows"]}
    assert rows == {"A1": [0.0, 0.0, 0.0, 5.0], "B2": [0.0, 0.0, 3.0, 0.0], None: []}
    assert body["series_errors"] == {}


@pytest.mark.asyncio
async def test_a_failing_series_leaves_the_report_working(client, catalogue):
    use(FakeCh())
    assert (await client.post("/api/v1/reports", json=DEF)).status_code == 201
    use(FakeCh(series_error="Unknown column qty"))
    r = await client.post("/api/v1/reports/items/run", json={})
    assert r.status_code == 200, r.text
    assert "Unknown column qty" in r.json()["series_errors"]["sales"]
    assert [row[2] for row in r.json()["rows"]] == [None, None, None]


@pytest.mark.asyncio
async def test_a_bad_series_query_fails_the_save(client, catalogue):
    use(FakeCh(series_error="Unknown table"))
    r = await client.post("/api/v1/reports", json=DEF)
    assert r.status_code == 422 and "Sparkline column 'Sales, 4 weeks'" in r.text
    hidden = {**DEF, "columns": [{**SPARK, "series": {**SPARK["series"],
              "sql": SERIES_SQL.replace("dv_ship", "secret")}}]}
    use(FakeCh())
    r = await client.post("/api/v1/reports", json=hidden)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_csv_writes_the_points_with_their_dates(client, catalogue):
    use(FakeCh(series_rows=[("A1", date(2026, 10, 12), 5.0), ("A1", date(2026, 9, 21), 1.5)]))
    assert (await client.post("/api/v1/reports", json=DEF)).status_code == 201
    r = await client.post("/api/v1/reports/items/export", json={"as_of": "2026-10-16"})
    assert r.status_code == 200, r.text
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][2] == "Sales, 4 weeks (2026-09-21 … 2026-10-12)"
    assert rows[1][2] == "1.5 0 0 5"


@pytest.mark.asyncio
async def test_schema_limits(client, catalogue):
    use(FakeCh())
    many = {**DEF, "columns": [{**SPARK, "k": f"s{i}"} for i in range(4)]}
    assert (await client.post("/api/v1/reports", json=many)).status_code == 422
    not_spark = {**DEF, "columns": [{**SPARK, "format": "text"}]}
    assert (await client.post("/api/v1/reports", json=not_spark)).status_code == 422


@pytest.mark.asyncio
async def test_a_seeded_report_learns_its_columns_and_keeps_its_sparkline(client, db_session, catalogue):
    from app.models.report import Report
    db_session.add(Report(id="seeded", name="Seeded", sql=DEF["sql"], params=[], columns=[SPARK],
                          visibility="system", row_limit=100))
    await db_session.commit()
    use(FakeCh(series_rows=[("A1", date(2026, 10, 12), 2.0)]))
    r = await client.post("/api/v1/reports/seeded/run", json={"as_of": "2026-10-16"})
    assert r.status_code == 200, r.text
    assert [c["k"] for c in r.json()["columns"]] == ["item", "description", "sales"]
    assert r.json()["rows"][0][2] == [0.0, 0.0, 0.0, 2.0]


def test_the_pilot_seed_is_a_valid_definition():
    from app.reports.seed import SYSTEM_REPORTS
    from app.schemas.report import ReportCreate
    spec = next(r for r in SYSTEM_REPORTS if r["id"] == "item_sales_trend")
    ReportCreate(**spec)
    returned = [{"k": k, "label": k, "format": "text"} for k in
                ("item_key", "warehouse", "owner", "item", "description", "status")]
    engine.check_definition(spec["sql"], spec["params"], returned + spec["columns"])
