"""Measure and metric tools: how the model builds a chart card.

Chart cards never go through generated SQL. They go through the existing semantic
layer -- measure, then metric, then a card bound to it -- so the number a card shows is
produced by the same engine that already serves /values, and the definition is reusable
and editable afterwards. Generated SQL is only for table cards and one-off questions.

Validation here is deliberately strict and the messages are written for the model:
every rejection says what to do instead, because a tool result it cannot act on costs
a whole round trip.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.ai.tools import ToolContext, register
from app.metrics.formula import FormulaError, referenced_accumulator_ids
from app.metrics.predicate import PredicateError, validate as validate_predicate
from app.metrics.sql import slug
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogColumn, AiCatalogTable
from app.models.atlas import Board, Card
from app.models.event_type import EventType
from app.models.metric import Metric

# RATE has no aggregate in app/metrics/sql.py and raises there. Rejecting it here with
# an explanation beats letting the model build a metric that fails at render time.
SUPPORTED_TYPES = ("COUNT", "SUM", "AVG", "MIN", "MAX", "LAST", "DISTINCT")
VALUE_TYPES = ("SUM", "AVG", "MIN", "MAX")
CHART_TYPES = ("kpi", "line", "bar", "donut")
GROUPED_TYPES = ("bar", "donut")


# --------------------------------------------------------------------- reading

@register(
    "list_metrics",
    "Every metric already defined, with its formula and unit. Check here before "
    "creating one: reusing an existing metric is always better than defining a duplicate.",
    {"type": "object", "properties": {}},
)
async def list_metrics(ctx: ToolContext) -> dict:
    rows = (await ctx.db.execute(select(Metric).order_by(Metric.id))).scalars().all()
    return {"metrics": [{"id": m.id, "display_name": m.display_name,
                         "formula": m.formula, "unit": m.unit,
                         "description": m.description} for m in rows]}


@register(
    "list_measures",
    "Every measure (aggregate over an event field) available to build a metric formula "
    "from. Measures are the building blocks; a metric is arithmetic over their ids.",
    {"type": "object", "properties": {}},
)
async def list_measures(ctx: ToolContext) -> dict:
    rows = (await ctx.db.execute(select(Accumulator).order_by(Accumulator.id))).scalars().all()
    return {"measures": [{"id": a.id, "display_name": a.display_name, "type": a.type,
                          "event_sources": a.event_sources, "filter": a.filter or None,
                          "group_by": a.group_by or []} for a in rows]}


# --------------------------------------------------------------------- writing

@register(
    "create_measure",
    "Define a new measure: an aggregate (COUNT/SUM/AVG/MIN/MAX/LAST/DISTINCT) over a "
    "field of an event type, with an optional row filter. Only create one if "
    "list_measures has nothing suitable.",
    {
        "type": "object",
        "properties": {
            "id": {"type": "string",
                   "description": "Stable snake_case id used in metric formulae."},
            "display_name": {"type": "string"},
            "type": {"type": "string", "enum": list(SUPPORTED_TYPES)},
            "event_sources": {
                "type": "array",
                "description": "One entry per event type feeding this measure.",
                "items": {
                    "type": "object",
                    "properties": {
                        "event_type": {"type": "string"},
                        "field": {"type": "string",
                                  "description": "Field to aggregate. Empty for COUNT."},
                    },
                    "required": ["event_type", "field"],
                },
            },
            "filter": {"type": "string",
                       "description": "Optional row filter, e.g. \"task_status = 'C'\"."},
            "group_by": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["id", "display_name", "type", "event_sources"],
    },
    needs_write=True,
)
async def create_measure(ctx: ToolContext, id: str, display_name: str, type: str,
                         event_sources: list, filter: str = "",
                         group_by: list | None = None) -> dict:
    acc_type = (type or "").upper()
    if acc_type == "RATE":
        return {"error": "RATE is not supported by the query engine yet. Use COUNT or "
                         "SUM and let the card's window express the rate."}
    if acc_type not in SUPPORTED_TYPES:
        return {"error": f"type must be one of {', '.join(SUPPORTED_TYPES)}."}
    if not event_sources:
        return {"error": "event_sources cannot be empty."}

    existing = (await ctx.db.execute(
        select(Accumulator).where(Accumulator.id == id))).scalar_one_or_none()
    if existing:
        return {"error": f"A measure with id {id!r} already exists. Reuse it, or pick "
                         f"a different id."}

    types = {t.name: t for t in (await ctx.db.execute(
        select(EventType).options(selectinload(EventType.fields)))).scalars()}

    shared: set[str] | None = None
    for src in event_sources:
        name = src.get("event_type")
        et = types.get(name)
        if et is None:
            return {"error": f"Unknown event type {name!r}. Known: "
                             f"{', '.join(sorted(types)) or 'none'}."}
        field_names = {f.name for f in et.fields}
        # predicate.validate compares against *slugged* names, because that is what the
        # compiled SQL emits -- "Pick Qty" in config is pick_qty in ClickHouse.
        slugged = {slug(f.name) for f in et.fields}
        shared = slugged if shared is None else (shared & slugged)

        field = (src.get("field") or "").strip()
        if acc_type == "COUNT":
            continue
        if not field:
            return {"error": f"{acc_type} needs a field; only COUNT may leave it empty."}
        if field not in field_names:
            return {"error": f"{name!r} has no field {field!r}. Its fields are: "
                             f"{', '.join(sorted(field_names))}."}
        if acc_type in VALUE_TYPES:
            problem = await _numeric_problem(ctx, et, field)
            if problem:
                return {"error": problem}

    if filter:
        try:
            validate_predicate(filter, shared or set())
        except PredicateError as e:
            # Verbatim: the parser's message names the offending token, which is what
            # the model needs to fix it.
            return {"error": f"The filter did not parse: {e}. Use the slugged column "
                             f"name (lowercase, underscores), e.g. task_status = 'C'."}

    acc = Accumulator(id=id, display_name=display_name, type=acc_type,
                      event_sources=event_sources, filter=filter or "",
                      group_by=group_by or [])
    ctx.db.add(acc)
    await ctx.db.commit()
    return {"created": "measure", "id": id, "type": acc_type}


async def _numeric_problem(ctx: ToolContext, event_type, field: str) -> str | None:
    """Refuse a SUM/AVG over something ClickHouse cannot aggregate.

    This is the pick_qty defect as a guard rail: a measure over a text column is
    accepted happily by the config API and then fails at render time with
    'Illegal type String of argument for aggregate function sum'.
    """
    declared = next((f.type for f in event_type.fields if f.name == field), None)
    if declared == "number":
        return None

    column = slug(field)
    table = f"{slug(event_type.name)}_raw"
    row = (await ctx.db.execute(
        select(AiCatalogColumn)
        .join(AiCatalogTable, AiCatalogTable.id == AiCatalogColumn.table_id)
        .where(AiCatalogTable.table_name == table, AiCatalogColumn.name == column)
    )).scalar_one_or_none()

    if row is None:
        return None                       # not catalogued yet; let the engine decide
    if "String" not in row.ch_type:
        return None
    hint = row.cast_hint or f"toFloat64OrNull({column})"
    return (f"{field!r} is stored as {row.ch_type} on {table}, so an aggregate over it "
            f"fails in ClickHouse. Either change the event type's field to 'number', or "
            f"ask the question with run_sql using {hint}.")


@register(
    "create_metric",
    "Define a metric: arithmetic over measure ids. Besides + - * / the formula may use "
    "IF(condition, a, b), CLAMP(x, lo, hi), MIN(...), MAX(...) and ABS(x); comparisons "
    "are allowed only inside IF's condition. "
    "Examples: 'picks_completed / labour_hours', "
    "'IF(total_lines > 0, shipped_lines / total_lines * 100, 0)', "
    "'CLAMP(100 - late_pct, 0, 100)'.",
    {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "display_name": {"type": "string"},
            "formula": {"type": "string"},
            "unit": {"type": "string"},
            "description": {"type": "string"},
        },
        "required": ["id", "display_name", "formula"],
    },
    needs_write=True,
)
async def create_metric(ctx: ToolContext, id: str, display_name: str, formula: str,
                        unit: str = "", description: str = "") -> dict:
    try:
        ids = referenced_accumulator_ids(formula)
    except FormulaError as e:
        return {"error": f"The formula did not parse: {e}. Allowed: + - * / and "
                         f"IF, CLAMP, MIN, MAX, ABS."}
    if not ids:
        return {"error": "The formula references no measures. A metric must be "
                         "arithmetic over measure ids, not a constant."}

    known = {a.id for a in (await ctx.db.execute(
        select(Accumulator).where(Accumulator.id.in_(ids)))).scalars()}
    missing = sorted(ids - known)
    if missing:
        return {"error": f"Unknown measure(s) in the formula: {', '.join(missing)}. "
                         f"Call list_measures, or create them first."}

    if (await ctx.db.execute(select(Metric).where(Metric.id == id))).scalar_one_or_none():
        return {"error": f"A metric with id {id!r} already exists."}

    ctx.db.add(Metric(id=id, display_name=display_name, formula=formula,
                      unit=unit or "", description=description or ""))
    await ctx.db.commit()
    return {"created": "metric", "id": id, "references": sorted(ids)}


# --------------------------------------------------------------------- preview

@register(
    "preview_metric",
    "Evaluate a metric over a window without creating a card. Always do this before "
    "bind_card: a metric that returns nothing produces an empty card, and it is much "
    "better to find that out here.",
    {
        "type": "object",
        "properties": {
            "metric_id": {"type": "string"},
            "window": {"type": "string", "description": "e.g. 24h, 7d, 30d."},
            "bucket": {"type": "string", "description": "e.g. 1h, 1d. Must divide window."},
            "group_by": {"type": "string",
                         "description": "Dimension for bar/donut. Omit for kpi/line."},
        },
        "required": ["metric_id", "window", "bucket"],
    },
)
async def preview_metric(ctx: ToolContext, metric_id: str, window: str, bucket: str,
                         group_by: str | None = None) -> dict:
    from app.metrics.service import compute_values
    try:
        out = await compute_values(ctx.db, ctx.ch_ai, metric_id, window, bucket, group_by)
    except HTTPException as e:
        return {"error": f"{e.detail}"}
    except Exception as e:
        return {"error": f"The metric could not be evaluated: {e}"}

    # A verdict, so the model does not have to infer emptiness from a list of zeros.
    if group_by:
        n = len(out.get("groups", {}).get("labels", []))
        out["verdict"] = f"{n} group(s)" if n else "no groups — the query matched no rows"
    else:
        value = out.get("value")
        spark = out.get("spark") or []
        if value is None:
            out["verdict"] = "value is null — check the formula for a division by zero"
        elif not any(spark):
            out["verdict"] = ("every bucket is zero — the window may predate the data, "
                              "or the measure's event stream may be empty")
        else:
            out["verdict"] = f"value {value}"
    return out


# --------------------------------------------------------------------- cards

@register(
    "bind_card",
    "Add a chart card to a board, bound to a metric. Use for kpi, line, bar and donut. "
    "bar and donut need group_by; kpi and line must not have it.",
    {
        "type": "object",
        "properties": {
            "board_id": {"type": "string"},
            "type": {"type": "string", "enum": list(CHART_TYPES)},
            "title": {"type": "string"},
            "metric_id": {"type": "string"},
            "window": {"type": "string"},
            "bucket": {"type": "string"},
            "group_by": {"type": "string"},
            "subtitle": {"type": "string"},
            "good": {"type": "string", "enum": ["up", "down"],
                     "description": "Which direction is good. Default up."},
        },
        "required": ["board_id", "type", "title", "metric_id", "window", "bucket"],
        "additionalProperties": False,
    },
    strict=True,
    needs_write=True,
)
async def bind_card(ctx: ToolContext, board_id: str, type: str, title: str,
                    metric_id: str, window: str, bucket: str,
                    group_by: str | None = None, subtitle: str | None = None,
                    good: str = "up") -> dict:
    if type not in CHART_TYPES:
        return {"error": f"type must be one of {', '.join(CHART_TYPES)}. "
                         f"For a card over a replica table use create_query_card."}
    if type in GROUPED_TYPES and not group_by:
        return {"error": f"A {type} card needs group_by — the dimension to break the "
                         f"metric down by."}
    if type not in GROUPED_TYPES and group_by:
        return {"error": f"A {type} card is a single series; remove group_by."}

    metric = (await ctx.db.execute(
        select(Metric).where(Metric.id == metric_id))).scalar_one_or_none()
    if metric is None:
        return {"error": f"Unknown metric {metric_id!r}. Call list_metrics, or create it."}

    board = (await ctx.db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == ctx.owner))).scalar_one_or_none()
    if board is None:
        return {"error": f"Unknown board {board_id!r}."}

    from app.atlas import seed
    binding = {"metric_id": metric_id, "window": window, "bucket": bucket, "good": good}
    if group_by:
        binding["group_by"] = group_by

    card = Card(
        board_id=board.id, key="ai_metric", type=type, title=title, subtitle=subtitle,
        icon={"kpi": "kpi", "line": "line", "bar": "bar", "donut": "donut"}[type],
        span=1 if type in ("kpi", "donut") else 2,
        position=max((c.position for c in board.cards), default=-1) + 1,
        data=seed.BLANK_DATA.get(type, {}),
        metric_binding=binding,
    )
    ctx.db.add(card)
    await ctx.db.commit()
    await ctx.db.refresh(card)
    return {"created": "card", "card_id": card.id, "type": card.type,
            "title": card.title, "metric_binding": binding}


@register(
    "list_board_cards",
    "The cards already on a board, with what each is bound to. Call this to resolve a "
    "follow-up like 'make that a bar chart' before creating anything new.",
    {"type": "object",
     "properties": {"board_id": {"type": "string"}},
     "required": ["board_id"]},
)
async def list_board_cards(ctx: ToolContext, board_id: str) -> dict:
    board = (await ctx.db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == ctx.owner))).scalar_one_or_none()
    if board is None:
        return {"error": f"Unknown board {board_id!r}."}
    return {"board": board.name, "cards": [
        {"card_id": c.id, "type": c.type, "title": c.title,
         "metric_binding": c.metric_binding, "has_query": bool(c.query_binding)}
        for c in sorted(board.cards, key=lambda c: c.position)]}
