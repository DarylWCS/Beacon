"""The streaming endpoint, session history and suggestions.

History rendering is where the care goes: the transcript stores provider content blocks
so a turn can be replayed to the model, but the panel wants messages. Tool results and
the injected board context must not leak into what the user reads back.
"""
import json

import pytest

from app.ai.agent import reset_catalog_cache
from app.ai.ch_ai import ChResult, get_ch_ai_query
from app.api.routes.atlas_assistant_stream import build_suggestions
from app.main import app
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogTable
from app.models.ai_chat import ChatMessage, ChatSession
from app.models.metric import Metric
from tests.ai.conftest import FakeProvider, text_turn, tool_turn
from types import SimpleNamespace


@pytest.fixture(autouse=True)
def _fresh_cache():
    reset_catalog_cache()
    yield
    reset_catalog_cache()


@pytest.fixture
def use_provider(monkeypatch):
    def install(script, capabilities=None):
        provider = FakeProvider(script, capabilities=capabilities)

        async def resolve(_db):
            from app.ai.runtime import ResolvedProvider
            return ResolvedProvider(provider=provider, effort="medium", max_tool_rounds=6)

        import app.api.routes.atlas_assistant_stream as mod
        monkeypatch.setattr(mod, "resolve_provider", resolve)
        app.dependency_overrides[get_ch_ai_query] = lambda: (
            lambda sql, params=None: ChResult(("n",), [(1,)], 2))
        return provider

    yield install
    app.dependency_overrides.pop(get_ch_ai_query, None)


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """Only the real frames; heartbeat comments are not events."""
    out = []
    for block in text.split("\n\n"):
        if not block.strip() or block.startswith(":"):
            continue
        name = payload = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                payload = json.loads(line[6:])
        if name is not None:
            out.append((name, payload or {}))
    return out


# ------------------------------------------------------------------ stream

@pytest.mark.asyncio
async def test_stream_emits_session_text_and_done_in_order(client, use_provider):
    use_provider([text_turn("There are 221,851 tasks.")])
    resp = await client.post("/api/v1/assistant/stream", json={"text": "how many tasks?"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    names = [n for n, _ in parse_sse(resp.text)]
    assert names[0] == "session"
    assert names[-1] == "done"
    assert "text" in names


@pytest.mark.asyncio
async def test_nginx_buffering_is_disabled(client, use_provider):
    """Without this the proxy holds the whole response and the UI looks hung."""
    use_provider([text_turn("ok")])
    resp = await client.post("/api/v1/assistant/stream", json={"text": "q"})
    assert resp.headers["x-accel-buffering"] == "no"
    assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.asyncio
async def test_tool_steps_and_sql_are_streamed(client, use_provider, db_session):
    db_session.add(AiCatalogTable(database="ct_master", table_name="v_scwt_task",
                                  kind="master_view", row_count=221851,
                                  search_text="v scwt task"))
    await db_session.commit()
    sql = "SELECT count() AS n FROM ct_master.v_scwt_task"
    use_provider([tool_turn(("t1", "run_sql", {"sql": sql, "purpose": "count tasks"})),
                  text_turn("221,851.")])
    resp = await client.post("/api/v1/assistant/stream", json={"text": "count tasks"})
    events = parse_sse(resp.text)
    names = [n for n, _ in events]
    assert "step" in names and "sql" in names
    sql_event = next(d for n, d in events if n == "sql")
    assert "v_scwt_task" in sql_event["sql"]


@pytest.mark.asyncio
async def test_an_unconfigured_provider_streams_an_error_then_done(client, monkeypatch):
    """The stream must always terminate, or the panel waits forever."""
    import app.api.routes.atlas_assistant_stream as mod
    from app.ai.providers import ProviderError

    async def boom(_db):
        raise ProviderError("ANTHROPIC_API_KEY is not set.")

    monkeypatch.setattr(mod, "resolve_provider", boom)
    resp = await client.post("/api/v1/assistant/stream", json={"text": "q"})
    events = parse_sse(resp.text)
    assert events[0][0] == "error"
    assert "ANTHROPIC_API_KEY" in events[0][1]["message"]
    assert events[-1][0] == "done"


@pytest.mark.asyncio
async def test_a_card_is_streamed_when_one_is_built(client, use_provider, db_session):
    db_session.add(Accumulator(id="pick_count", display_name="Picks", type="COUNT",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}],
                               filter="", group_by=[]))
    db_session.add(Metric(id="picks", display_name="Picks", formula="pick_count", unit=""))
    await db_session.commit()
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    use_provider([
        tool_turn(("t1", "bind_card", {"board_id": bid, "type": "kpi", "title": "Picks",
                                       "metric_id": "picks", "window": "24h", "bucket": "1h"})),
        text_turn("Added."),
    ])
    resp = await client.post("/api/v1/assistant/stream",
                             json={"text": "add a picks kpi", "board_id": bid})
    card = next(d for n, d in parse_sse(resp.text) if n == "card")
    assert card["title"] == "Picks"


# ------------------------------------------------------------------ sessions

@pytest.mark.asyncio
async def test_history_hides_tool_results_and_board_context(client, db_session):
    """Neither is addressed to the reader; the step labels already say what happened."""
    s = ChatSession(id="s1", owner="maya", board_id="b1", title="Picks")
    db_session.add(s)
    await db_session.flush()
    db_session.add(ChatMessage(session_id="s1", seq=0, role="user", content=[
        {"type": "text", "text": "Current board: Ops (id b1)\nIt has no cards yet.\n\nhow many tasks?"}]))
    db_session.add(ChatMessage(session_id="s1", seq=1, role="assistant", content=[
        {"type": "text", "text": "Let me check."},
        {"type": "tool_use", "id": "t1", "name": "run_sql",
         "input": {"sql": "SELECT 1", "purpose": "Count tasks"}},
        {"type": "tool_use", "id": "t0", "name": "run_sql", "input": {"sql": "SELECT nope"}}]))
    db_session.add(ChatMessage(session_id="s1", seq=2, role="user", content=[
        {"type": "tool_result", "tool_use_id": "t1", "content": "{}", "is_error": False},
        {"type": "tool_result", "tool_use_id": "t0", "content": "{}", "is_error": True}]))
    db_session.add(ChatMessage(session_id="s1", seq=3, role="assistant", content=[
        {"type": "text", "text": "221,851 tasks."}]))
    await db_session.commit()

    body = (await client.get("/api/v1/assistant/sessions/s1")).json()
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["user", "assistant", "assistant"]
    assert body["messages"][0]["text"] == "how many tasks?"      # context stripped
    assert body["messages"][1]["steps"] == ["Count tasks", "Ran a query"]   # labels, not tool names
    assert body["messages"][1]["sql"] == ["SELECT 1"]            # the one that ran
    assert all("tool_result" not in str(m) for m in body["messages"])


@pytest.mark.asyncio
async def test_sessions_are_listed_for_a_board_and_scoped_to_the_owner(client, db_session):
    db_session.add(ChatSession(id="s1", owner="maya", board_id="b1"))
    db_session.add(ChatSession(id="s2", owner="maya", board_id="b2"))
    db_session.add(ChatSession(id="s3", owner="someone-else", board_id="b1"))
    await db_session.commit()
    ids = {s["id"] for s in (await client.get(
        "/api/v1/assistant/sessions?board_id=b1")).json()}
    assert ids == {"s1"}


@pytest.mark.asyncio
async def test_a_chat_is_titled_by_its_first_question_and_moves_up_when_used(client, use_provider):
    use_provider([text_turn("a"), text_turn("b"), text_turn("c")])
    first = parse_sse((await client.post("/api/v1/assistant/stream",
                                         json={"text": "how many\n tasks?"})).text)[0][1]["id"]
    await client.post("/api/v1/assistant/stream", json={"text": "second chat"})
    listed = (await client.get("/api/v1/assistant/sessions")).json()
    assert [s["title"] for s in listed] == ["second chat", "how many tasks?"]

    await client.post("/api/v1/assistant/stream", json={"text": "and today?", "session_id": first})
    listed = (await client.get("/api/v1/assistant/sessions")).json()
    assert [s["title"] for s in listed] == ["how many tasks?", "second chat"]


@pytest.mark.asyncio
async def test_a_chat_from_before_titles_is_named_by_its_first_question(client, db_session):
    db_session.add(ChatSession(id="s1", owner="maya"))
    db_session.add(ChatSession(id="s2", owner="maya", title="Kept"))
    await db_session.flush()
    db_session.add(ChatMessage(session_id="s1", seq=0, role="user", content=[
        {"type": "text", "text": "Current board: Ops (id b1)\n\nwhat is late?"}]))
    await db_session.commit()
    titles = {s["id"]: s["title"] for s in (await client.get("/api/v1/assistant/sessions")).json()}
    assert titles == {"s1": "what is late?", "s2": "Kept"}


@pytest.mark.asyncio
async def test_a_session_from_another_owner_is_not_readable(client, db_session):
    db_session.add(ChatSession(id="s9", owner="someone-else"))
    await db_session.commit()
    assert (await client.get("/api/v1/assistant/sessions/s9")).status_code == 404


@pytest.mark.asyncio
async def test_deleting_a_session_removes_its_messages(client, db_session):
    from sqlalchemy import select
    db_session.add(ChatSession(id="s1", owner="maya"))
    await db_session.flush()
    db_session.add(ChatMessage(session_id="s1", seq=0, role="user", content=[]))
    await db_session.commit()

    assert (await client.delete("/api/v1/assistant/sessions/s1")).status_code == 204
    assert (await db_session.execute(select(ChatMessage))).scalars().all() == []
    assert (await client.get("/api/v1/assistant/sessions/s1")).status_code == 404


# ------------------------------------------------------------------ suggestions

def test_suggestions_come_from_real_config_not_the_retail_seed():
    metrics = [SimpleNamespace(id="picks", display_name="Picks per hour")]
    measures = [SimpleNamespace(id="pick_count", display_name="Pick count")]
    tables = [SimpleNamespace(database="ct_master", table_name="v_scwt_task", row_count=221851),
              SimpleNamespace(database="ct_events", table_name="pick_raw", row_count=0)]
    out = build_suggestions(metrics, measures, tables)
    assert any("picks per hour" in s.lower() for s in out)
    assert any("v_scwt_task" in s for s in out)
    assert not any("Revenue" in s or "SKU" in s for s in out)
    assert len(out) == 4


def test_suggestions_fall_back_when_nothing_is_configured():
    out = build_suggestions([], [], [])
    assert len(out) == 4
    assert all(isinstance(s, str) and s for s in out)


def test_suggestions_skip_empty_tables():
    out = build_suggestions([], [], [SimpleNamespace(database="ct_events",
                                                     table_name="pick_raw", row_count=0)])
    assert not any("pick_raw" in s for s in out)


@pytest.mark.asyncio
async def test_suggestions_endpoint(client, db_session):
    db_session.add(Metric(id="picks", display_name="Picks", formula="a", unit=""))
    await db_session.commit()
    body = (await client.get("/api/v1/assistant/suggestions")).json()
    assert len(body["suggestions"]) == 4
