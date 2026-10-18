"""Tools of the AI question card (Beacon `insight` cards). Neither is offered to chat.

* `save_plan` ends the planner's turn: it checks every step and writes the plan to the
  card. A SQL step must be one the planner ran with run_sql this turn, so a plan never
  holds a query nobody has seen work.
* `report_answer` is the analyst's only tool, and the call is forced: its arguments are
  the answer. It does nothing itself; the runner reads the arguments.

Design: docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md.
"""
from __future__ import annotations

from datetime import datetime, timezone

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from app.ai.sql_guard import SqlNotAllowed, validate_sql
from app.ai.tools import ToolContext, register
from app.atlas.board_vars import TENANT_PLACEHOLDER
from app.schemas.atlas import MAX_PLAN_STEPS, MAX_STEP_ROWS, InsightStep

_STEP = TypeAdapter(InsightStep)
TENANT_FILTER = "tenant_id = {tenant:UInt16}"

_TARGET_SCHEMA = {
    "type": "object",
    "description": "metric steps: what the value is judged against. kind metric (a plan or "
                   "budget metric, with metric_id), threshold (the metric's own green rule) "
                   "or value (a fixed number, with value).",
    "properties": {
        "kind": {"type": "string", "enum": ["metric", "threshold", "value"]},
        "metric_id": {"type": "string"},
        "value": {"type": "number"},
    },
    "required": ["kind"],
}


@register(
    "save_plan",
    "Save the plan for this AI question card and finish. Call it once, after every SQL "
    "step has been run with run_sql. Each step is either a metric read (kind metric: "
    "metric_id, window, bucket, optional group_by, filters, target) or a SQL SELECT "
    "(kind sql) of at most 50 rows that computes its own comparison. Every SQL step "
    f"filters on {TENANT_FILTER}.",
    {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "minItems": 1, "maxItems": MAX_PLAN_STEPS,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string",
                               "description": "Short and unique, e.g. s1, plan_vs_picked."},
                        "kind": {"type": "string", "enum": ["metric", "sql"]},
                        "purpose": {"type": "string",
                                    "description": "One plain sentence: what this checks."},
                        "sql": {"type": "string", "description": "kind sql: the SELECT, "
                                "exactly as you ran it with run_sql."},
                        "metric_id": {"type": "string"},
                        "window": {"type": "string", "description": "e.g. 1d, 7d."},
                        "bucket": {"type": "string", "description": "e.g. 1h, 1d."},
                        "group_by": {"type": "string"},
                        "filters": {"type": "object",
                                    "additionalProperties": {"type": "string"}},
                        "target": _TARGET_SCHEMA,
                        "good": {"type": "string", "enum": ["up", "down"],
                                 "description": "metric steps: up when more is better "
                                                "(the default), down when less is."},
                    },
                    "required": ["id", "kind", "purpose"],
                },
            },
            "notes": {"type": "string",
                      "description": "Your assumptions, for the person who reads the plan."},
        },
        "required": ["steps"],
    },
    # Not strict: the steps are a union, and the function checks every one itself.
    strict=False, needs_write=True, chat=False,
)
async def save_plan(ctx: ToolContext, steps: list, notes: str | None = None) -> dict:
    from app.models.atlas import Card

    card_id = ctx.extras.get("card_id")
    if not card_id:
        return {"error": "save_plan is only available while planning an AI question card."}
    if not steps or len(steps) > MAX_PLAN_STEPS:
        return {"error": f"A plan has 1 to {MAX_PLAN_STEPS} steps; this one has {len(steps or [])}."}

    checked, problems = [], []
    for i, raw in enumerate(steps, 1):
        label = f"step {i} ({(raw or {}).get('id', '?')})"
        try:
            step = _STEP.validate_python(_clean(raw))
        except ValidationError as e:
            problems.append(f"{label}: {_first_error(e)}")
            continue
        problem = await (_check_sql(ctx, step) if step.kind == "sql" else _check_metric(ctx, step))
        if isinstance(problem, str):
            problems.append(f"{label}: {problem}")
        else:
            checked.append(problem)
    ids = [s["id"] for s in checked]
    if len(ids) != len(set(ids)):
        problems.append("step ids must be unique")
    if problems:
        return {"error": "The plan was not saved. " + " | ".join(problems)}

    card = await ctx.db.get(Card, card_id)
    if card is None:
        return {"error": "The card no longer exists."}
    binding = dict(card.insight_binding or {})
    version = int(((binding.get("plan") or {}).get("version")) or 0) + 1
    binding.update(
        plan={"version": version, "notes": notes or None, "steps": checked,
              "planned_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        plan_status="ok", plan_error=None)
    card.insight_binding = binding
    await ctx.db.commit()
    return {"saved": "plan", "version": version, "steps": len(checked)}


async def _check_sql(ctx: ToolContext, step) -> dict | str:
    try:
        safe = validate_sql(step.sql, await ctx.known_tables(), max_limit=MAX_STEP_ROWS)
    except SqlNotAllowed as e:
        return str(e)
    if safe.sql not in ctx.sql_ok:
        return "run this exact SELECT with run_sql first (it must succeed), then save it."
    if await _reads_tenant_table(ctx, safe.tables) and \
            "{" + TENANT_PLACEHOLDER + ":UInt16}" not in safe.sql:
        return (f"it reads a table with tenant_id but does not filter on it. Add "
                f"`{TENANT_FILTER}` for every such table, run it again, then save.")
    return {"id": step.id, "kind": "sql", "purpose": step.purpose, "sql": safe.sql}


async def _check_metric(ctx: ToolContext, step) -> dict | str:
    from app.models.metric import Metric
    metric = await ctx.db.get(Metric, step.metric_id)
    if metric is None:
        return f"there is no metric {step.metric_id!r} (list_metrics names them)."
    names = await metric_breakdowns(ctx.db, metric)
    for name in [step.group_by] + list((step.filters or {}).keys()):
        if name and names is not None and name not in names:
            return (f"{step.metric_id} has no breakdown {name!r}; it offers "
                    f"{', '.join(sorted(names)) or 'none'}.")
    if step.target is not None and step.target.kind == "metric" and \
            await ctx.db.get(Metric, step.target.metric_id) is None:
        return f"the target metric {step.target.metric_id!r} does not exist."
    problem = await _evaluate_metric(ctx, step)
    if problem:
        return problem
    return step.model_dump(exclude_none=True)


async def _evaluate_metric(ctx: ToolContext, step) -> str | None:
    """Read the metric once, as the card will: the metric counterpart of "run the SQL
    first". A definition the engine refuses (a bucket finer than the measure, a bad
    window) is a 4xx and refuses the step; ClickHouse being unreachable is not the
    plan's fault and does not."""
    from fastapi import HTTPException
    from app.metrics.service import compute_values
    from app.schemas.atlas import target_param
    from app.tenancy import scope_for

    def rows(sql, params=None):
        res = ctx.ch_ai(sql, params)
        return res.rows if hasattr(res, "rows") else res
    try:
        scope = await scope_for(ctx.db, ctx.owner)
        await compute_values(ctx.db, rows, step.metric_id, step.window, step.bucket, step.group_by,
                             cache=False, filters=step.filters or None, scope=scope,
                             target=target_param(step.target))
    except HTTPException as e:
        if 400 <= e.status_code < 500:
            return (f"the metric step does not evaluate: {e.detail}. Check it with "
                    f"preview_metric, fix it, then save.")
    except Exception:  # noqa: BLE001 -- unreachable ClickHouse: cannot tell, do not refuse
        return None
    return None


async def metric_breakdowns(db, metric) -> set[str] | None:
    """The breakdowns every measure of the metric shares (as GET /metrics reports them);
    None when the formula cannot be read, so the step is not refused on a technicality."""
    from app.metrics.definition import breakdown_names
    from app.metrics.formula import FormulaError, referenced_accumulator_ids
    from app.models.accumulator import Accumulator
    try:
        ids = referenced_accumulator_ids(metric.formula)
    except FormulaError:
        return None
    accs = (await db.execute(select(Accumulator).where(Accumulator.id.in_(ids)))).scalars().all()
    if not accs or len(accs) != len(ids):
        return None
    shared: set[str] | None = None
    for a in accs:
        names = breakdown_names(a.group_by, slug_fields=a.source_kind == "event")
        shared = names if shared is None else shared & names
    return shared or set()


async def _reads_tenant_table(ctx: ToolContext, tables) -> bool:
    from app.models.ai_catalog import AiCatalogColumn, AiCatalogTable
    names = {t.lower() for t in tables}
    if not names:
        return False
    rows = (await ctx.db.execute(
        select(AiCatalogTable.database, AiCatalogTable.table_name)
        .join(AiCatalogColumn, AiCatalogColumn.table_id == AiCatalogTable.id)
        .where(AiCatalogColumn.name == "tenant_id"))).all()
    return any(f"{d}.{t}".lower() in names for d, t in rows)


def _clean(raw: dict) -> dict:
    """Drop the empty optional fields a model fills in, so a SQL step with an empty
    metric_id is still a SQL step."""
    return {k: v for k, v in (raw or {}).items() if v not in (None, "", {}, [])}


def _first_error(e: ValidationError) -> str:
    err = e.errors()[0]
    where = ".".join(str(x) for x in err.get("loc", ()) if x not in ("metric", "sql"))
    return f"{where}: {err.get('msg')}" if where else str(err.get("msg"))


# ----------------------------------------------------------------- the analyst's tool

_EVIDENCE = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "step": {"type": "string", "description": "The step id."},
            "rows": {"type": "array", "items": {"type": "integer"},
                     "description": "Row numbers in that step's table (0 = first row); "
                                    "empty for the whole step."},
        },
        "required": ["step", "rows"],
        "additionalProperties": False,
    },
}

REPORT_ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["red", "amber", "green", "unknown"]},
        "headline": {"type": "string", "description": "One sentence, at most 140 characters."},
        "findings": {
            "type": "array",
            "description": "Two to five, most important first.",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "figures": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "value": {"type": "string",
                                          "description": "Copied from a step result."},
                                "unit": {"type": "string"},
                            },
                            "required": ["label", "value", "unit"],
                            "additionalProperties": False,
                        },
                    },
                    "evidence": _EVIDENCE,
                },
                "required": ["text", "figures", "evidence"],
                "additionalProperties": False,
            },
        },
        "risks": {
            "type": "array",
            "description": "Zero to three, only when the data shows one.",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "evidence": _EVIDENCE,
                },
                "required": ["text", "severity", "evidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["status", "headline", "findings", "risks"],
    "additionalProperties": False,
}


@register(
    "report_answer",
    "Give the answer card for the question: status, headline, findings with the figures "
    "behind them and the step rows they come from, and risks.",
    REPORT_ANSWER_SCHEMA,
    strict=True, chat=False,
)
async def report_answer(ctx: ToolContext, **answer) -> dict:
    return {"answered": True}


# ----------------------------------------------------------------- the chat's tool

@register(
    "create_insight_card",
    "Add an AI question card to a board: a card that keeps answering one operations "
    "question (\"is picking on plan across the DCs?\") from the data, refreshed on a "
    "schedule, with a red / amber / green status. Use it when the user wants a question "
    "watched rather than answered once. The card plans its own answer when the board "
    "shows it, so do not run the queries yourself first. max_age_s: how old an answer "
    "may get before it refreshes (300, 900 or 3600; 0 = only when asked).",
    {
        "type": "object",
        "properties": {
            "board_id": {"type": "string"},
            "title": {"type": "string", "description": "Short, at most 60 characters."},
            "question": {"type": "string", "description": "The question, as the user would ask it."},
            "max_age_s": {"type": "integer", "description": "Default 900."},
        },
        "required": ["board_id", "title", "question"],
        "additionalProperties": False,
    },
    needs_write=True,
)
async def create_insight_card(ctx: ToolContext, board_id: str, title: str, question: str,
                              max_age_s: int = 900) -> dict:
    from sqlalchemy.orm import selectinload
    from app.models.atlas import Board, Card
    from app.schemas.atlas import MIN_MAX_AGE_S

    question = (question or "").strip()
    if not question or len(question) > 400:
        return {"error": "The question must be 1 to 400 characters."}
    if max_age_s and max_age_s < MIN_MAX_AGE_S:
        max_age_s = MIN_MAX_AGE_S
    board = (await ctx.db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == ctx.owner))).scalar_one_or_none()
    if board is None:
        return {"error": f"Unknown board {board_id!r}."}
    card = Card(board_id=board.id, key="ai_insight", type="insight", title=(title or question)[:60],
                span=2, icon="sparkles", data={},
                position=max((c.position for c in board.cards), default=-1) + 1,
                insight_binding={"question": question, "max_age_s": int(max_age_s),
                                 "plan": None, "plan_status": "none", "plan_error": None,
                                 "auto_plan": True})
    ctx.db.add(card)
    await ctx.db.commit()
    await ctx.db.refresh(card)
    return {"created": "card", "card_id": card.id, "type": "insight", "title": card.title,
            "note": "The card plans its answer when the board shows it (about a minute); "
                    "tell the user it will fill in shortly."}
