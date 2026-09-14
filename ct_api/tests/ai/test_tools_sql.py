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
