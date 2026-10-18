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
# Donut is no longer offered (chart-types plan C7); existing donut cards still render.
CHART_TYPES = ("kpi", "line", "bar", "bullet", "heatmap", "stacked_bar")
GROUPED_TYPES = ("bar", "stacked_bar")
# A line may also take group_by (one line per group), and a bullet (one row per group).
SPLITTABLE_TYPES = ("bar", "line", "bullet", "stacked_bar")

FILTERS_SCHEMA = {
    "type": "array",
    "description": "Narrow the metric to breakdown values, e.g. warehouse 01 and section 03. "
                   "Each breakdown at most once; it must be one the metric offers "
                   "(list_metrics shows them).",
    "items": {
        "type": "object",
        "properties": {"breakdown": {"type": "string"}, "value": {"type": "string"}},
        "required": ["breakdown", "value"],
        "additionalProperties": False,
    },
}


def _filters_dict(filters: list | None) -> dict[str, str] | None:
    return {f["breakdown"]: str(f["value"]) for f in filters} if filters else None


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
                          "source": (a.source_view if a.source_kind == "view"
                                     else [s["event_type"] for s in a.event_sources or []]),
                          "value_column": a.value_column, "event_sources": a.event_sources,
                          "filter": a.filter or None, "group_by": a.group_by or [],
                          "build_status": a.build_status, "build_error": a.build_error}
                         for a in rows]}


# --------------------------------------------------------------------- writing

@register(
    "create_measure",
    "Define a new measure: an aggregate (COUNT/SUM/AVG/MIN/MAX/LAST/DISTINCT) over a "
    "field of an event type, or over a column of a ct_reporting dv_/rv_ view (pass "
    "source_view, value_column and time_column instead of event_sources), with an "
    "optional row filter. Saving builds the view ct_reporting.kv_<id>; the result says "
    "whether the build succeeded. Only create one if list_measures has nothing suitable.",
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
            "source_view": {"type": "string",
                            "description": "A ct_reporting dv_ or rv_ view, e.g. dv_shipment_line. "
                                           "Use instead of event_sources."},
            "value_column": {"type": "string",
                             "description": "Column of source_view to aggregate. Empty for COUNT."},
            "time_column": {"type": "string",
                            "description": "Date or DateTime column of source_view that places a row in time."},
        },
        "required": ["id", "display_name", "type"],
    },
    needs_write=True,
)
async def create_measure(ctx: ToolContext, id: str, display_name: str, type: str,
                         event_sources: list | None = None, filter: str = "",
                         group_by: list | None = None, source_view: str | None = None,
                         value_column: str | None = None, time_column: str | None = None) -> dict:
    acc_type = (type or "").upper()
    if acc_type == "RATE":
        return {"error": "RATE is not a measure type. A rate is a metric over two measures: "
                         "create a COUNT or SUM measure for each part, then a metric such as "
                         "'picks / labour_hours'."}
    if acc_type not in SUPPORTED_TYPES:
        return {"error": f"type must be one of {', '.join(SUPPORTED_TYPES)}."}
    if source_view:
        return await _create_view_measure(ctx, id, display_name, acc_type, source_view,
                                          value_column, time_column, filter, group_by)
    if not event_sources:
        return {"error": "event_sources cannot be empty. For a replica view, pass source_view instead."}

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
    return await _built(ctx, acc)


async def _built(ctx: ToolContext, acc: Accumulator) -> dict:
    """Build the measure's view and say how it went. Without ClickHouse access (tests,
    or a context built without a builder) the measure stays a draft."""
    out = {"created": "measure", "id": acc.id, "type": acc.type}
    if ctx.builder is None or ctx.ch_query is None:
        out["build_status"] = acc.build_status
        return out
    from app.metrics.builder import build_measure
    await build_measure(ctx.db, acc, ctx.builder, ctx.ch_query)
    out["build_status"] = acc.build_status
    if acc.build_status != "live":
        out["build_error"] = acc.build_error
        out["note"] = ("The measure is saved but its view did not build. Fix the definition, "
                       "or a metric over it will not evaluate.")
    return out


async def _create_view_measure(ctx: ToolContext, id: str, display_name: str, acc_type: str,
                               source_view: str, value_column: str | None, time_column: str | None,
                               filter: str, group_by: list | None) -> dict:
    from pydantic import ValidationError
    from app.metrics.builder import DefinitionError, validate_definition
    from app.schemas.accumulator import AccumulatorCreate

    if (await ctx.db.execute(select(Accumulator).where(Accumulator.id == id))).scalar_one_or_none():
        return {"error": f"A measure with id {id!r} already exists. Reuse it, or pick a different id."}
    try:
        data = AccumulatorCreate(id=id, display_name=display_name, type=acc_type, source_kind="view",
                                 source_view=source_view, value_column=value_column or None,
                                 time_column=time_column or "", filter=filter or "",
                                 group_by=group_by or [])
    except ValidationError as e:
        return {"error": f"The measure is not valid: {e.errors()[0]['msg']}"}
    if ctx.ch_query is None:
        return {"error": "Replica-view measures cannot be checked here. Create it in the Config UI."}
    acc = Accumulator(**data.model_dump(by_alias=True))
    try:
        await validate_definition(ctx.db, ctx.ch_query, acc)
    except DefinitionError as e:
        return {"error": f"{e}. Check the column names of {source_view} and try again."}
    ctx.db.add(acc)
    await ctx.db.commit()
    return await _built(ctx, acc)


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
                         "description": "Dimension for bar/donut, or for a line with one "
                                        "line per group. Omit for kpi."},
            "group_series": {"type": "boolean",
                             "description": "With group_by: one series per group, as a "
                                            "line card shows it. Default false (totals)."},
            "filters": FILTERS_SCHEMA,
        },
        "required": ["metric_id", "window", "bucket"],
    },
)
async def preview_metric(ctx: ToolContext, metric_id: str, window: str, bucket: str,
                         group_by: str | None = None, group_series: bool = False,
                         filters: list | None = None) -> dict:
    from app.metrics.service import compute_values
    try:
        # ch_ai_query returns a ChResult (columns + rows); the metric engine wants rows.
        # Before this adapter every preview in the running app failed with an attribute
        # error reported as "ClickHouse query failed". The ct_ai user is read-only and may
        # not change settings per query, so the query cache comes from its profile.
        def rows(sql, params=None):
            res = ctx.ch_ai(sql, params)
            return res.rows if hasattr(res, "rows") else res
        from app.tenancy import scope_for
        scope = await scope_for(ctx.db, ctx.owner)     # the assistant reads as the person asking
        out = await compute_values(ctx.db, rows, metric_id, window, bucket, group_by, cache=False,
                                   filters=_filters_dict(filters),
                                   group_series=bool(group_series and group_by), scope=scope)
    except HTTPException as e:
        return {"error": f"{e.detail}"}
    except Exception as e:
        return {"error": f"The metric could not be evaluated: {e}"}

    # A verdict, so the model does not have to infer emptiness from a list of zeros.
    if group_by and "series" in out:
        n = len(out["series"])
        out["verdict"] = f"{n} series" if n else "no groups — the query matched no rows"
    elif group_by:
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
    "Add a chart card to a board, bound to a metric. Use for kpi, line, bar, bullet, heatmap "
    "and stacked_bar. bar needs group_by (drawn across, sorted largest first); a line may "
    "take it (one line per group), and a bullet (one row per group); kpi must not. "
    "stacked_bar needs group_by and a metric that is a count or sum (its groups must add "
    "up); it shows the top 5 groups and Other. heatmap is hour of day x day: bucket 1h, a "
    "window of whole days (7d), no group_by. filters narrows any card "
    "to breakdown values. target_metric_id measures the card against another metric (a "
    "budget or plan), read the same way: a kpi shows the variance, a line a target line, "
    "a bullet a target tick. A kpi with variant 'value' is a progress card -- the number "
    "against its target metric, judged as a percentage of the plan so far today -- for a "
    "measure that resets each day or week; it needs target_metric_id.",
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
            "filters": FILTERS_SCHEMA,
            "target_metric_id": {"type": "string",
                                 "description": "Optional: the metric that is this card's target."},
            "variant": {"type": "string", "enum": ["trend", "value"],
                        "description": "kpi only: trend (default) or value, the progress card."},
            "show": {"type": "string", "enum": ["percent", "value"],
                     "description": "kpi value only: the big number as percent of target (default) or the value."},
        },
        "required": ["board_id", "type", "title", "metric_id", "window", "bucket"],
        "additionalProperties": False,
    },
    # Not strict since the KPI value card's variant / show (2026-10-18): with them the
    # strict grammar dropped target_metric_id from every call, 12 rounds running. The
    # function checks its own arguments, as create_query_card does.
    strict=False,
    needs_write=True,
)
async def bind_card(ctx: ToolContext, board_id: str, type: str, title: str,
                    metric_id: str, window: str, bucket: str,
                    group_by: str | None = None, subtitle: str | None = None,
                    good: str = "up", filters: list | None = None,
                    target_metric_id: str | None = None, variant: str | None = None,
                    show: str | None = None) -> dict:
    if type not in CHART_TYPES:
        return {"error": f"type must be one of {', '.join(CHART_TYPES)}. "
                         f"For a card over a replica table use create_query_card."}
    if type in GROUPED_TYPES and not group_by:
        return {"error": f"A {type} card needs group_by — the dimension to break the "
                         f"metric down by."}
    if type not in SPLITTABLE_TYPES and group_by:
        return {"error": f"A {type} card is a single value; remove group_by."
                if type != "heatmap" else "A heatmap's axes are hour and day; remove group_by."}
    if variant == "value" and type != "kpi":
        return {"error": "variant 'value' is a kpi card's progress style; use type kpi."}
    if variant == "value" and not target_metric_id:
        return {"error": "A progress card (variant 'value') needs target_metric_id: the plan or "
                         "budget it is measured against."}
    if type == "heatmap" and (bucket != "1h" or not window.endswith("d")):
        return {"error": "A heatmap needs bucket 1h and a window of whole days, e.g. 7d."}
    flt = _filters_dict(filters)
    if flt and len(flt) != len(filters):
        return {"error": "Each breakdown can be filtered only once."}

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
    if flt:
        binding["filters"] = flt
    if target_metric_id:
        exists = await ctx.db.scalar(select(Metric.id).where(Metric.id == target_metric_id))
        if exists is None:
            return {"error": f"Unknown target metric {target_metric_id!r}. Call list_metrics."}
        binding["target"] = {"kind": "metric", "metric_id": target_metric_id}
    if type == "bar":
        binding.update(horizontal=True, sort="desc")
    if variant == "value":
        binding.update(variant="value", show=show or "percent")

    card = Card(
        board_id=board.id, key="ai_metric", type=type, title=title, subtitle=subtitle,
        icon={"kpi": "kpi", "line": "line", "bar": "bar", "bullet": "feed", "heatmap": "grid",
              "stacked_bar": "layers"}[type],
        span=1 if type == "kpi" else 2,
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
