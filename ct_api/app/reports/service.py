"""Reports I/O: the catalogue, visibility, and running a report as `ct_ai`.

Errors map the same way /values does: a definition that cannot run, or criteria it
cannot accept, is the request's fault (422); the guard refusing the statement is 422
too, with its reason; anything else from ClickHouse is transport (503).
"""
from __future__ import annotations

import asyncio
import csv
import io
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.sql_guard import SqlNotAllowed, validate_sql
from app.metrics.tz import ZoneError, tenant_tz
from app.metrics.window import local_now
from app.models.report import Report
from app.reports import engine
from app.reports.engine import ReportError

# ct_ai's profile caps a result at 10,000 rows (clickhouse/access/ct_ai_user.sql).
EXPORT_MAX_ROWS = 10_000
OPTIONS_MAX = 500


async def known_tables(db: AsyncSession) -> set[str]:
    from app.models.ai_catalog import AiCatalogTable
    rows = (await db.execute(
        select(AiCatalogTable.database, AiCatalogTable.table_name)
        .where(AiCatalogTable.hidden.is_(False)))).all()
    return {f"{d}.{t}".lower() for d, t in rows}


def visible_to(owner: str):
    return or_(Report.visibility.in_(("system", "shared")), Report.owner == owner)


async def get_visible(db: AsyncSession, report_id: str, owner: str) -> Report:
    r = (await db.execute(select(Report).where(Report.id == report_id, visible_to(owner)))
         ).scalar_one_or_none()
    if r is None:
        raise HTTPException(404, "Report not found")
    return r


async def _today(db: AsyncSession, as_of: date | None = None):
    """The day date presets count from: the tenant's today, or a Beacon board's earlier
    Date (`as_of`). A future Date is today."""
    try:
        today = local_now(await tenant_tz(db)).date()
    except ZoneError as e:
        raise HTTPException(500, f"Tenant time zone: {e}")
    return min(as_of, today) if as_of else today


async def _execute(db: AsyncSession, ch, built: engine.Built, max_limit: int):
    try:
        safe = validate_sql(built.sql, await known_tables(db), max_limit=max_limit)
    except SqlNotAllowed as e:
        raise HTTPException(422, f"The report's query is not allowed: {e}")
    try:
        return await asyncio.to_thread(ch, safe.sql, built.params)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")


def _as_dicts(items) -> list[dict]:
    return [i.model_dump() if hasattr(i, "model_dump") else dict(i) for i in (items or [])]


async def describe(db: AsyncSession, ch, sql: str, params: list, existing_columns: list | None = None
                   ) -> list[dict]:
    """Learn a definition's output columns by running it for no rows."""
    params = _as_dicts(params)
    try:
        engine.check_definition(sql, params)
        values = engine.resolve_values(params, {}, await _today(db), for_describe=True)
        built = engine.build(sql, params, values, columns=None, sort=None, limit=0,
                             skip_filters=True)
    except ReportError as e:
        raise HTTPException(422, str(e))
    built.sql = built.sql.replace("LIMIT 1 OFFSET 0", "LIMIT 0")
    result = await _execute(db, ch, built, max_limit=1)
    columns = engine.infer_columns(result.columns, result.types, _as_dicts(existing_columns))
    try:
        engine.check_definition(sql, params, columns)
    except ReportError as e:
        raise HTTPException(422, str(e))
    return columns


async def run(db: AsyncSession, ch, report, supplied: dict[str, Any], sort: dict | None,
              offset: int, limit: int | None, as_of: date | None = None) -> dict:
    """`report` is a Report or a ReportBase (an unsaved definition being tested)."""
    params, columns = _as_dicts(report.params), _as_dicts(report.columns)
    if not columns:
        columns = await describe(db, ch, report.sql, params)
        if isinstance(report, Report):          # a seeded report learns its columns once
            report.columns = columns
            await db.commit()
    want = min(limit or report.row_limit, report.row_limit)
    sort = sort or (report.default_sort.model_dump() if hasattr(report.default_sort, "model_dump")
                    else report.default_sort)
    try:
        values = engine.resolve_values(params, supplied, await _today(db, as_of))
        built = engine.build(report.sql, params, values, columns=columns, sort=sort,
                             limit=want, offset=offset)
    except ReportError as e:
        raise HTTPException(422, str(e))
    result = await _execute(db, ch, built, max_limit=want + 1)
    index = {name: i for i, name in enumerate(result.columns)}
    shown = [c for c in columns if c["k"] in index]
    rows = [[engine.cell(r[index[c["k"]]]) for c in shown] for r in result.rows[:want]]
    return {"columns": shown, "rows": rows, "offset": offset, "limit": want,
            "has_more": len(result.rows) > want, "elapsed_ms": result.elapsed_ms,
            "applied": built.applied}


async def export_csv(db: AsyncSession, ch, report: Report, supplied: dict[str, Any],
                     sort: dict | None, as_of: date | None = None) -> tuple[str, bool]:
    """CSV text (labels as headers) and whether it stopped at EXPORT_MAX_ROWS."""
    params, columns = _as_dicts(report.params), _as_dicts(report.columns)
    if not columns:
        columns = await describe(db, ch, report.sql, params)
    try:
        values = engine.resolve_values(params, supplied, await _today(db, as_of))
        built = engine.build(report.sql, params, values, columns=columns,
                             sort=sort or report.default_sort, limit=EXPORT_MAX_ROWS - 1)
    except ReportError as e:
        raise HTTPException(422, str(e))
    result = await _execute(db, ch, built, max_limit=EXPORT_MAX_ROWS)
    index = {name: i for i, name in enumerate(result.columns)}
    shown = [c for c in columns if c["k"] in index]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([c["label"] for c in shown])
    for r in result.rows[:EXPORT_MAX_ROWS]:
        w.writerow(["" if (v := engine.cell(r[index[c["k"]]])) is None else v for c in shown])
    return buf.getvalue(), len(result.rows) >= EXPORT_MAX_ROWS


async def options(db: AsyncSession, ch, report: Report, name: str, supplied: dict[str, Any],
                  as_of: date | None = None) -> list[str]:
    """Choices for a select criterion: its fixed list, its options query, or the
    distinct values of the column it filters."""
    params = _as_dicts(report.params)
    p = next((x for x in params if x["name"] == name), None)
    if p is None or p["type"] != "select":
        raise HTTPException(404, f"{name!r} is not a select criterion of this report")
    if p.get("options"):
        return [str(o) for o in p["options"]]
    if p.get("options_sql"):
        built = engine.Built(sql=p["options_sql"], params={})
        result = await _execute(db, ch, built, max_limit=OPTIONS_MAX)
    elif p.get("column"):
        others = {k: v for k, v in supplied.items() if k != name}
        try:
            values = engine.resolve_values(params, others, await _today(db, as_of), for_describe=True)
            built = engine.build_options(report.sql, params, values, p["column"], OPTIONS_MAX)
        except ReportError as e:
            raise HTTPException(422, str(e))
        result = await _execute(db, ch, built, max_limit=OPTIONS_MAX)
    else:
        return []
    seen, out = set(), []
    for r in result.rows:
        if r and r[0] is not None and (v := str(r[0])) and v not in seen:
            seen.add(v)
            out.append(v)
    return out
