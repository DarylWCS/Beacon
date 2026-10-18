"""SQL tools: the path for questions the semantic layer cannot express.

Cards over business events go through measures and metrics (tools/metrics.py). This
module is for everything else -- a one-off question, and query cards: a stored SELECT
behind a card of any type, which is how the replica tables (ct.*, ct_master.*) reach a
chart. app/atlas/query_shapes.py turns the result into the card's data.

Three things make generated SQL safe enough to run:

* `sql_guard.validate_sql` refuses anything that is not a single bounded SELECT over a
  catalogued table;
* the `ct_ai` ClickHouse user can only read three databases and cannot write at all;
* the statement is returned to the user alongside the answer, so a wrong query is
  visible rather than hidden behind a confident number.

A ClickHouse error is handed back to the model as a readable message rather than
raised. That is the whole point of the retry budget: the first query often has a wrong
column name, and the server's own error is the best correction signal available.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.ai.sql_guard import SqlNotAllowed, validate_sql
from app.ai.tools import ToolContext, register
from app.atlas.board_vars import board_query_params, saved_values
from app.models.atlas import Board, Card

MAX_CELL_CHARS = 200          # keep one runaway cell from filling the context window
DEFAULT_REFRESH_S = 300


async def _board_params(ctx: ToolContext, sql: str, board: Board | None) -> dict:
    """Values for the query's board placeholders ({facility:String}, {date:Date}, ...):
    the board's saved variables, as a query card on it would get them."""
    if "{" not in sql:
        return {}
    from app.metrics.tz import tenant_tz
    from app.metrics.window import local_now

    as_of, values = saved_values(board.variables if board else None)
    now = local_now(await tenant_tz(ctx.db))
    return board_query_params(sql, as_of, values, now.date(), tenant=await _tenant_of(ctx), now=now)


async def _tenant_of(ctx: ToolContext) -> int | None:
    """The asking user's tenant, for {tenant:UInt16}; None (reads nothing) without one."""
    from fastapi import HTTPException
    from app.tenancy import scope_for
    try:
        return (await scope_for(ctx.db, ctx.owner)).tenant_id
    except HTTPException:
        return None


async def _execute(ctx: ToolContext, sql: str, params: dict | None = None):
    return await asyncio.to_thread(ctx.ch_ai, sql, params or {})


def _rows_out(result) -> list[dict]:
    """Rows as dicts keyed by column name, stringified and truncated.

    Dicts rather than tuples because the model has to map columns to a card definition
    afterwards, and positional data makes that an easy mistake to get wrong.
    """
    out = []
    for row in result.rows:
        item = {}
        for name, value in zip(result.columns, row):
            text = "" if value is None else str(value)
            item[name] = text[:MAX_CELL_CHARS] + "…" if len(text) > MAX_CELL_CHARS else text
        out.append(item)
    return out


@register(
    "run_sql",
    "Run a read-only ClickHouse SELECT and get the rows back. Use it to answer a "
    "question, or to check a query before putting it on a card. "
    "Rules: one SELECT (or WITH ... SELECT); every table fully qualified as "
    "database.table; add FINAL on a ReplacingMergeTree or read the view the catalogue "
    "names instead; use a column's cast hint when it has one. A row limit is applied "
    "automatically.",
    {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "The SELECT to run."},
            "purpose": {"type": "string",
                        "description": "One line on what this answers, shown to the user."},
        },
        "required": ["sql", "purpose"],
    },
)
async def run_sql(ctx: ToolContext, sql: str, purpose: str = "") -> dict:
    if ctx.sql_retries >= ctx.max_sql_retries:
        return {"error": f"Already tried {ctx.sql_retries} queries this turn without "
                         f"success. Stop and tell the user what is unclear, or ask "
                         f"them which table you should be reading."}

    try:
        safe = validate_sql(sql, await ctx.known_tables(), max_limit=ctx.row_limit)
    except SqlNotAllowed as e:
        ctx.sql_retries += 1
        return {"error": str(e)}

    board = await ctx.db.get(Board, ctx.board_id) if ctx.board_id and "{" in safe.sql else None
    # (_board_params binds {tenant} and the date placeholders even with no board.)
    try:
        result = await _execute(ctx, safe.sql, await _board_params(ctx, safe.sql, board))
    except Exception as e:
        ctx.sql_retries += 1
        # The server's own message names the bad column or function; passing it through
        # verbatim is what lets the model fix the query on the next round.
        return {"error": f"ClickHouse rejected the query: {e}",
                "sql": safe.sql,
                "hint": "Call describe_table for the exact column names and casts."}

    ctx.sql_ok[safe.sql] = result.row_count
    return {
        "sql": safe.sql,
        "purpose": purpose,
        "columns": list(result.columns),
        "rows": _rows_out(result),
        "row_count": result.row_count,
        "elapsed_ms": result.elapsed_ms,
        "truncated": result.row_count >= ctx.row_limit,
    }


_COLUMNS_SCHEMA = {
    "type": "array",
    "description": "One per selected column, in the same order. Required for a table card; "
                   "for a chart it only supplies headings and series names.",
    "items": {
        "type": "object",
        "properties": {
            "k": {"type": "string",
                  "description": "The column name exactly as the query returns it."},
            "label": {"type": "string", "description": "Heading shown to the user."},
            "align": {"type": "string", "enum": ["left", "right"]},
            "mono": {"type": "boolean",
                     "description": "Monospace: use for ids and numbers."},
            "type": {"type": "string", "enum": ["spark"],
                     "description": "spark: the column is an Array of numbers, oldest first "
                                    "(e.g. arrayMap(x -> x.2, arraySort(groupArray((day, value))))), "
                                    "drawn as a small chart. Never build a chart out of text "
                                    "characters."},
            "spark_style": {"type": "string", "enum": ["line", "bar"],
                            "description": "With type spark: line (default) or one bar per point."},
        },
        "required": ["k", "label"],
        "additionalProperties": False,
    },
}


async def _create_query_card(ctx: ToolContext, board_id: str, title: str, sql: str, type: str,
                             columns: list | None, shape: dict | None, subtitle: str | None,
                             refresh_s: int) -> dict:
    from app.atlas.query_shapes import OFFERED_CHART_TYPES, ShapeError, shape_result

    offered = OFFERED_CHART_TYPES + ("table",)
    if type not in offered:
        return {"error": f"type must be one of {', '.join(offered)}."}
    columns = columns or []

    board = (await ctx.db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == ctx.owner))).scalar_one_or_none()
    if board is None:
        return {"error": f"Unknown board {board_id!r}."}

    try:
        safe = validate_sql(sql, await ctx.known_tables(), max_limit=ctx.row_limit)
    except SqlNotAllowed as e:
        return {"error": str(e)}

    # Run it once before persisting: a card that fails on first render is worse than a
    # tool error, because the user sees it and the model does not.
    try:
        result = await _execute(ctx, safe.sql, await _board_params(ctx, safe.sql, board))
    except Exception as e:
        return {"error": f"The query failed, so no card was created: {e}"}

    declared = [c["k"] for c in columns]
    missing = [k for k in declared if k not in result.columns]
    if missing:
        return {"error": f"These column names are not in the result: {', '.join(missing)}. "
                         f"The query returns: {', '.join(result.columns)}."}

    if type == "table" and not columns:
        # create_query_card carries no column list; a table shows every returned column.
        columns = [{"k": c, "label": c} for c in result.columns]

    rows = [dict(zip(result.columns, row)) for row in result.rows]
    try:
        # A table with a RAG column is an exception table: breached rows only, to start.
        only = "breached" if type == "table" and (shape or {}).get("rag") else None
        data = shape_result(type, list(result.columns), rows, shape, columns or None, only=only)
    except ShapeError as e:
        return {"error": f"The result does not fit a {type} card, so no card was created: {e}"}

    binding = {"sql": safe.sql, "columns": columns, "refresh_s": int(refresh_s)}
    if only:
        binding["only"] = only
    if shape:
        binding["shape"] = shape
    card = Card(
        board_id=board.id, key="ai_query", type=type, title=title, subtitle=subtitle,
        icon={"kpi": "kpi", "line": "line", "bar": "bar", "bullet": "feed", "heatmap": "grid",
              "stacked_bar": "layers", "waterfall": "bar", "table": "table"}[type],
        span=1 if type == "kpi" else 2,
        position=max((c.position for c in board.cards), default=-1) + 1,
        # Seeded so the card renders immediately rather than waiting for its first refresh.
        data=data,
        query_binding=binding,
    )
    ctx.db.add(card)
    await ctx.db.commit()
    await ctx.db.refresh(card)

    out = {"created": "card", "card_id": card.id, "type": type, "title": title,
           "row_count": result.row_count, "sql": safe.sql}
    if result.row_count == 0:
        out["note"] = ("The query returned no rows, so the card is empty. Tell the user "
                       "rather than leaving them to notice.")
    return out


@register(
    "create_query_card",
    "Add a card of any type (kpi, line, bar, bullet, heatmap, stacked_bar, waterfall, table) to "
    "a board, "
    "backed by a stored "
    "ClickHouse query that re-runs when the card refreshes. Use it when the data lives in "
    "a replica table rather than an event type. Run the query with run_sql first. Shape "
    "the SELECT by convention: first column the label (date/bucket/category), then one "
    "numeric column per series; a kpi is one row, or an ordered series whose last row is "
    "the current value and the rest the sparkline. Name label/value columns only when the "
    "convention would read the result wrongly. A table card shows every returned column; "
    "use create_table_card to control its headings. To follow the board's variables, "
    "use placeholders: {facility:String} etc. ('' when unset, so write "
    "({facility:String} = '' OR facility = {facility:String})) and {date:Date} "
    "(the board's Date, else today).",
    {
        "type": "object",
        "properties": {
            "board_id": {"type": "string"},
            "title": {"type": "string"},
            "type": {"type": "string", "enum": ["kpi", "line", "bar", "bullet", "heatmap",
                                                "stacked_bar", "waterfall", "table"]},
            "total_rows": {"type": "array", "items": {"type": "string"},
                           "description": "waterfall: the step labels drawn as totals (default: the last row)."},
            "column_column": {"type": "string",
                              "description": "heatmap: the column-axis column (label_column is the rows)."},
            "rag_column": {"type": "string",
                           "description": "table: a column holding red/amber/green; the card shows "
                                          "only red and amber rows, red first."},
            "target_column": {"type": "string",
                              "description": "A column holding the target per row: kpi variance, "
                                             "line target line, bullet tick."},
            "target_value": {"type": "number", "description": "Or a fixed target."},
            "sql": {"type": "string"},
            "label_column": {"type": "string",
                             "description": "Label / x-axis / segment-name column, if not the first."},
            "value_columns": {"type": "array", "items": {"type": "string"},
                              "description": "Series columns in order, if not every numeric column; a kpi uses the first."},
            "previous_column": {"type": "string",
                                "description": "kpi: column holding the comparison value for the delta."},
            "unit": {"type": "string", "description": "kpi unit suffix, e.g. 'units', '%'."},
            "good": {"type": "string", "enum": ["up", "down"],
                     "description": "kpi: which direction is good. Default up."},
            "variant": {"type": "string", "enum": ["trend", "value"],
                        "description": "kpi: value is the progress card (the number against "
                                       "target_column / target_value, a bar to 100%)."},
            "show": {"type": "string", "enum": ["percent", "value"],
                     "description": "kpi value: the big number as percent of target (default) or the value."},
            "subtitle": {"type": "string"},
            "refresh_s": {"type": "integer",
                          "description": "Seconds between refreshes. Default 300."},
        },
        "required": ["board_id", "title", "type", "sql"],
        "additionalProperties": False,
    },
    # Not strict: with the other two strict tools this schema tripped the API's combined
    # grammar budget ("Schema is too complex"). The function checks its own arguments.
    strict=False,
    needs_write=True,
)
async def create_query_card(ctx: ToolContext, board_id: str, title: str, type: str, sql: str,
                            label_column: str | None = None, value_columns: list | None = None,
                            previous_column: str | None = None, unit: str | None = None,
                            good: str | None = None, subtitle: str | None = None,
                            refresh_s: int = DEFAULT_REFRESH_S, target_column: str | None = None,
                            target_value: float | None = None, column_column: str | None = None,
                            rag_column: str | None = None, total_rows: list | None = None,
                            variant: str | None = None, show: str | None = None) -> dict:
    if variant == "value" and (type != "kpi" or not (target_column or target_value is not None)):
        return {"error": "variant 'value' is a kpi card measured against target_column or target_value."}
    shape = {k: v for k, v in {"label": label_column, "values": value_columns,
                               "previous": previous_column, "unit": unit, "good": good,
                               "target": target_column, "column": column_column,
                               "rag": rag_column, "total_rows": total_rows,
                               "variant": variant if variant == "value" else None,
                               "show": show if variant == "value" else None}.items() if v}
    if target_value is not None:
        shape["target_value"] = target_value
    if type == "bar":
        shape.update(horizontal=True, sort="desc")
    return await _create_query_card(ctx, board_id, title, sql, type, None, shape or None,
                                    subtitle, refresh_s)


@register(
    "create_table_card",
    "Add a table card to a board, backed by a stored query that re-runs when the card "
    "refreshes. Run the query with run_sql first to check it. Give one column entry per "
    "column the query returns, in order. (create_query_card with type 'table' does the "
    "same and also makes kpi/line/bar/bullet cards.)",
    {
        "type": "object",
        "properties": {
            "board_id": {"type": "string"},
            "title": {"type": "string"},
            "sql": {"type": "string"},
            "columns": _COLUMNS_SCHEMA,
            "subtitle": {"type": "string"},
            "refresh_s": {"type": "integer",
                          "description": "Seconds between refreshes. Default 300."},
        },
        "required": ["board_id", "title", "sql", "columns"],
        "additionalProperties": False,
    },
    strict=True,
    needs_write=True,
)
async def create_table_card(ctx: ToolContext, board_id: str, title: str, sql: str,
                            columns: list, subtitle: str | None = None,
                            refresh_s: int = DEFAULT_REFRESH_S) -> dict:
    if not columns:
        return {"error": "columns cannot be empty: give one entry per selected column."}
    return await _create_query_card(ctx, board_id, title, sql, "table", columns, None,
                                    subtitle, refresh_s)
