"""/reports: save (learning columns), run with criteria, export, options, visibility."""
from datetime import date, datetime

import pytest

from app.ai.ch_ai import ChResult, get_ch_ai_query
from app.main import app
from app.models.ai_catalog import AiCatalogTable
from app.models.atlas import Board, Card
from app.models.report import Report
from app.reports.seed import SYSTEM_REPORTS, seed_reports

COLS = ("warehouse", "ship_date", "cases")
TYPES = ("String", "Date", "Int32")
ROWS = [("01", date(2026, 10, 6), 12), ("02", date(2026, 10, 7), 3), ("01", date(2026, 10, 8), 5)]


class FakeCh:
    def __init__(self, rows=ROWS, columns=COLS, types=TYPES, options=(("01",), ("02",))):
        self.rows, self.columns, self.types, self.options = rows, columns, types, options
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, sql, params=None):
        self.calls.append((sql, params or {}))
        if sql.startswith("SELECT DISTINCT"):
            return ChResult(("v",), list(self.options), 1, ("String",))
        rows = [] if "LIMIT 0" in sql else self.rows
        return ChResult(self.columns, rows, 3, self.types)


DEF = {
    "id": "shipments", "name": "Shipments", "category": "Outbound",
    "sql": "SELECT warehouse_code AS warehouse, ship_date, case_qty AS cases FROM ct_reporting.dv_x",
    "params": [{"name": "wh", "label": "Warehouse", "type": "select", "column": "warehouse"},
               {"name": "when", "label": "Ship date", "type": "date_range", "column": "ship_date",
                "default": "last_7_days"}],
    "default_sort": {"column": "ship_date", "dir": "desc"},
    "row_limit": 2,
}


@pytest.fixture
async def fake(db_session):
    db_session.add(AiCatalogTable(database="ct_reporting", table_name="dv_x", kind="other"))
    await db_session.commit()
    ch = FakeCh()
    app.dependency_overrides[get_ch_ai_query] = lambda: ch
    yield ch
    app.dependency_overrides.pop(get_ch_ai_query, None)


@pytest.mark.asyncio
async def test_create_learns_columns_and_run_pages(client, fake):
    r = await client.post("/api/v1/reports", json=DEF)
    assert r.status_code == 201, r.text
    body = r.json()
    assert [c["k"] for c in body["columns"]] == ["warehouse", "ship_date", "cases"]
    assert body["columns"][2] == {"k": "cases", "label": "Cases", "format": "integer", "align": "right",
                                  "series": None, "spark_style": None}
    assert body["owner"] == "maya" and body["visibility"] == "shared"
    assert "LIMIT 0" in fake.calls[0][0]

    r = await client.post("/api/v1/reports/shipments/run", json={"params": {"wh": "01"}})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["rows"] == [["01", "2026-10-06", 12], ["02", "2026-10-07", 3]]   # limit 2 of 3
    assert run["has_more"] is True and run["limit"] == 2
    assert set(run["applied"]) == {"wh", "when"}
    sql, params = fake.calls[-1]
    assert "ORDER BY `ship_date` DESC" in sql and "LIMIT 3 OFFSET 0" in sql
    assert params["fc_wh"] == "01" and isinstance(params["fc_when_from"], datetime)


@pytest.mark.asyncio
async def test_a_definition_that_cannot_run_is_refused_at_save(client, fake):
    bad = {**DEF, "id": "bad", "sql": "SELECT * FROM ct_reporting.unknown_view"}
    r = await client.post("/api/v1/reports", json=bad)
    assert r.status_code == 422 and "Unknown table" in r.text
    bad = {**DEF, "id": "bad2", "params": [{"name": "x", "label": "X", "type": "text", "column": "nope"}]}
    r = await client.post("/api/v1/reports", json=bad)
    assert r.status_code == 422 and "does not return" in r.text
    r = await client.post("/api/v1/reports", json={**DEF, "sql": "DROP TABLE ct_reporting.dv_x"})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_bad_criteria_are_422(client, fake):
    await client.post("/api/v1/reports", json=DEF)
    r = await client.post("/api/v1/reports/shipments/run", json={"params": {"when": "fortnight"}})
    assert r.status_code == 422 and "unknown date range" in r.text
    r = await client.post("/api/v1/reports/shipments/run", json={"sort": {"column": "nope"}})
    assert r.status_code == 422 and "cannot sort" in r.text


@pytest.mark.asyncio
async def test_preview_runs_an_unsaved_definition(client, fake):
    payload = {k: v for k, v in DEF.items() if k != "id"}
    r = await client.post("/api/v1/reports/preview", json={"report": payload, "params": {}})
    assert r.status_code == 200, r.text
    assert len(r.json()["rows"]) == 2
    assert (await client.get("/api/v1/reports/shipments")).status_code == 404   # nothing saved


@pytest.mark.asyncio
async def test_export_csv_uses_labels(client, fake):
    await client.post("/api/v1/reports", json=DEF)
    r = await client.post("/api/v1/reports/shipments/export", json={"params": {}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0] == "Warehouse,Ship date,Cases" and len(lines) == 4
    assert "X-Report-Truncated" not in r.headers


@pytest.mark.asyncio
async def test_options_from_the_column(client, fake):
    await client.post("/api/v1/reports", json=DEF)
    r = await client.post("/api/v1/reports/shipments/options/wh", json={"params": {}})
    assert r.status_code == 200 and r.json() == {"values": ["01", "02"]}
    r = await client.post("/api/v1/reports/shipments/options/when", json={"params": {}})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_private_reports_are_hidden_from_others(client, fake, db_session):
    db_session.add(Report(id="theirs", name="Theirs", sql=DEF["sql"], params=[], columns=[],
                          visibility="private", owner="someone_else"))
    await db_session.commit()
    ids = [r["id"] for r in (await client.get("/api/v1/reports")).json()]
    assert "theirs" not in ids
    assert (await client.post("/api/v1/reports/theirs/run", json={})).status_code == 404


@pytest.mark.asyncio
async def test_delete_refuses_while_a_card_shows_it(client, fake, db_session):
    await client.post("/api/v1/reports", json=DEF)
    db_session.add(Board(id="b1", name="B", owner="maya", position=0))
    db_session.add(Card(id="c1", board_id="b1", key="t", type="table", title="Ship list", span=2,
                        position=0, data={}, report_binding={"report_id": "shipments", "params": {}}))
    await db_session.commit()
    r = await client.delete("/api/v1/reports/shipments")
    assert r.status_code == 409 and "Ship list" in r.text
    r = await client.patch("/api/v1/cards/c1", json={"report_binding": None})
    assert r.status_code == 200 and r.json()["report_binding"] is None
    assert (await client.delete("/api/v1/reports/shipments")).status_code == 204


@pytest.mark.asyncio
async def test_card_binding_round_trips_and_duplicates(client, fake, db_session):
    db_session.add(Board(id="b2", name="B", owner="maya", position=0))
    db_session.add(Card(id="c2", board_id="b2", key="t", type="table", title="T", span=2,
                        position=0, data={}))
    await db_session.commit()
    binding = {"report_id": "shipments", "params": {"wh": "02"}, "sort": {"column": "cases", "dir": "desc"}}
    r = await client.patch("/api/v1/cards/c2", json={"report_binding": binding})
    assert r.status_code == 200 and r.json()["report_binding"] == {**binding, "rag_column": None, "only": None}
    dup = (await client.post("/api/v1/cards/c2/duplicate")).json()
    assert dup["report_binding"] == {**binding, "rag_column": None, "only": None}


@pytest.mark.asyncio
async def test_seed_is_idempotent_and_keeps_edits(db_session):
    assert await seed_reports(db_session) == len(SYSTEM_REPORTS)
    r = await db_session.get(Report, "assignments_by_ship_date")
    r.name = "Edited"
    await db_session.commit()
    assert await seed_reports(db_session) == 0
    assert (await db_session.get(Report, "assignments_by_ship_date")).name == "Edited"


def test_seed_definitions_are_valid():
    from app.reports.engine import check_definition
    for spec in SYSTEM_REPORTS:
        check_definition(spec["sql"], spec["params"])


@pytest.mark.asyncio
async def test_board_date_anchors_date_presets(client, fake):
    assert (await client.post("/api/v1/reports", json=DEF)).status_code == 201
    r = await client.post("/api/v1/reports/shipments/run",
                          json={"params": {"when": "last_7_days"}, "as_of": "2026-10-10"})
    assert r.status_code == 200, r.text
    _, params = fake.calls[-1]
    bound = sorted(v for v in params.values() if isinstance(v, date))
    assert bound == [datetime(2026, 10, 4), datetime(2026, 10, 11)]
    assert r.json()["applied"]["when"] == "2026-10-04 to 2026-10-10"
