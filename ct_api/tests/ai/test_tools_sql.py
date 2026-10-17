"""SQL tools and the live table card.

Two things carry the risk here: the retry budget, because an unbounded correction loop
burns a turn and money, and the guard being applied on read as well as write, because a
stored query outlives the catalogue state it was validated against.
"""
import pytest
from sqlalchemy import select

from app.ai.ch_ai import ChResult
from app.ai.tools import ToolContext
from app.ai.tools.sql import create_table_card, run_sql
from app.models.ai_catalog import AiCatalogTable
from app.models.atlas import Board, Card

SQL_OK = "SELECT task_status, count() AS n FROM ct_master.v_scwt_task GROUP BY 1"


def fake_ch(rows=None, columns=("task_status", "n"), error=None):
    def run(sql, params=None):
        if error:
            raise RuntimeError(error)
        return ChResult(columns=tuple(columns),
                        rows=list(rows if rows is not None else [("C", 220353), ("R", 1140)]),
                        elapsed_ms=7)
    return run


@pytest.fixture
async def seeded(db_session):
    db_session.add(AiCatalogTable(database="ct_master", table_name="v_scwt_task",
                                  kind="master_view", search_text="v scwt task"))
    db_session.add(AiCatalogTable(database="ct_master", table_name="scwt_task_raw",
                                  kind="master_raw", search_text="scwt task raw"))
    db_session.add(AiCatalogTable(database="ct_events", table_name="events",
                                  kind="other", hidden=True, search_text="events"))
    db_session.add(Board(id="b1", name="Ops", owner="maya"))
    await db_session.commit()
    return db_session


def ctx_for(db, ch=None, **kw):
    return ToolContext(db=db, ch_ai=ch or fake_ch(), owner="maya", board_id="b1", **kw)


# ------------------------------------------------------------------ run_sql

@pytest.mark.asyncio
async def test_run_sql_returns_rows_as_dicts(seeded):
    out = await run_sql(ctx_for(seeded), sql=SQL_OK, purpose="tasks by status")
    assert out["row_count"] == 2
    assert out["rows"][0] == {"task_status": "C", "n": "220353"}
    assert out["columns"] == ["task_status", "n"]


@pytest.mark.asyncio
async def test_run_sql_applies_the_row_limit_to_the_statement(seeded):
    out = await run_sql(ctx_for(seeded), sql=SQL_OK, purpose="p")
    assert out["sql"].rstrip().endswith("LIMIT 200")


@pytest.mark.asyncio
async def test_run_sql_refuses_a_write(seeded):
    out = await run_sql(ctx_for(seeded), sql="DROP TABLE ct_master.v_scwt_task", purpose="p")
    assert "error" in out and "read-only" in out["error"]


@pytest.mark.asyncio
async def test_run_sql_refuses_a_hidden_table(seeded):
    out = await run_sql(ctx_for(seeded), sql="SELECT * FROM ct_events.events", purpose="p")
    assert "Unknown table" in out["error"]


@pytest.mark.asyncio
async def test_clickhouse_error_comes_back_readable_not_raised(seeded):
    """The server's message names the bad column; it is the best correction signal."""
    ch = fake_ch(error="Unknown identifier: task_statuz")
    out = await run_sql(ctx_for(seeded, ch), sql=SQL_OK, purpose="p")
    assert "task_statuz" in out["error"]
    assert "describe_table" in out["hint"]


@pytest.mark.asyncio
async def test_failed_queries_consume_the_retry_budget(seeded):
    ctx = ctx_for(seeded, fake_ch(error="boom"), max_sql_retries=2)
    await run_sql(ctx, sql=SQL_OK, purpose="p")
    await run_sql(ctx, sql=SQL_OK, purpose="p")
    out = await run_sql(ctx, sql=SQL_OK, purpose="p")
    assert "Already tried" in out["error"]
    assert ctx.sql_retries == 2


@pytest.mark.asyncio
async def test_a_rejected_query_also_consumes_the_budget(seeded):
    """A guard rejection is a failed attempt too, or the model loops on bad SQL."""
    ctx = ctx_for(seeded, max_sql_retries=1)
    await run_sql(ctx, sql="DELETE FROM ct_master.v_scwt_task", purpose="p")
    assert ctx.sql_retries == 1


@pytest.mark.asyncio
async def test_successful_queries_do_not_consume_the_budget(seeded):
    ctx = ctx_for(seeded)
    for _ in range(5):
        await run_sql(ctx, sql=SQL_OK, purpose="p")
    assert ctx.sql_retries == 0


@pytest.mark.asyncio
async def test_a_long_cell_is_truncated(seeded):
    ch = fake_ch(rows=[("x" * 500, 1)])
    out = await run_sql(ctx_for(seeded, ch), sql=SQL_OK, purpose="p")
    assert len(out["rows"][0]["task_status"]) < 260


@pytest.mark.asyncio
async def test_hitting_the_limit_is_reported_as_truncated(seeded):
    ch = fake_ch(rows=[("C", i) for i in range(200)])
    out = await run_sql(ctx_for(seeded, ch), sql=SQL_OK, purpose="p")
    assert out["truncated"] is True


@pytest.mark.asyncio
async def test_null_cells_become_empty_strings(seeded):
    ch = fake_ch(rows=[(None, 3)])
    out = await run_sql(ctx_for(seeded, ch), sql=SQL_OK, purpose="p")
    assert out["rows"][0]["task_status"] == ""


# ------------------------------------------------------------------ create_table_card

@pytest.mark.asyncio
async def test_create_table_card_persists_the_binding_and_seeds_data(seeded):
    cols = [{"k": "task_status", "label": "Status"},
            {"k": "n", "label": "Tasks", "align": "right", "mono": True}]
    out = await create_table_card(ctx_for(seeded), board_id="b1", title="Tasks by status",
                                  sql=SQL_OK, columns=cols)
    assert out["created"] == "card"
    card = (await seeded.execute(select(Card))).scalar_one()
    assert card.type == "table"
    assert card.query_binding["refresh_s"] == 300
    assert card.query_binding["sql"].rstrip().endswith("LIMIT 200")
    # seeded so the card renders immediately rather than waiting for its first refresh
    assert card.data["rows"][0]["task_status"] == "C"


@pytest.mark.asyncio
async def test_declared_columns_must_exist_in_the_result(seeded):
    out = await create_table_card(ctx_for(seeded), board_id="b1", title="T", sql=SQL_OK,
                                  columns=[{"k": "nope", "label": "Nope"}])
    assert "not in the result" in out["error"]
    assert "task_status" in out["error"]


@pytest.mark.asyncio
async def test_no_card_is_created_when_the_query_fails(seeded):
    ch = fake_ch(error="syntax error")
    out = await create_table_card(ctx_for(seeded, ch), board_id="b1", title="T", sql=SQL_OK,
                                  columns=[{"k": "task_status", "label": "S"}])
    assert "no card was created" in out["error"]
    assert (await seeded.execute(select(Card))).scalars().all() == []


@pytest.mark.asyncio
async def test_an_empty_result_still_makes_a_card_but_says_so(seeded):
    out = await create_table_card(ctx_for(seeded, fake_ch(rows=[])), board_id="b1",
                                  title="T", sql=SQL_OK,
                                  columns=[{"k": "task_status", "label": "S"}])
    assert out["created"] == "card"
    assert "no rows" in out["note"]


@pytest.mark.asyncio
async def test_create_table_card_rejects_a_bad_board_and_empty_columns(seeded):
    assert "Unknown board" in (await create_table_card(
        ctx_for(seeded), board_id="nope", title="T", sql=SQL_OK,
        columns=[{"k": "task_status", "label": "S"}]))["error"]
    assert "cannot be empty" in (await create_table_card(
        ctx_for(seeded), board_id="b1", title="T", sql=SQL_OK, columns=[]))["error"]


@pytest.mark.asyncio
async def test_create_table_card_refuses_unsafe_sql(seeded):
    out = await create_table_card(ctx_for(seeded), board_id="b1", title="T",
                                  sql="SELECT * FROM system.query_log",
                                  columns=[{"k": "a", "label": "A"}])
    assert "error" in out
    assert (await seeded.execute(select(Card))).scalars().all() == []


# ------------------------------------------------------------------ the endpoint

@pytest.mark.asyncio
async def test_card_query_endpoint_returns_table_data(client, seeded, monkeypatch):
    import app.ai.ch_ai as ch_ai
    monkeypatch.setattr(ch_ai, "ch_ai_query",
                        lambda sql, params=None: ChResult(("task_status", "n"),
                                                          [("C", 220353)], 5))
    seeded.add(Card(id="c1", board_id="b1", key="ai_query", type="table", title="T",
                    span=2, position=0, data={},
                    query_binding={"sql": SQL_OK + " LIMIT 200",
                                   "columns": [{"k": "task_status", "label": "Status"}],
                                   "refresh_s": 300}))
    await seeded.commit()

    resp = await client.get("/api/v1/cards/c1/query")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cols"][0]["label"] == "Status"
    assert body["rows"][0]["task_status"] == "C"


@pytest.mark.asyncio
async def test_card_query_endpoint_404s_without_a_binding(client, seeded):
    seeded.add(Card(id="c2", board_id="b1", key="otd", type="kpi", title="T",
                    span=1, position=0, data={}))
    await seeded.commit()
    assert (await client.get("/api/v1/cards/c2/query")).status_code == 404


@pytest.mark.asyncio
async def test_a_stored_query_is_revalidated_on_every_read(client, seeded):
    """The catalogue moves; a card created before a table was hidden must stop working."""
    seeded.add(Card(id="c3", board_id="b1", key="ai_query", type="table", title="T",
                    span=2, position=0, data={},
                    query_binding={"sql": "SELECT * FROM ct_events.events LIMIT 10",
                                   "columns": [{"k": "a", "label": "A"}],
                                   "refresh_s": 300}))
    await seeded.commit()
    resp = await client.get("/api/v1/cards/c3/query")
    assert resp.status_code == 422
    assert "no longer allowed" in resp.json()["detail"]


# ------------------------------------------------------------------ create_query_card

@pytest.mark.asyncio
async def test_create_query_card_makes_a_kpi_seeded_from_the_result(seeded):
    from app.ai.tools.sql import create_query_card
    ch = fake_ch(columns=("day", "n"), rows=[("2026-09-12", 10), ("2026-09-13", 12), ("2026-09-14", 15)])
    out = await create_query_card(ctx_for(seeded, ch), board_id="b1", title="Tasks", type="kpi",
                                  sql=SQL_OK, unit="tasks")
    assert out["created"] == "card" and out["type"] == "kpi"
    card = (await seeded.execute(select(Card))).scalar_one()
    assert card.type == "kpi" and card.span == 1 and card.icon == "kpi"
    assert card.query_binding["shape"] == {"unit": "tasks"}
    assert card.query_binding["columns"] == []
    assert card.data["value"] == "15" and card.data["spark"] == [10.0, 12.0, 15.0]
    assert card.data["delta"] == 25.0


@pytest.mark.asyncio
async def test_create_query_card_line_uses_the_convention_without_a_shape(seeded):
    from app.ai.tools.sql import create_query_card
    ch = fake_ch(columns=("day", "tasks"), rows=[("2026-09-13", 12), ("2026-09-14", 15)])
    out = await create_query_card(ctx_for(seeded, ch), board_id="b1", title="Trend", type="line",
                                  sql=SQL_OK, value_columns=["tasks"])
    assert out["type"] == "line"
    card = (await seeded.execute(select(Card))).scalar_one()
    assert card.data["labels"] == ["2026-09-13", "2026-09-14"]
    assert card.data["series"][0]["name"] == "tasks"
    assert card.query_binding["shape"] == {"values": ["tasks"]}


@pytest.mark.asyncio
async def test_create_query_card_refuses_a_result_that_does_not_fit_the_type(seeded):
    from app.ai.tools.sql import create_query_card
    ch = fake_ch(columns=("a", "b"), rows=[("x", "y")])
    out = await create_query_card(ctx_for(seeded, ch), board_id="b1", title="T", type="bar", sql=SQL_OK)
    assert "does not fit a bar card" in out["error"]
    assert (await seeded.execute(select(Card))).scalars().all() == []
    out = await create_query_card(ctx_for(seeded), board_id="b1", title="T", type="form", sql=SQL_OK)
    assert "type must be one of" in out["error"]


@pytest.mark.asyncio
async def test_card_query_endpoint_shapes_a_kpi_card(client, seeded, monkeypatch):
    import app.ai.ch_ai as ch_ai
    monkeypatch.setattr(ch_ai, "ch_ai_query",
                        lambda sql, params=None: ChResult(("n", "n_prev"), [(1200, 1000)], 5))
    seeded.add(Card(id="k1", board_id="b1", key="ai_query", type="kpi", title="T",
                    span=1, position=0, data={},
                    query_binding={"sql": SQL_OK + " LIMIT 200", "columns": [], "refresh_s": 60,
                                   "shape": {"values": ["n"], "previous": "n_prev", "unit": "tasks"}}))
    await seeded.commit()
    resp = await client.get("/api/v1/cards/k1/query")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["value"] == "1,200" and body["unit"] == "tasks" and body["delta"] == 20.0


@pytest.mark.asyncio
async def test_card_query_endpoint_422s_when_the_result_stops_fitting(client, seeded, monkeypatch):
    import app.ai.ch_ai as ch_ai
    monkeypatch.setattr(ch_ai, "ch_ai_query",
                        lambda sql, params=None: ChResult(("a", "b"), [("x", "y")], 5))
    seeded.add(Card(id="k2", board_id="b1", key="ai_query", type="bar", title="T",
                    span=2, position=0, data={},
                    query_binding={"sql": SQL_OK + " LIMIT 200", "columns": [], "refresh_s": 60}))
    await seeded.commit()
    resp = await client.get("/api/v1/cards/k2/query")
    assert resp.status_code == 422
    assert "no longer fits a bar card" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_create_query_card_table_defaults_to_every_returned_column(seeded):
    from app.ai.tools.sql import create_query_card
    out = await create_query_card(ctx_for(seeded), board_id="b1", title="T", type="table", sql=SQL_OK)
    assert out["type"] == "table"
    card = (await seeded.execute(select(Card))).scalar_one()
    assert [c["k"] for c in card.query_binding["columns"]] == ["task_status", "n"]
    assert card.data["rows"][0] == {"task_status": "C", "n": "220353"}


# ------------------------------------------------------------------ board variables

SQL_VARS = ("SELECT task_status, count() AS n FROM ct_master.v_scwt_task "
            "WHERE ({facility:String} = '' OR facility = {facility:String}) "
            "AND toDate(_commit_ts) <= {date:Date} GROUP BY 1")


def recording_ch():
    seen = []
    inner = fake_ch()

    def run(sql, params=None):
        seen.append(params or {})
        return inner(sql, params)
    return run, seen


@pytest.mark.asyncio
async def test_run_sql_binds_the_board_variables(seeded):
    from datetime import date
    board = await seeded.get(Board, "b1")
    board.variables = [{"key": "facility", "value": "1"}, {"key": "date", "value": "2026-10-10"},
                       {"key": "warehouse", "value": None}]
    await seeded.commit()
    ch, seen = recording_ch()
    out = await run_sql(ctx_for(seeded, ch), sql=SQL_VARS, purpose="p")
    assert "error" not in out, out
    assert seen[-1] == {"facility": "1", "date": date(2026, 10, 10)}


@pytest.mark.asyncio
async def test_create_query_card_tests_with_unset_variables_as_all(seeded):
    from app.ai.tools.sql import create_query_card
    ch, seen = recording_ch()
    out = await create_query_card(ctx_for(seeded, ch), board_id="b1", title="T", type="bar", sql=SQL_VARS)
    assert out.get("created") == "card", out
    assert seen[-1]["facility"] == ""
    card = await seeded.get(Card, out["card_id"])
    assert "{facility:String}" in card.query_binding["sql"]


@pytest.mark.asyncio
async def test_card_query_endpoint_binds_the_viewers_values(client, seeded, monkeypatch):
    from app.ai import ch_ai
    seen = []

    def ch(sql, params=None):
        seen.append(params or {})
        return fake_ch()(sql, params)
    monkeypatch.setattr(ch_ai, "ch_ai_query", ch)
    seeded.add(Card(id="qv", board_id="b1", key="ai_query", type="table", title="T", span=2,
                    position=0, data={}, query_binding={"sql": SQL_VARS, "columns": []}))
    await seeded.commit()
    r = await client.get("/api/v1/cards/qv/query?var=facility:2&as_of=2026-10-01")
    assert r.status_code == 200, r.text
    assert seen[-1]["facility"] == "2" and str(seen[-1]["date"]) == "2026-10-01"


@pytest.mark.asyncio
async def test_a_query_table_with_a_rag_column_starts_breached_only(seeded):
    from app.ai.tools.sql import create_query_card
    ch = fake_ch(rows=[("red", 2), ("green", 9)], columns=("task_status", "n"))
    out = await create_query_card(ctx_for(seeded, ch), board_id="b1", title="Breaches", type="table",
                                  sql=SQL_OK, rag_column="task_status")
    card = await seeded.get(Card, out["card_id"])
    assert card.query_binding["only"] == "breached" and card.query_binding["shape"]["rag"] == "task_status"
    assert card.data["hiddenCount"] == 1


@pytest.mark.asyncio
async def test_create_query_card_offers_heatmap_and_stacked_bar_not_donut(seeded):
    from app.ai.tools.sql import create_query_card
    ch = fake_ch(rows=[("06:00", "Mon", 4)], columns=("hour", "day", "n"))
    out = await create_query_card(ctx_for(seeded, ch), board_id="b1", title="Heat", type="heatmap",
                                  sql=SQL_OK, label_column="hour", column_column="day")
    assert out.get("created") == "card", out
    out = await create_query_card(ctx_for(seeded), board_id="b1", title="D", type="donut", sql=SQL_OK)
    assert "error" in out
