"""The AI question card: planning runs and refresh runs.

* **Plan** (`plan_card`): the agent loop with a read-only tool set and the PLANNER
  section, ending when `save_plan` succeeds. Nothing is written to the chat tables;
  the trace is kept on the `insight_runs` row. A successful plan is run once at once.
* **Run** (`run_card`): the saved steps (runner.py, no model), then one analyst call
  (analyst.py), then the figure check and the status clamp (verify.py).

A cached answer is reused while it is younger than the card's `max_age_s`, per
**scope**: the board Date and variables it was computed for. `card.data` holds the
answer for the board's saved variables, so the board shows it at once; a viewer who
has changed a variable on screen gets a run of their own.

Design: docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md.
"""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timezone
from typing import AsyncIterator

from sqlalchemy import select

from app.ai.agent import Event, run_turn
from app.ai.insight import locks
from app.ai.insight.analyst import AnalystError, analyse
from app.ai.insight.runner import RunContext, known_tables, run_steps
from app.ai.insight.verify import clamp_status, verify_figures
from app.ai.prompt import PLANNER
from app.atlas.board_vars import saved_values
from app.models.atlas import Board, Card
from app.models.insight import InsightRun

RUN_BUDGET_S = 60
PLANNER_TOOLS = ["search_catalog", "describe_table", "sample_values", "find_examples",
                 "run_sql", "list_metrics", "list_measures", "preview_metric",
                 "list_board_cards", "save_plan"]
PLANNER_ROUNDS = 16
PLANNER_SQL_RETRIES = 6
KEEP_RUNS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def scope_key(as_of: date | None, variables: dict[str, str]) -> str:
    parts = [f"date={as_of.isoformat() if as_of else ''}"]
    parts += [f"{k}={v}" for k, v in sorted(variables.items()) if v]
    return ";".join(parts)


def board_scope(board: Board | None) -> tuple[date | None, dict[str, str]]:
    return saved_values(board.variables if board else None)


def _scope_text(variables: dict[str, str]) -> str:
    if not variables:
        return "No board filters: every facility and warehouse."
    return "Board filters: " + ", ".join(f"{k}={v}" for k, v in sorted(variables.items())) + "."


def _age_s(run: InsightRun) -> float:
    finished = run.finished_at or run.started_at
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    return (_now() - finished).total_seconds()


async def latest_answer(db, card: Card, key: str) -> InsightRun | None:
    plan = (card.insight_binding or {}).get("plan") or {}
    return (await db.execute(
        select(InsightRun).where(
            InsightRun.card_id == card.id, InsightRun.kind == "run",
            InsightRun.status == "ok", InsightRun.scope_key == key,
            InsightRun.plan_version == plan.get("version"))
        .order_by(InsightRun.started_at.desc()).limit(1))).scalar_one_or_none()


def is_fresh(run: InsightRun | None, max_age_s: int) -> bool:
    if run is None:
        return False
    return max_age_s == 0 or _age_s(run) < max_age_s


def _result_event(run: InsightRun, stale: bool, note: str | None = None) -> Event:
    data = {**(run.result or {}), "stale": stale}
    if note:
        data["cap_note"] = note
    return Event("result", data)


# ----------------------------------------------------------------- the daily cap

async def tokens_today(db, tenant_id: int, tz: str) -> int:
    """Model tokens (input + output) the tenant's insight runs used since local midnight."""
    from zoneinfo import ZoneInfo
    start = datetime.now(ZoneInfo(tz)).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (await db.execute(select(InsightRun.usage).where(
        InsightRun.tenant_id == tenant_id,
        InsightRun.started_at >= start.astimezone(timezone.utc)))).scalars().all()
    return sum(int((u or {}).get("input_tokens", 0)) + int((u or {}).get("output_tokens", 0))
               for u in rows)


async def over_cap(db, scope) -> str | None:
    """A sentence when the tenant has used its daily allowance, else None."""
    from app.models.tenant import Tenant
    tenant = await db.get(Tenant, scope.tenant_id)
    cap = getattr(tenant, "insight_daily_tokens", None) if tenant else None
    if cap is None:
        return None
    used = await tokens_today(db, scope.tenant_id, scope.tz)
    if used < cap:
        return None
    return (f"Today's AI question allowance is used ({used:,} of {cap:,} tokens); "
            f"answers refresh again after midnight.")


# ----------------------------------------------------------------- run

async def run_card(db, card: Card, *, scope, as_of: date | None, variables: dict[str, str],
                   today: date, ch, analyst_provider, force: bool = False,
                   session_factory=None) -> AsyncIterator[Event]:
    """Answer the card for one scope. Yields step events, then `result` or `error`,
    then `done`. Never raises for a failed step or model."""
    binding = card.insight_binding or {}
    key = scope_key(as_of, variables)
    cached = await latest_answer(db, card, key)
    if not force and is_fresh(cached, int(binding.get("max_age_s", 900))):
        yield _result_event(cached, stale=False)
        yield Event("done", {"cached": True})
        return

    try:
        async with locks.card_lock(card.id):
            if not force:
                # Another tab may have answered while this one waited for the lock.
                cached = await latest_answer(db, card, key)
                if is_fresh(cached, int(binding.get("max_age_s", 900))):
                    yield _result_event(cached, stale=False)
                    yield Event("done", {"cached": True})
                    return
            capped = await over_cap(db, scope)
            if capped:
                if cached is not None:
                    yield _result_event(cached, stale=True, note=capped)
                else:
                    yield Event.error("cap", capped)
                yield Event("done", {"cached": cached is not None})
                return
            async with locks.tenant_slot(scope.tenant_id):
                async for ev in _run_locked(db, card, scope=scope, as_of=as_of,
                                            variables=variables, today=today, ch=ch,
                                            analyst_provider=analyst_provider,
                                            session_factory=session_factory):
                    yield ev
    except locks.Busy:
        if cached is not None:
            yield _result_event(cached, stale=True)
        else:
            yield Event.error("busy", "This card is already being answered; try again shortly.")
        yield Event("done", {"cached": cached is not None})


async def _run_locked(db, card: Card, *, scope, as_of, variables, today, ch,
                      analyst_provider, session_factory) -> AsyncIterator[Event]:
    binding = dict(card.insight_binding or {})
    plan = binding.get("plan") or {}
    steps = plan.get("steps") or []
    key = scope_key(as_of, variables)
    run = InsightRun(card_id=card.id, kind="run", tenant_id=scope.tenant_id, scope_key=key,
                     plan_version=plan.get("version"), status="running", started_at=_now())
    db.add(run)
    await db.commit()
    t0 = time.monotonic()

    for s in steps:
        yield Event.step(s.get("purpose") or s["id"], "running", s["id"])

    from app.metrics.window import local_now
    rc = RunContext(scope=scope, as_of=as_of, variables=variables, today=today, ch=ch,
                    known_tables=await known_tables(db), session_factory=session_factory,
                    now=local_now(scope.tz))
    try:
        results = await asyncio.wait_for(run_steps(steps, rc, db), RUN_BUDGET_S)
    except asyncio.TimeoutError:
        results = [{"id": s["id"], "kind": s["kind"], "purpose": s.get("purpose", ""),
                    "columns": [], "rows": [], "row_count": 0, "ms": RUN_BUDGET_S * 1000,
                    "error": f"the run took longer than {RUN_BUDGET_S} s", "plan_error": False}
                   for s in steps]

    for r in results:
        label = r["purpose"] or r["id"]
        if r.get("error"):
            yield Event.step(f"{label} — {r['error'][:90]}", "error", r["id"])
        else:
            yield Event.step(f"{label} · {r['row_count']} rows · {r['ms']} ms", "done", r["id"])
    run.step_results = results

    plan_errors = [r for r in results if r.get("plan_error")]
    if plan_errors:
        msg = f"Step {plan_errors[0]['id']}: {plan_errors[0]['error']}"
        binding.update(plan_status="failed", plan_error=msg)
        card.insight_binding = binding
        async for ev in _fail(db, run, "plan", msg, t0):
            yield ev
        return
    if steps and all(r.get("error") for r in results):
        async for ev in _fail(db, run, "steps", "No step could be read: " + results[0]["error"], t0):
            yield ev
        return

    as_of_text = (as_of or today).isoformat()
    try:
        remaining = max(1.0, RUN_BUDGET_S - (time.monotonic() - t0))
        answer, usage = await asyncio.wait_for(
            analyse(analyst_provider, question=binding.get("question", ""), as_of=as_of_text,
                    scope_text=_scope_text(variables), steps=results), remaining)
    except asyncio.TimeoutError:
        async for ev in _fail(db, run, "analyst", f"The run took longer than {RUN_BUDGET_S} s.", t0):
            yield ev
        return
    except AnalystError as e:
        async for ev in _fail(db, run, "analyst", str(e), t0):
            yield ev
        return

    answer = verify_figures(answer, results, card_id=card.id)
    status, note = clamp_status(answer.get("status", "unknown"), results)
    result = {
        "status": status,
        "headline": (answer.get("headline") or "")[:140],
        "findings": (answer.get("findings") or [])[:5],
        "risks": (answer.get("risks") or [])[:3],
        "checked": [{"step": r["id"], "label": r["purpose"] or r["id"], "rows": r["row_count"],
                     "ms": r["ms"], **({"error": r["error"]} if r.get("error") else {})}
                    for r in results],
        "as_of": as_of_text,
        "computed_at": _now().isoformat(timespec="seconds"),
        "run_ms": int((time.monotonic() - t0) * 1000),
        "usage": usage,
        "status_note": note,
        "scope_key": key,
        "run_id": run.id,
    }
    run.result, run.usage, run.status, run.finished_at = result, usage, "ok", _now()
    board = await db.get(Board, card.board_id)
    saved_as_of, saved_vars = board_scope(board)
    if key == scope_key(saved_as_of, saved_vars):
        card.data = result
    if binding.get("plan_status") != "ok":
        binding.update(plan_status="ok", plan_error=None)
        card.insight_binding = binding
    await db.commit()
    await prune_runs(db, card.id)
    yield Event("result", {**result, "stale": False})
    yield Event("done", {"usage": usage, "run_id": run.id})


async def _fail(db, run: InsightRun, kind: str, message: str, t0: float) -> AsyncIterator[Event]:
    run.status, run.error, run.finished_at = "failed", message, _now()
    await db.commit()
    await prune_runs(db, run.card_id)
    yield Event.error(kind, message)
    yield Event("done", {"run_id": run.id, "run_ms": int((time.monotonic() - t0) * 1000)})


# ----------------------------------------------------------------- plan

def question_turn(question: str) -> str:
    return (f"<question>\n{question}\n</question>\n"
            "Plan the steps that answer this question, then call save_plan.")


async def plan_card(db, card: Card, *, owner: str, provider, effort: str, ch_ai,
                    analyst_provider, scope, as_of, variables, today,
                    session_factory=None, auto: bool = False) -> AsyncIterator[Event]:
    """The planning run, then the first run of the saved plan. Yields the planner's
    trace (step / text / sql / plan) and the run's events. `auto` is the board's own
    re-plan after a failed plan: at most once per card per tenant-local day."""
    binding = dict(card.insight_binding or {})
    before = int(((binding.get("plan") or {}).get("version")) or 0)
    if auto:
        if binding.get("auto_replan_on") == today.isoformat():
            yield Event.error("auto_replan", "This card was already re-planned automatically "
                                             "today; choose Re-plan to try again.")
            yield Event("done", {})
            return
        binding["auto_replan_on"] = today.isoformat()
    if binding.get("auto_plan") or auto:
        binding["auto_plan"] = False
        card.insight_binding = binding
        await db.commit()
    capped = await over_cap(db, scope)
    if capped:
        yield Event.error("cap", capped)
        yield Event("done", {})
        return
    try:
        async with locks.card_lock(card.id):
            run = InsightRun(card_id=card.id, kind="plan", tenant_id=scope.tenant_id,
                             scope_key=scope_key(as_of, variables), plan_version=None,
                             status="running", started_at=_now())
            db.add(run)
            await db.commit()
            run_id = run.id
            trace, usage, failure = [], {}, None
            async for ev in run_turn(
                    db=db, provider=provider, ch_ai=ch_ai, text=question_turn(binding.get("question", "")),
                    owner=owner, board_id=card.board_id, effort=effort,
                    max_tool_rounds=PLANNER_ROUNDS, row_limit=50,
                    max_sql_retries=PLANNER_SQL_RETRIES, tool_names=PLANNER_TOOLS,
                    behaviour=PLANNER, stop_after_tool="save_plan", persist=False,
                    extras={"card_id": card.id}):
                if ev.type == "done":
                    usage = ev.data.get("usage") or {}
                    continue
                if ev.type in ("step", "sql", "plan", "error"):
                    if ev.type != "step" or ev.data.get("status") != "running":
                        trace.append({"type": ev.type, "data": ev.data})
                if ev.type == "error":
                    failure = ev.data.get("message")
                yield ev

            run = await db.get(InsightRun, run_id)
            await db.refresh(card)
            binding = dict(card.insight_binding or {})
            version = int(((binding.get("plan") or {}).get("version")) or 0)
            saved = binding.get("plan_status") == "ok" and version > before
            run.trace, run.usage, run.finished_at = trace, usage, _now()
            if saved:
                run.status, run.plan_version = "ok", version
            else:
                message = failure or "The planner stopped without saving a plan."
                run.status, run.error = "failed", message
                binding.update(plan_status="failed", plan_error=message)
                card.insight_binding = binding
            await db.commit()
            if not saved:
                yield Event.error("plan", run.error)
                yield Event("done", {"run_id": run.id, "usage": usage})
                return

            async with locks.tenant_slot(scope.tenant_id):
                async for ev in _run_locked(db, card, scope=scope, as_of=as_of,
                                            variables=variables, today=today, ch=ch_ai,
                                            analyst_provider=analyst_provider,
                                            session_factory=session_factory):
                    yield ev
    except locks.Busy:
        yield Event.error("busy", "This card is already being planned or answered.")
        yield Event("done", {})


async def prune_runs(db, card_id: str, keep: int = KEEP_RUNS) -> int:
    """Keep the newest `keep` runs of a card."""
    ids = (await db.execute(
        select(InsightRun.id).where(InsightRun.card_id == card_id)
        .order_by(InsightRun.started_at.desc()).offset(keep))).scalars().all()
    for rid in ids:
        await db.delete(await db.get(InsightRun, rid))
    if ids:
        await db.commit()
    return len(ids)


# ----------------------------------------------------------------- open in chat

def chat_handoff(card: Card, run: InsightRun | None) -> tuple[str, str]:
    """(the user turn, the assistant turn) that open a chat about a card's last answer.
    The assistant turn carries the answer and what was checked -- with each SQL step's
    query -- so a follow-up question starts from the same facts."""
    binding = card.insight_binding or {}
    user = f"Open the AI question card \u201c{card.title}\u201d in chat."
    result = (run.result if run else None) or (card.data if isinstance(card.data, dict) else {}) or {}
    lines = [f"This is the card \u201c{card.title}\u201d. Its question: {binding.get('question', '')}"]
    if result.get("headline"):
        lines.append(f"\nLast answer ({result.get('status', 'unknown')}, as of {result.get('as_of', '?')}): "
                     f"{result['headline']}")
        for f in result.get("findings") or []:
            lines.append(f"- {f.get('text', '')}")
        for r in result.get("risks") or []:
            lines.append(f"- Risk ({r.get('severity')}): {r.get('text', '')}")
    else:
        lines.append("\nIt has no answer yet.")
    steps = (run.step_results if run else None) or []
    plan_steps = {s["id"]: s for s in ((binding.get("plan") or {}).get("steps") or [])}
    if steps or plan_steps:
        lines.append("\nWhat it checks:")
        for sid, ps in plan_steps.items():
            sr = next((x for x in steps if x.get("id") == sid), {})
            desc = f"- {sid}: {ps.get('purpose', '')}"
            if sr:
                desc += f" ({sr.get('row_count', 0)} rows{', failed: ' + sr['error'] if sr.get('error') else ''})"
            if ps.get("kind") == "metric":
                desc += f" -- metric {ps.get('metric_id')} over {ps.get('window')}"
            lines.append(desc)
            if ps.get("kind") == "sql":
                lines.append("  " + " ".join(ps.get("sql", "").split()))
    lines.append("\nAsk me about any of it, or ask for a card that shows one of these steps.")
    return user, "\n".join(lines)


async def open_in_chat(db, card: Card, owner: str) -> str:
    """A chat session seeded with the card's last answer; returns its id."""
    from app.ai.agent import append_message
    from app.models.ai_chat import ChatSession
    run = (await db.execute(
        select(InsightRun).where(InsightRun.card_id == card.id, InsightRun.kind == "run",
                                 InsightRun.status == "ok")
        .order_by(InsightRun.started_at.desc()).limit(1))).scalar_one_or_none()
    user, assistant = chat_handoff(card, run)
    session = ChatSession(owner=owner, board_id=card.board_id, title=card.title[:200])
    db.add(session)
    await db.flush()
    await append_message(db, session.id, "user", [{"type": "text", "text": user}])
    await append_message(db, session.id, "assistant", [{"type": "text", "text": assistant}])
    await db.commit()
    return session.id
