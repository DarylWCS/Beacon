"""The AI question card: planner turn, save_plan, runner, analyst, checks, cache.

The risks worth a test are the silent ones: a planner that can reach a write tool or
leaves chat history behind, a plan holding SQL nobody ran, a figure the model made up
shown as fact, a status the data does not support, and a second tab paying for a run
the first one already did.
"""
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.ai.agent import reset_catalog_cache, run_turn
from app.ai.ch_ai import ChResult
from app.ai.insight import service
from app.ai.insight.verify import clamp_status, parse_number, supported_status, verify_figures
from app.ai.tools import ToolContext
from app.ai.tools.insight import save_plan
from app.ai.tools.sql import run_sql
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogColumn, AiCatalogTable
from app.models.ai_chat import ChatMessage, ChatSession
from app.models.atlas import Board, Card
from app.models.insight import InsightRun
from app.models.metric import Metric
from app.tenancy import Scope
from tests.ai.conftest import FakeProvider, text_turn, tool_turn

SCOPE = Scope(tenant_id=1, tz="Africa/Johannesburg")
SQL_T = ("SELECT task_status, count() AS n FROM ct_master.v_scwt_task "
         "WHERE tenant_id = {tenant:UInt16} GROUP BY 1")
SQL_NO_TENANT = "SELECT task_status, count() AS n FROM ct_master.v_scwt_task GROUP BY 1"


@pytest.fixture(autouse=True)
def _fresh_cache():
    reset_catalog_cache()
    yield
    reset_catalog_cache()


@pytest.fixture
async def seeded(db_session):
    from app.tenancy import seed_tenants
    await seed_tenants(db_session)
    t = AiCatalogTable(database="ct_master", table_name="v_scwt_task", kind="master_view",
                       domain="labour", search_text="v scwt task")
    t.columns = [AiCatalogColumn(name="tenant_id", ch_type="UInt16", ordinal=0, search_text="tenant id"),
                 AiCatalogColumn(name="task_status", ch_type="String", ordinal=1, search_text="status")]
    db_session.add(t)
    db_session.add(AiCatalogTable(database="ct_events", table_name="events", kind="other",
                                  hidden=True, search_text="events"))
    db_session.add(Accumulator(id="scratched", display_name="Scratched", type="SUM",
                               source_kind="view", source_view="dv_planned_shipment_line",
                               group_by=[{"field": "facility"}], filter="",
                               build_status="live", built_mode="view"))
    db_session.add(Metric(id="scratch_pct", display_name="Scratch %", formula="scratched", unit="%"))
    db_session.add(Board(id="b1", name="Ops", owner="maya"))
    db_session.add(Card(id="c1", board_id="b1", key="blank_insight", type="insight",
                        title="Picking", span=2, position=0, data={},
                        insight_binding={"question": "How is picking going?", "max_age_s": 900,
                                         "plan_status": "none"}))
    await db_session.commit()
    return db_session


def fake_ch(rows=None, columns=("task_status", "n"), fail_on=None, error="boom"):
    calls = []

    def run(sql, params=None):
        calls.append((sql, params))
        if fail_on and fail_on in sql:
            raise RuntimeError(error)
        return ChResult(columns=tuple(columns),
                        rows=list(rows if rows is not None else [("C", 220353), ("R", 1140)]),
                        elapsed_ms=5)
    run.calls = calls
    return run


def ctx(db, ch=None, **kw):
    return ToolContext(db=db, ch_ai=ch or fake_ch(), owner="maya", board_id="b1",
                       row_limit=50, extras={"card_id": "c1"}, **kw)


def answer(status="unknown", value="220,353", step="s1", rows=(0,)):
    return {"status": status, "headline": "Picking is moving.",
            "findings": [{"text": "Completed tasks.",
                          "figures": [{"label": "Completed", "value": value, "unit": ""}],
                          "evidence": [{"step": step, "rows": list(rows)}]}],
            "risks": []}


def analyst(*answers):
    return FakeProvider([tool_turn(("a1", "report_answer", a)) for a in answers])


async def collect(agen):
    return [ev async for ev in agen]


async def set_plan(db, steps, version=1):
    card = await db.get(Card, "c1")
    card.insight_binding = {**card.insight_binding, "plan_status": "ok",
                            "plan": {"version": version, "planned_at": "x", "steps": steps}}
    await db.commit()
    return card


async def run(db, card, ch, provider, **kw):
    from datetime import date
    return await collect(service.run_card(
        db, card, scope=SCOPE, as_of=kw.pop("as_of", None), variables=kw.pop("variables", {}),
        today=date(2026, 10, 18), ch=ch, analyst_provider=provider, **kw))


# ------------------------------------------------------------------ the agent loop

async def test_a_named_tool_set_is_all_the_planner_sees_and_others_are_refused(seeded):
    p = FakeProvider([tool_turn(("t1", "create_query_card", {"board_id": "b1", "title": "x",
                                                             "type": "kpi", "sql": SQL_T})),
                      text_turn("ok")])
    events = await collect(run_turn(db=seeded, provider=p, ch_ai=fake_ch(), text="q",
                                    board_id="b1", tool_names=service.PLANNER_TOOLS,
                                    persist=False))
    assert {t.name for t in p.requests[0]["tools"]} == set(service.PLANNER_TOOLS)
    step = [e for e in events if e.type == "step" and e.data["status"] == "error"]
    assert step and "No tool named" in step[0].data["label"]
    assert await seeded.scalar(select(func.count()).select_from(Card)) == 1


async def test_persist_false_writes_no_chat_history(seeded):
    p = FakeProvider([text_turn("ok")])
    events = await collect(run_turn(db=seeded, provider=p, ch_ai=fake_ch(), text="q",
                                    persist=False))
    assert not [e for e in events if e.type == "session"]
    assert await seeded.scalar(select(func.count()).select_from(ChatSession)) == 0
    assert await seeded.scalar(select(func.count()).select_from(ChatMessage)) == 0


async def test_the_turn_stops_after_the_named_tool_succeeds(seeded):
    p = FakeProvider([tool_turn(("t1", "list_metrics", {})), text_turn("never asked")])
    await collect(run_turn(db=seeded, provider=p, ch_ai=fake_ch(), text="q", persist=False,
                           tool_names=["list_metrics"], stop_after_tool="list_metrics"))
    assert len(p.requests) == 1


async def test_pause_turn_is_resumed(seeded):
    paused = {"text": "", "content": [{"type": "text", "text": "…"}], "stop_reason": "pause_turn"}
    p = FakeProvider([paused, text_turn("done")])
    await collect(run_turn(db=seeded, provider=p, ch_ai=fake_ch(), text="q", persist=False))
    assert len(p.requests) == 2


async def test_the_planner_tools_never_include_a_write_tool_but_save_plan():
    from app.ai import tools
    writes = {n for n in service.PLANNER_TOOLS if tools.get(n).definition.needs_write}
    assert writes == {"save_plan"}
    assert "save_plan" not in {t.name for t in tools.all_tools()}
    assert "report_answer" not in {t.name for t in tools.all_tools()}


# ------------------------------------------------------------------ save_plan

async def test_save_plan_refuses_sql_that_was_not_run(seeded):
    out = await save_plan(ctx(seeded), steps=[{"id": "s1", "kind": "sql", "purpose": "p",
                                               "sql": SQL_T}])
    assert "run this exact SELECT" in out["error"]


async def test_save_plan_saves_run_sql_and_bumps_the_version(seeded):
    c = ctx(seeded)
    assert (await run_sql(c, sql=SQL_T, purpose="p")).get("error") is None
    steps = [{"id": "s1", "kind": "sql", "purpose": "tasks by status", "sql": SQL_T}]
    assert (await save_plan(c, steps=steps, notes="n"))["version"] == 1
    assert (await save_plan(c, steps=steps))["version"] == 2
    card = await seeded.get(Card, "c1")
    await seeded.refresh(card)
    plan = card.insight_binding["plan"]
    assert card.insight_binding["plan_status"] == "ok"
    assert plan["steps"][0]["sql"].endswith("LIMIT 50")


async def test_save_plan_requires_the_tenant_filter(seeded):
    c = ctx(seeded)
    await run_sql(c, sql=SQL_NO_TENANT, purpose="p")
    out = await save_plan(c, steps=[{"id": "s1", "kind": "sql", "purpose": "p",
                                     "sql": SQL_NO_TENANT}])
    assert "tenant_id = {tenant:UInt16}" in out["error"]


async def test_run_sql_binds_the_tenant_placeholder(seeded):
    ch = fake_ch()
    await run_sql(ctx(seeded, ch), sql=SQL_T, purpose="p")
    assert ch.calls[-1][1]["tenant"] == 1


async def test_save_plan_refuses_a_ninth_step_and_an_unknown_metric(seeded):
    many = [{"id": f"s{i}", "kind": "metric", "purpose": "p", "metric_id": "scratch_pct",
             "window": "1d", "bucket": "1d"} for i in range(9)]
    assert "1 to 8" in (await save_plan(ctx(seeded), steps=many))["error"]
    out = await save_plan(ctx(seeded), steps=[{"id": "m", "kind": "metric", "purpose": "p",
                                               "metric_id": "nope", "window": "1d", "bucket": "1d"}])
    assert "no metric 'nope'" in out["error"]


async def test_save_plan_refuses_a_breakdown_the_metric_lacks(seeded):
    out = await save_plan(ctx(seeded), steps=[{"id": "m", "kind": "metric", "purpose": "p",
                                               "metric_id": "scratch_pct", "window": "1d",
                                               "bucket": "1d", "group_by": "section"}])
    assert "no breakdown 'section'" in out["error"]
    ok = await save_plan(ctx(seeded), steps=[{"id": "m", "kind": "metric", "purpose": "p",
                                              "metric_id": "scratch_pct", "window": "1d",
                                              "bucket": "1d", "group_by": "facility",
                                              "target": {"kind": "threshold"}, "sql": ""}])
    assert ok.get("saved") == "plan"


# ------------------------------------------------------------------ checks

def test_parse_number_reads_formatted_figures():
    assert parse_number("1,234") == (1234.0, 0)
    assert parse_number("95.2%") == (95.2, 1)
    assert parse_number("-0.8pp") == (-0.8, 1)
    assert parse_number("no number") is None


def test_figures_are_verified_against_the_cited_rows():
    steps = [{"id": "s1", "columns": ["task_status", "n"],
              "rows": [{"task_status": "C", "n": "220353"}, {"task_status": "R", "n": "95.24"}]}]
    a = verify_figures(answer(value="220,353"), steps)
    assert a["findings"][0]["figures"][0]["verified"] is True
    a = verify_figures(answer(value="999"), steps)
    assert a["findings"][0]["figures"][0]["verified"] is False
    # Cited row 0 only: a number in row 1 does not verify it.
    a = verify_figures(answer(value="95.2%", rows=(0,)), steps)
    assert a["findings"][0]["figures"][0]["verified"] is False
    a = verify_figures(answer(value="95.2%", rows=()), steps)
    assert a["findings"][0]["figures"][0]["verified"] is True


def test_the_status_is_what_the_data_supports():
    plain = [{"id": "s1", "columns": ["n"], "rows": [{"n": "5"}]}]
    assert clamp_status("red", plain) == ("unknown", "No step has a target or threshold to judge by.")
    red = [{"id": "s1", "columns": ["facility", "rag"], "rows": [{"facility": "1", "rag": "green"},
                                                                {"facility": "2", "rag": "red"}]}]
    assert clamp_status("green", red)[0] == "red"
    breach = [{"id": "s1", "columns": ["late_flag"], "rows": [{"late_flag": "0"}]}]
    assert supported_status(breach) == "green"
    missed = [{"id": "s1", "columns": ["metric", "value", "target", "good"],
               "rows": [{"metric": "m", "value": "80", "target": "100", "good": "up"}]}]
    assert supported_status(missed) == "red"


# ------------------------------------------------------------------ runs

async def test_a_run_answers_and_caches_per_scope(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    p = analyst(answer(status="red"), answer())
    ch = fake_ch()
    events = await run(seeded, card, ch, p)
    result = [e for e in events if e.type == "result"][0].data
    assert result["status"] == "unknown"                       # clamped: nothing to judge by
    assert result["findings"][0]["figures"][0]["verified"] is True
    assert result["checked"][0]["rows"] == 2
    assert ch.calls[0][1]["tenant"] == 1
    await seeded.refresh(card)
    assert card.data["headline"] == "Picking is moving."      # the board's saved scope

    again = await run(seeded, card, ch, p)
    assert [e.data for e in again if e.type == "done"][0] == {"cached": True}
    assert len(p.requests) == 1                                # one analyst call in all

    other = await run(seeded, card, ch, p, variables={"facility": "2"})
    assert [e for e in other if e.type == "result"]
    assert len(p.requests) == 2                                # another scope, another run
    await seeded.refresh(card)
    assert card.data["scope_key"] == "date="                   # card.data stays the board's


async def test_a_failing_step_still_gives_an_answer(seeded):
    card = await set_plan(seeded, [
        {"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T},
        {"id": "s2", "kind": "sql", "purpose": "slow",
         "sql": "SELECT 1 AS x FROM ct_master.v_scwt_task WHERE tenant_id = {tenant:UInt16}"}])
    events = await run(seeded, card, fake_ch(fail_on="AS x"), analyst(answer()))
    result = [e for e in events if e.type == "result"][0].data
    checked = {c["step"]: c for c in result["checked"]}
    assert checked["s2"]["error"] and "error" not in checked["s1"]
    assert (await seeded.get(Card, "c1")).insight_binding["plan_status"] == "ok"


async def test_a_hidden_table_fails_the_plan_and_keeps_the_last_answer(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "events",
                                    "sql": "SELECT count() FROM ct_events.events"}])
    card.data = {"headline": "the last answer"}
    await seeded.commit()
    events = await run(seeded, card, fake_ch(), analyst(answer()))
    assert [e for e in events if e.type == "error"][0].data["kind"] == "plan"
    await seeded.refresh(card)
    assert card.insight_binding["plan_status"] == "failed"
    assert "Unknown table" in card.insight_binding["plan_error"]
    assert card.data == {"headline": "the last answer"}


async def test_a_schema_error_from_clickhouse_fails_the_plan(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    await run(seeded, card, fake_ch(fail_on="v_scwt_task", error="Code: 47. Unknown identifier"),
              analyst(answer()))
    await seeded.refresh(card)
    assert card.insight_binding["plan_status"] == "failed"


async def test_the_plan_run_saves_a_plan_and_answers_without_chat_history(seeded):
    from datetime import date
    planner = FakeProvider([
        tool_turn(("t1", "run_sql", {"sql": SQL_T, "purpose": "tasks"})),
        tool_turn(("t2", "save_plan", {"steps": [{"id": "s1", "kind": "sql",
                                                  "purpose": "tasks", "sql": SQL_T}]})),
        text_turn("never asked")])
    card = await seeded.get(Card, "c1")
    events = await collect(service.plan_card(
        seeded, card, owner="maya", provider=planner, effort="medium", ch_ai=fake_ch(),
        analyst_provider=analyst(answer()), scope=SCOPE, as_of=None, variables={},
        today=date(2026, 10, 18)))
    types = [e.type for e in events]
    assert "plan" in types and "result" in types
    assert len(planner.requests) == 2
    assert {t.name for t in planner.requests[0]["tools"]} == set(service.PLANNER_TOOLS)
    assert "<question>\nHow is picking going?\n</question>" in \
        planner.requests[0]["messages"][-1]["content"]
    kinds = (await seeded.execute(select(InsightRun.kind, InsightRun.status))).all()
    assert sorted(kinds) == [("plan", "ok"), ("run", "ok")]
    assert await seeded.scalar(select(func.count()).select_from(ChatSession)) == 0


async def test_a_planner_that_never_saves_fails_the_plan(seeded):
    from datetime import date
    card = await seeded.get(Card, "c1")
    events = await collect(service.plan_card(
        seeded, card, owner="maya", provider=FakeProvider([text_turn("I will not.")]),
        effort="medium", ch_ai=fake_ch(), analyst_provider=analyst(), scope=SCOPE,
        as_of=None, variables={}, today=date(2026, 10, 18)))
    assert [e.data["kind"] for e in events if e.type == "error"] == ["plan"]
    await seeded.refresh(card)
    assert card.insight_binding["plan_status"] == "failed"


async def test_the_analyst_has_one_tool_and_does_not_think(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    p = analyst(answer())
    await run(seeded, card, fake_ch(), p)
    assert p.requests[0]["thinking"] is False
    assert [t.name for t in p.requests[0]["tools"]] == ["report_answer"]


async def test_an_analyst_that_replies_in_text_is_nudged_once(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    p = FakeProvider([text_turn("Picking looks fine."),
                      tool_turn(("a1", "report_answer", answer()))])
    events = await run(seeded, card, fake_ch(), p)
    assert [e for e in events if e.type == "result"]
    assert len(p.requests) == 2 and "report_answer" in p.requests[1]["messages"][-1]["content"]

    p = FakeProvider([text_turn("no"), text_turn("still no")])
    events = await run(seeded, card, fake_ch(), p, force=True)
    assert [e.data["kind"] for e in events if e.type == "error"] == ["analyst"]


def test_anthropic_forced_tool_drops_thinking():
    from app.ai.providers.anthropic_p import AnthropicProvider
    prov = AnthropicProvider(SimpleNamespace(model="m", capabilities_override={}), client=object())
    kw = prov._build_kwargs(system="s", messages=[], tools=[], effort="low",
                            tool_choice="report_answer")
    assert kw["tool_choice"] == {"type": "tool", "name": "report_answer"}
    assert "thinking" not in kw
    assert "thinking" in prov._build_kwargs(system="s", messages=[], tools=[], effort="low")


# ------------------------------------------------------------------ routes

async def test_run_without_a_plan_is_409(seeded, client):
    r = await client.post("/api/v1/cards/c1/insight/run")
    assert r.status_code == 409


async def test_a_changed_question_drops_the_plan(seeded, client):
    await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    r = await client.patch("/api/v1/cards/c1", json={"insight_binding": {
        "question": "How is picking going?", "max_age_s": 3600}})
    assert r.json()["insight_binding"]["plan_status"] == "ok"
    r = await client.patch("/api/v1/cards/c1", json={"insight_binding": {
        "question": "And receiving?", "max_age_s": 3600}})
    body = r.json()["insight_binding"]
    assert body["plan_status"] == "none" and body["plan"] is None
    r = await client.patch("/api/v1/cards/c1", json={"insight_binding": {
        "question": "x", "max_age_s": 60}})
    assert r.status_code == 422


async def test_the_questions_board_is_made_once_with_planned_cards(seeded, client):
    r = await client.post("/api/v1/boards/questions")
    assert r.status_code == 200
    cards = r.json()["cards"]
    assert [c["type"] for c in cards] == ["insight"] * 3
    for c in cards:
        b = c["insight_binding"]
        assert b["plan_status"] == "ok" and b["plan"]["steps"]
        # Only metrics that exist here (scratch_pct) survive; SQL steps always do.
        assert all(s["kind"] == "sql" or s["metric_id"] == "scratch_pct" for s in b["plan"]["steps"])
        assert all("{tenant:UInt16}" in s["sql"] for s in b["plan"]["steps"] if s["kind"] == "sql")
    again = await client.post("/api/v1/boards/questions")
    assert again.json()["id"] == r.json()["id"]
    refreshed = await client.post("/api/v1/boards/questions?refresh=true")
    versions = [c["insight_binding"]["plan"]["version"] for c in refreshed.json()["cards"]]
    assert all(v >= 3 for v in versions)            # seed version 2, bumped past it


async def test_the_worked_examples_are_seeded_once(db_session):
    from app.ai.insight.seed_cards import EXAMPLES, seed_examples
    assert await seed_examples(db_session) == len(EXAMPLES)
    assert await seed_examples(db_session) == 0


def test_the_analyst_is_told_what_a_metric_step_was_filtered_to():
    from app.ai.insight.analyst import render_steps
    text = render_steps([{"id": "arrivals", "purpose": "On time", "columns": ["value"],
                          "rows": [{"value": "25.0"}], "row_count": 1,
                          "binding": {"metric_id": "arrived_on_time_pct", "window": "1d",
                                      "filters": {"warehouse_code": "02"},
                                      "target": {"kind": "threshold"}}}])
    assert "filtered to warehouse_code=02" in text and "judged against its thresholds" in text


async def test_save_plan_refuses_a_metric_step_the_engine_rejects(seeded):
    # scratch_pct's measure is daily, so an hourly bucket cannot be read.
    import app.models.accumulator  # noqa: F401
    acc = await seeded.get(Accumulator, "scratched")
    acc.detail_level = "1d"
    await seeded.commit()
    out = await save_plan(ctx(seeded), steps=[{"id": "m", "kind": "metric", "purpose": "p",
                                               "metric_id": "scratch_pct", "window": "1d",
                                               "bucket": "1h"}])
    assert "does not evaluate" in out.get("error", ""), out


def test_now_is_the_end_of_a_past_board_date():
    from datetime import date, datetime
    from app.atlas.board_vars import board_query_params
    sql = "SELECT 1 WHERE x < {now:DateTime}"
    now = datetime(2026, 10, 18, 9, 30)
    assert board_query_params(sql, None, {}, now.date(), now=now)["now"] == now
    assert board_query_params(sql, date(2026, 10, 15), {}, now.date(), now=now)["now"] == \
        datetime(2026, 10, 15, 23, 59, 59)


# ------------------------------------------------------------------ Phase 3

async def _cap(db, tokens):
    from app.models.tenant import Tenant
    t = await db.get(Tenant, 1)
    t.insight_daily_tokens = tokens
    await db.commit()


async def test_over_the_daily_cap_a_run_serves_the_cached_answer(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    p = analyst(answer(), answer())
    await run(seeded, card, fake_ch(), p)                 # 120 tokens used (fake usage)
    await _cap(seeded, 100)
    events = await run(seeded, card, fake_ch(), p, force=True)
    result = [e for e in events if e.type == "result"][0].data
    assert result["stale"] is True and "allowance" in result["cap_note"]
    assert len(p.requests) == 1                             # no second model call


async def test_over_the_daily_cap_planning_is_refused(seeded):
    from datetime import date
    await _cap(seeded, 0)
    card = await seeded.get(Card, "c1")
    events = await collect(service.plan_card(
        seeded, card, owner="maya", provider=FakeProvider([]), effort="medium", ch_ai=fake_ch(),
        analyst_provider=analyst(), scope=SCOPE, as_of=None, variables={}, today=date(2026, 10, 18)))
    assert [e.data["kind"] for e in events if e.type == "error"] == ["cap"]


async def test_the_board_re_plans_a_failed_card_once_a_day(seeded):
    from datetime import date
    card = await seeded.get(Card, "c1")
    card.insight_binding = {**card.insight_binding, "plan_status": "failed"}
    await seeded.commit()
    kw = dict(owner="maya", effort="medium", ch_ai=fake_ch(), analyst_provider=analyst(),
              scope=SCOPE, as_of=None, variables={}, today=date(2026, 10, 18), auto=True)
    first = await collect(service.plan_card(seeded, card, provider=FakeProvider([text_turn("no")]), **kw))
    assert "auto_replan" not in [e.data.get("kind") for e in first if e.type == "error"]
    await seeded.refresh(card)
    assert card.insight_binding["auto_replan_on"] == "2026-10-18"
    second = await collect(service.plan_card(seeded, card, provider=FakeProvider([]), **kw))
    assert [e.data["kind"] for e in second if e.type == "error"] == ["auto_replan"]


async def test_the_assistant_adds_a_card_that_plans_itself(seeded):
    from app.ai.tools.insight import create_insight_card
    out = await create_insight_card(ctx(seeded), board_id="b1", title="Picking watch",
                                    question="Is picking on plan?", max_age_s=60)
    assert out["created"] == "card"
    card = await seeded.get(Card, out["card_id"])
    b = card.insight_binding
    assert card.type == "insight" and b["auto_plan"] is True and b["plan_status"] == "none"
    assert b["max_age_s"] == 300                            # raised to the minimum
    from app.ai.tools import all_tools
    assert "create_insight_card" in {t.name for t in all_tools()}


async def test_open_in_chat_starts_from_the_last_answer(seeded):
    card = await set_plan(seeded, [{"id": "s1", "kind": "sql", "purpose": "tasks", "sql": SQL_T}])
    await run(seeded, card, fake_ch(), analyst(answer()))
    sid = await service.open_in_chat(seeded, card, "maya")
    msgs = (await seeded.execute(select(ChatMessage).where(ChatMessage.session_id == sid)
                                 .order_by(ChatMessage.seq))).scalars().all()
    assert [m.role for m in msgs] == ["user", "assistant"]
    text = msgs[1].content[0]["text"]
    assert "How is picking going?" in text and "Picking is moving." in text and "v_scwt_task" in text
