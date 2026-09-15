"""Catalogue tools: how the model finds out what exists.

At 120+ tables and ~10,000 columns, `search_catalog` is the primary entry point rather
than a fallback -- the prompt carries a table index, never columns, so anything below
table level arrives through here.

`describe_table` reads only the catalogue, never `system.columns` at request time. That
keeps it fast, keeps it unable to leak an uncatalogued or hidden table, and makes the
bootstrap the single owner of freshness. The cost is that a schema change is invisible
until the bootstrap runs again, so the output says how stale it is.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.ai.search import Hit, rank_hits, tokenize
from app.ai.tools import ToolContext, register
from app.models.ai_catalog import (
    AiCatalogColumn, AiCatalogTable, AiGlossaryTerm, AiQueryExample,
)

# Rows pulled from the database before Python ranking. Raised from the plan's 400 for
# the 120-table end state; still one cheap indexed query.
PREFILTER_LIMIT = 1500
STALE_AFTER = timedelta(days=7)


def _prefilter(column, tokens: list[str]):
    return or_(*[column.ilike(f"%{t}%") for t in tokens])


# --------------------------------------------------------------------- search

@register(
    "search_catalog",
    "Find tables, columns, glossary terms and saved query examples by keyword. "
    "Use this first when you do not already know which table holds something. "
    "Returns short references; follow up with describe_table for full column detail.",
    {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Words from the user's question."},
            "kind": {"type": "string", "enum": ["table", "column", "term", "example"],
                     "description": "Optional: restrict to one kind of result."},
            "domain": {"type": "string",
                       "enum": ["inbound", "outbound", "inventory", "master", "labour",
                                "transport", "finance", "other"],
                       "description": "Optional: restrict to one business domain."},
            "limit": {"type": "integer", "description": "Max results, default 10."},
        },
        "required": ["query"],
    },
)
async def search_catalog(ctx: ToolContext, query: str, kind: str | None = None,
                         domain: str | None = None, limit: int = 10) -> dict:
    tokens = tokenize(query)
    if not tokens:
        return {"results": [], "note": "The query had no searchable words."}

    hits: list[Hit] = []

    if kind in (None, "table"):
        stmt = (select(AiCatalogTable)
                .where(AiCatalogTable.hidden.is_(False),
                       _prefilter(AiCatalogTable.search_text, tokens))
                .limit(PREFILTER_LIMIT))
        if domain:
            stmt = stmt.where(AiCatalogTable.domain == domain)
        for t in (await ctx.db.execute(stmt)).scalars():
            context = t.description or t.grain or ""
            if t.preferred_view:
                context = f"{context} (read {t.preferred_view})".strip()
            hits.append(Hit(kind="table", ref=t.qualified, name=t.table_name,
                            label=t.qualified, context=context,
                            search_text=t.search_text or ""))

    if kind in (None, "column"):
        stmt = (select(AiCatalogColumn, AiCatalogTable)
                .join(AiCatalogTable, AiCatalogTable.id == AiCatalogColumn.table_id)
                .where(AiCatalogTable.hidden.is_(False),
                       _prefilter(AiCatalogColumn.search_text, tokens))
                .limit(PREFILTER_LIMIT))
        if domain:
            stmt = stmt.where(AiCatalogTable.domain == domain)
        for c, t in (await ctx.db.execute(stmt)).all():
            bits = [c.ch_type, c.role]
            if c.description:
                bits.append(c.description)
            if c.cast_hint:
                bits.append(f"cast: {c.cast_hint}")
            hits.append(Hit(kind="column", ref=f"{t.qualified}#{c.name}", name=c.name,
                            label=f"{t.qualified}.{c.name}", context=" · ".join(bits),
                            search_text=c.search_text or ""))

    # Glossary terms and examples carry no domain. When the caller narrows to one,
    # returning them anyway would quietly widen the search back out again.
    if kind in (None, "term") and not domain:
        stmt = (select(AiGlossaryTerm)
                .where(_prefilter(AiGlossaryTerm.search_text, tokens))
                .limit(PREFILTER_LIMIT))
        for g in (await ctx.db.execute(stmt)).scalars():
            context = g.definition
            if not g.verified:
                context += " [unverified definition]"
            hits.append(Hit(kind="term", ref=g.term, name=g.term,
                            label=g.expansion or g.term, context=context,
                            search_text=g.search_text or ""))

    if kind in (None, "example") and not domain:
        stmt = (select(AiQueryExample)
                .where(AiQueryExample.verified.is_(True),
                       _prefilter(AiQueryExample.search_text, tokens))
                .limit(PREFILTER_LIMIT))
        for ex in (await ctx.db.execute(stmt)).scalars():
            hits.append(Hit(kind="example", ref=ex.id, name=ex.question,
                            label=ex.question, context=ex.sql,
                            search_text=ex.search_text or ""))

    ranked = rank_hits(query, hits, limit=limit)
    if not ranked:
        note = ("Nothing matched. Try the business word the user used, or a column "
                "name, or search with kind='term' for an abbreviation.")
        if domain:
            note += (f" This search was restricted to the {domain} domain; drop the "
                     f"domain filter to search everything.")
        return {"results": [], "note": note}
    return {"results": [{"kind": h.kind, "ref": h.ref, "label": h.label,
                         "context": h.context} for h in ranked]}


# --------------------------------------------------------------------- describe

@register(
    "describe_table",
    "Full column detail for one table: types, roles, descriptions, cast hints and "
    "sample values, plus how the table must be read (FINAL, or a preferred view). "
    "Call this before writing SQL against a table you have not used this turn.",
    {
        "type": "object",
        "properties": {
            "database": {"type": "string"},
            "table": {"type": "string"},
        },
        "required": ["database", "table"],
    },
)
async def describe_table(ctx: ToolContext, database: str, table: str) -> dict:
    stmt = (select(AiCatalogTable)
            .options(selectinload(AiCatalogTable.columns))
            .where(AiCatalogTable.database == database,
                   AiCatalogTable.table_name == table))
    t = (await ctx.db.execute(stmt)).scalar_one_or_none()

    if t is None or t.hidden:
        known = await ctx.known_tables()
        near = _near(f"{database}.{table}", known)
        return {"error": f"No catalogued table {database}.{table}."
                         + (f" Did you mean: {', '.join(near)}?" if near else "")}

    # How to read it. This is the guidance that stops the most common wrong answer --
    # counting an append-only history as if it were current state.
    if t.preferred_view:
        how = (f"Read {t.preferred_view} instead of this table: the view already applies "
               f"FINAL and filters deleted rows.")
    elif t.needs_final:
        how = ("ReplacingMergeTree: add FINAL, or the same entity appears more than once "
               "before merges run.")
    else:
        how = "Plain table; no FINAL needed."

    out = {
        "table": t.qualified,
        "kind": t.kind,
        "domain": t.domain,
        "grain": t.grain,
        "description": t.description,
        "how_to_read": how,
        "row_count": t.row_count,
        "entity_key": t.entity_key or [],
        "time_column": t.time_column,
        "columns": [_column_out(c) for c in t.columns if c.role != "meta"],
        "meta_columns": [c.name for c in t.columns if c.role == "meta"],
    }

    if t.row_count == 0:
        out["warning"] = ("This table is empty. Say so rather than reporting zero as if "
                          "it were a business result.")

    updated = t.updated_at or t.created_at
    if updated and updated.tzinfo and datetime.now(timezone.utc) - updated > STALE_AFTER:
        out["stale_since"] = updated.date().isoformat()
    return out


def _column_out(c: AiCatalogColumn) -> dict:
    out = {"name": c.name, "type": c.ch_type, "role": c.role}
    if c.description:
        out["description"] = c.description
    if c.unit:
        out["unit"] = c.unit
    if c.cast_hint:
        # The single most useful field here: without it a text quantity sums to nothing
        # and a clock time casts to NULL.
        out["cast"] = c.cast_hint
    if c.low_cardinality and c.sample_values:
        out["values"] = c.sample_values
    return out


def _near(name: str, known: set[str], k: int = 3) -> list[str]:
    def tri(s: str) -> set[str]:
        return {s[i:i + 3] for i in range(max(len(s) - 2, 1))}
    t = tri(name.lower())
    scored = sorted(((len(t & tri(c)), c) for c in known), key=lambda x: (-x[0], x[1]))
    return [c for score, c in scored[:k] if score > 0]


# --------------------------------------------------------------------- samples

@register(
    "sample_values",
    "The distinct values of a column, most common first. Use it to find the exact code "
    "to filter on before writing a WHERE clause.",
    {
        "type": "object",
        "properties": {
            "database": {"type": "string"},
            "table": {"type": "string"},
            "column": {"type": "string"},
            "limit": {"type": "integer", "description": "Max values, default 20."},
        },
        "required": ["database", "table", "column"],
    },
)
async def sample_values(ctx: ToolContext, database: str, table: str,
                        column: str, limit: int = 20) -> dict:
    stmt = (select(AiCatalogColumn, AiCatalogTable)
            .join(AiCatalogTable, AiCatalogTable.id == AiCatalogColumn.table_id)
            .where(AiCatalogTable.database == database,
                   AiCatalogTable.table_name == table,
                   AiCatalogColumn.name == column))
    row = (await ctx.db.execute(stmt)).first()
    if row is None:
        return {"error": f"No catalogued column {database}.{table}.{column}."}
    col, tbl = row
    if tbl.hidden:
        return {"error": f"{database}.{table} is not available."}

    # The bootstrap already sampled low-cardinality columns; reuse rather than re-query.
    if col.sample_values:
        return {"column": f"{tbl.qualified}.{column}",
                "values": col.sample_values[:limit], "source": "catalogue"}

    if tbl.row_count == 0:
        return {"column": f"{tbl.qualified}.{column}", "values": [],
                "note": "The table is empty."}

    # Built here rather than by the model, so it cannot become an arbitrary query. Still
    # validated and still run as ct_ai -- the guard is not bypassed for our own SQL.
    from app.ai.sql_guard import SqlNotAllowed, validate_sql
    final = " FINAL" if tbl.needs_final else ""
    sql = (f"SELECT {col.name}, count() AS n FROM {tbl.qualified}{final} "
           f"WHERE {col.name} IS NOT NULL GROUP BY {col.name} ORDER BY n DESC "
           f"LIMIT {min(int(limit), 50)}")
    try:
        safe = validate_sql(sql, await ctx.known_tables(), max_limit=ctx.row_limit)
        result = await _run(ctx, safe.sql)
    except SqlNotAllowed as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"ClickHouse rejected the sample query: {e}"}
    return {"column": f"{tbl.qualified}.{column}",
            "values": [str(r[0]) for r in result.rows], "source": "query"}


async def _run(ctx: ToolContext, sql: str):
    import asyncio
    return await asyncio.to_thread(ctx.ch_ai, sql, {})


# --------------------------------------------------------------------- examples

@register(
    "find_examples",
    "Verified example queries for questions like this one. Prefer adapting an example "
    "to writing SQL from scratch: they encode the joins and filters this warehouse needs.",
    {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "limit": {"type": "integer", "description": "Max examples, default 5."},
        },
        "required": ["question"],
    },
)
async def find_examples(ctx: ToolContext, question: str, limit: int = 5) -> dict:
    tokens = tokenize(question)
    if not tokens:
        return {"examples": []}
    stmt = (select(AiQueryExample)
            .where(AiQueryExample.verified.is_(True),
                   _prefilter(AiQueryExample.search_text, tokens))
            .limit(PREFILTER_LIMIT))
    rows = (await ctx.db.execute(stmt)).scalars().all()
    hits = [Hit(kind="example", ref=e.id, name=e.question, label=e.question,
                context=e.sql, search_text=e.search_text or "") for e in rows]
    by_id = {e.id: e for e in rows}
    ranked = rank_hits(question, hits, limit=limit)
    return {"examples": [{"question": by_id[h.ref].question, "sql": by_id[h.ref].sql,
                          "notes": by_id[h.ref].notes} for h in ranked]}
