"""SQL tools: the path for questions the semantic layer cannot express.

Chart cards go through measures and metrics (tools/metrics.py). This module is for
everything else -- a one-off question, and table cards, which have no metric shape.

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
from app.models.atlas import Board, Card

MAX_CELL_CHARS = 200          # keep one runaway cell from filling the context window
DEFAULT_REFRESH_S = 300


async def _execute(ctx: ToolContext, sql: str):
    return await asyncio.to_thread(ctx.ch_ai, sql, {})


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

    try:
        result = await _execute(ctx, safe.sql)
    except Exception as e:
        ctx.sql_retries += 1
        # The server's own message names the bad column or function; passing it through
        # verbatim is what lets the model fix the query on the next round.
        return {"error": f"ClickHouse rejected the query: {e}",
                "sql": safe.sql,
                "hint": "Call describe_table for the exact column names and casts."}

    return {
        "sql": safe.sql,
        "purpose": purpose,
        "columns": list(result.columns),
        "rows": _rows_out(result),
        "row_count": result.row_count,
        "elapsed_ms": result.elapsed_ms,
        "truncated": result.row_count >= ctx.row_limit,
    }


@register(
    "create_table_card",
    "Add a table card to a board, backed by a stored query that re-runs when the card "
    "refreshes. Run the query with run_sql first to check it. Give one column entry per "
    "column the query returns, in order.",
    {
        "type": "object",
        "properties": {
            "board_id": {"type": "string"},
            "title": {"type": "string"},
            "sql": {"type": "string"},
            "columns": {
                "type": "array",
                "description": "One per selected column, in the same order.",
                "items": {
                    "type": "object",
                    "properties": {
                        "k": {"type": "string",
                              "description": "The column name exactly as the query returns it."},
                        "label": {"type": "string", "description": "Heading shown to the user."},
                        "align": {"type": "string", "enum": ["left", "right"]},
                        "mono": {"type": "boolean",
                                 "description": "Monospace: use for ids and numbers."},
                    },
                    "required": ["k", "label"],
                    "additionalProperties": False,
                },
            },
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
        result = await _execute(ctx, safe.sql)
    except Exception as e:
        return {"error": f"The query failed, so no card was created: {e}"}

    declared = [c["k"] for c in columns]
    missing = [k for k in declared if k not in result.columns]
    if missing:
        return {"error": f"These column names are not in the result: {', '.join(missing)}. "
                         f"The query returns: {', '.join(result.columns)}."}

    binding = {"sql": safe.sql, "columns": columns, "refresh_s": int(refresh_s)}
    card = Card(
        board_id=board.id, key="ai_query", type="table", title=title, subtitle=subtitle,
        icon="table", span=2,
        position=max((c.position for c in board.cards), default=-1) + 1,
        data={"cols": columns, "rows": _rows_out(result)},
        query_binding=binding,
    )
    ctx.db.add(card)
    await ctx.db.commit()
    await ctx.db.refresh(card)

    out = {"created": "card", "card_id": card.id, "type": "table", "title": title,
           "row_count": result.row_count, "sql": safe.sql}
    if result.row_count == 0:
        out["note"] = ("The query returned no rows, so the card is empty. Tell the user "
                       "rather than leaving them to notice.")
    return out
