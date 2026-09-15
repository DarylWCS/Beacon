"""The agent loop.

The invariants worth protecting are the ones whose failure is silent: replaying only
the text rather than whole content blocks, splitting parallel tool results across
messages, reading content on a refusal, and letting a confused model loop forever.
"""
import pytest
from sqlalchemy import select

from app.ai.agent import reset_catalog_cache, run_turn
from app.models.ai_catalog import AiCatalogTable
from app.models.ai_chat import ChatMessage, ChatSession
from app.models.atlas import Board, Card
from tests.ai.conftest import (
    ExplodingProvider, FakeProvider, refusal_turn, text_turn, tool_turn,
)


@pytest.fixture(autouse=True)
def _fresh_cache():
    reset_catalog_cache()
    yield
    reset_catalog_cache()


@pytest.fixture
async def seeded(db_session):
    db_session.add(AiCatalogTable(database="ct_master", table_name="v_scwt_task",
                                  kind="master_view", domain="labour",
                                  grain="latest row per key", row_count=221851,
                                  search_text="v scwt task"))
    db_session.add(Board(id="b1", name="Ops", owner="maya"))
    await db_session.commit()
    return db_session


async def collect(db, provider, ch, **kw):
    events = []
    async for ev in run_turn(db=db, provider=provider, ch_ai=ch, owner="maya", **kw):
        events.append(ev)
    return events


def types_of(events):
    return [e.type for e in events]


def first(events, kind):
    return next((e for e in events if e.type == kind), None)


# ------------------------------------------------------------------ basics

@pytest.mark.asyncio
async def test_a_text_only_turn(seeded, fake_ch):
    p = FakeProvider([text_turn("There are 221,851 tasks.")])
    events = await collect(seeded, p, fake_ch, text="how many tasks?")
    assert types_of(events)[0] == "session"
    assert types_of(events)[-1] == "done"
    assert first(events, "text").data["delta"] == "There are 221,851 tasks."


@pytest.mark.asyncio
async def test_thinking_is_streamed_separately_from_the_answer(seeded, fake_ch):
    p = FakeProvider([text_turn("Answer.")], thinking_text="considering the table")
    events = await collect(seeded, p, fake_ch, text="q")
    assert first(events, "thinking").data["delta"] == "considering the table"


@pytest.mark.asyncio
async def test_usage_is_totalled_across_rounds(seeded, fake_ch):
    p = FakeProvider([tool_turn(("t1", "list_metrics", {})), text_turn("ok")])
    events = await collect(seeded, p, fake_ch, text="q")
    usage = first(events, "done").data["usage"]
    assert usage["input_tokens"] == 200          # two rounds
    assert usage["cache_read_input_tokens"] == 180


# ------------------------------------------------------------------ tools

@pytest.mark.asyncio
async def test_a_tool_call_emits_a_running_then_a_done_step(seeded, fake_ch):
    p = FakeProvider([
        tool_turn(("t1", "describe_table", {"database": "ct_master", "table": "v_scwt_task"})),
        text_turn("It has 221,851 rows."),
    ])
    events = await collect(seeded, p, fake_ch, text="describe the task table")
    steps = [e for e in events if e.type == "step"]
    assert steps[0].data["status"] == "running"
    assert steps[-1].data["status"] == "done"
    assert "v_scwt_task" in steps[0].data["label"]


@pytest.mark.asyncio
async def test_parallel_results_go_back_in_one_message(seeded, fake_ch):
    """Splitting them trains the model out of parallel calls on every later turn."""
    p = FakeProvider([
        tool_turn(("t1", "list_metrics", {}), ("t2", "list_measures", {})),
        text_turn("done"),
    ])
    await collect(seeded, p, fake_ch, text="what is defined?")
    sent = p.requests[-1]["messages"]
    tool_results = [m for m in sent
                    if m["role"] == "user" and isinstance(m["content"], list)
                    and all(b.get("type") == "tool_result" for b in m["content"])]
    assert len(tool_results) == 1
    assert len(tool_results[0]["content"]) == 2


@pytest.mark.asyncio
async def test_without_parallel_tools_only_one_call_runs_per_round(seeded, fake_ch):
    p = FakeProvider([
        tool_turn(("t1", "list_metrics", {}), ("t2", "list_measures", {})),
        text_turn("done"),
    ], capabilities={"parallel_tools": False})
    events = await collect(seeded, p, fake_ch, text="q")
    running = [e for e in events if e.type == "step" and e.data["status"] == "running"]
    assert len(running) == 1


@pytest.mark.asyncio
async def test_an_unknown_tool_is_an_error_result_not_a_crash(seeded, fake_ch):
    p = FakeProvider([tool_turn(("t1", "no_such_tool", {})), text_turn("sorry")])
    events = await collect(seeded, p, fake_ch, text="q")
    step = [e for e in events if e.type == "step" and e.data["status"] == "error"]
    assert step and "No tool named" in step[0].data["label"]


@pytest.mark.asyncio
async def test_a_tool_raising_is_caught_and_reported(seeded, fake_ch, monkeypatch):
    import app.ai.tools as registry
    from dataclasses import replace

    async def boom(ctx, **kw):
        raise RuntimeError("kaboom")

    # Tool is frozen, so swap the registry entry rather than mutating it.
    monkeypatch.setitem(registry._REGISTRY, "list_metrics",
                        replace(registry.get("list_metrics"), fn=boom))
    p = FakeProvider([tool_turn(("t1", "list_metrics", {})), text_turn("sorry")])
    events = await collect(seeded, p, fake_ch, text="q")
    assert any("kaboom" in e.data.get("label", "") for e in events if e.type == "step")


@pytest.mark.asyncio
async def test_bad_arguments_are_validated_when_the_provider_is_not_strict(seeded, fake_ch):
    p = FakeProvider([tool_turn(("t1", "describe_table", {"database": "ct_master"})),
                      text_turn("sorry")],
                     capabilities={"strict_tools": False})
    events = await collect(seeded, p, fake_ch, text="q")
    errors = [e for e in events if e.type == "step" and e.data["status"] == "error"]
    assert errors and "schema" in errors[0].data["label"]


@pytest.mark.asyncio
async def test_run_sql_emits_the_statement_for_the_user_to_see(seeded, fake_ch):
    sql = "SELECT task_status, count() AS n FROM ct_master.v_scwt_task GROUP BY 1"
    p = FakeProvider([tool_turn(("t1", "run_sql", {"sql": sql, "purpose": "tasks by status"})),
                      text_turn("Most are complete.")])
    events = await collect(seeded, p, fake_ch, text="tasks by status")
    ev = first(events, "sql")
    assert ev and "v_scwt_task" in ev.data["sql"]
    assert ev.data["rows"] == 1


# ------------------------------------------------------------------ cards

@pytest.mark.asyncio
async def test_a_created_card_is_emitted_once_and_persisted(seeded, fake_ch):
    from app.models.accumulator import Accumulator
    from app.models.metric import Metric
    seeded.add(Accumulator(id="pick_count", display_name="Picks", type="COUNT",
                           event_sources=[{"event_type": "Perform a Pick", "field": ""}],
                           filter="", group_by=[]))
    seeded.add(Metric(id="picks", display_name="Picks", formula="pick_count", unit=""))
    await seeded.commit()

    p = FakeProvider([
        tool_turn(("t1", "bind_card", {"board_id": "b1", "type": "kpi", "title": "Picks",
                                       "metric_id": "picks", "window": "24h", "bucket": "1h"})),
        text_turn("Added a Picks card."),
    ])
    events = await collect(seeded, p, fake_ch, text="add a picks kpi", board_id="b1")
    cards = [e for e in events if e.type == "card"]
    assert len(cards) == 1
    assert cards[0].data["title"] == "Picks"
    assert (await seeded.execute(select(Card))).scalars().all()


# ------------------------------------------------------------------ refusal & errors

@pytest.mark.asyncio
async def test_a_refusal_without_server_fallbacks_ends_the_turn(seeded, fake_ch):
    p = FakeProvider([refusal_turn("Declined by policy.")],
                     capabilities={"server_fallbacks": False})
    events = await collect(seeded, p, fake_ch, text="something disallowed")
    err = first(events, "error")
    assert err.data["kind"] == "refusal"
    assert "Declined by policy." in err.data["message"]
    assert first(events, "done") is None


@pytest.mark.asyncio
async def test_a_transport_failure_is_reported_as_a_provider_error(seeded, fake_ch):
    events = await collect(seeded, ExplodingProvider(), fake_ch, text="q")
    err = first(events, "error")
    assert err.data["kind"] == "provider"
    assert "connection reset" in err.data["message"]


@pytest.mark.asyncio
async def test_max_tokens_is_reported_plainly(seeded, fake_ch):
    p = FakeProvider([text_turn("A very long ans", stop="max_tokens")])
    events = await collect(seeded, p, fake_ch, text="q")
    assert first(events, "error").data["kind"] == "max_tokens"


@pytest.mark.asyncio
async def test_the_loop_stops_rather_than_running_forever(seeded, fake_ch):
    p = FakeProvider([tool_turn((f"t{i}", "list_metrics", {})) for i in range(10)])
    events = await collect(seeded, p, fake_ch, text="q", max_tool_rounds=3)
    err = first(events, "error")
    assert err.data["kind"] == "tool_rounds"
    assert len(p.requests) == 3


# ------------------------------------------------------------------ persistence

@pytest.mark.asyncio
async def test_the_transcript_keeps_tool_use_blocks_not_just_text(seeded, fake_ch):
    """Replaying only the text would silently break multi-turn reasoning."""
    p = FakeProvider([tool_turn(("t1", "list_metrics", {}), text="Let me check."),
                      text_turn("Nothing defined yet.")])
    await collect(seeded, p, fake_ch, text="what metrics exist?")
    rows = (await seeded.execute(
        select(ChatMessage).order_by(ChatMessage.seq))).scalars().all()
    assistant = [m for m in rows if m.role == "assistant"]
    kinds = {b["type"] for m in assistant for b in m.content}
    assert "tool_use" in kinds


@pytest.mark.asyncio
async def test_sequence_numbers_are_contiguous(seeded, fake_ch):
    p = FakeProvider([tool_turn(("t1", "list_metrics", {})), text_turn("ok")])
    await collect(seeded, p, fake_ch, text="q")
    seqs = [m.seq for m in (await seeded.execute(
        select(ChatMessage).order_by(ChatMessage.seq))).scalars().all()]
    assert seqs == list(range(len(seqs)))


@pytest.mark.asyncio
async def test_a_second_turn_replays_the_first(seeded, fake_ch):
    p1 = FakeProvider([text_turn("First answer.")])
    events = await collect(seeded, p1, fake_ch, text="first question")
    session_id = first(events, "session").data["id"]

    p2 = FakeProvider([text_turn("Second answer.")])
    await collect(seeded, p2, fake_ch, text="follow up", session_id=session_id)
    sent = p2.requests[0]["messages"]
    assert any("first question" in str(m["content"]) for m in sent)
    assert len(sent) >= 3


@pytest.mark.asyncio
async def test_a_new_session_is_created_when_none_is_given(seeded, fake_ch):
    await collect(seeded, FakeProvider([text_turn("ok")]), fake_ch, text="q")
    assert len((await seeded.execute(select(ChatSession))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_an_unknown_session_id_does_not_leak_another_owners_history(seeded, fake_ch):
    other = ChatSession(id="s-other", owner="someone-else")
    seeded.add(other)
    await seeded.commit()
    events = await collect(seeded, FakeProvider([text_turn("ok")]), fake_ch,
                           text="q", session_id="s-other")
    assert first(events, "session").data["id"] != "s-other"


# ------------------------------------------------------------------ prompt wiring

@pytest.mark.asyncio
async def test_the_board_context_rides_with_the_user_turn_not_the_system_prompt(seeded, fake_ch):
    """In the cached prefix it would invalidate the whole prompt on every card added."""
    p = FakeProvider([text_turn("ok")])
    await collect(seeded, p, fake_ch, text="what is on this board?", board_id="b1")
    req = p.requests[0]
    assert "Current board: Ops" not in req["system"]
    assert "Current board: Ops" in str(req["messages"][-1]["content"])


@pytest.mark.asyncio
async def test_the_system_prompt_carries_the_table_index_and_rules(seeded, fake_ch):
    p = FakeProvider([text_turn("ok")])
    await collect(seeded, p, fake_ch, text="q")
    system = p.requests[0]["system"]
    assert "ct_master.v_scwt_task" in system
    assert "FINAL" in system


@pytest.mark.asyncio
async def test_the_system_prompt_is_identical_across_turns(seeded, fake_ch):
    """A byte that moves here costs a full cache re-read every message."""
    p = FakeProvider([tool_turn(("t1", "list_metrics", {})), text_turn("ok")])
    await collect(seeded, p, fake_ch, text="q")
    assert p.requests[0]["system"] == p.requests[1]["system"]


@pytest.mark.asyncio
async def test_every_registered_tool_is_offered(seeded, fake_ch):
    from app.ai.tools import all_tools
    p = FakeProvider([text_turn("ok")])
    await collect(seeded, p, fake_ch, text="q")
    offered = {t.name for t in p.requests[0]["tools"]}
    assert offered == {t.name for t in all_tools()}
