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


def _learned(columns: list[dict]) -> bool:
    """Whether the query's own columns are known. A seeded report may arrive with only
    its sparkline columns, which never come from the query."""
    return any(not c.get("series") for c in columns)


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
    await _describe_series(db, ch, params, values, columns)
    return columns


async def _describe_series(db: AsyncSession, ch, params: list[dict], values: dict,
                           columns: list[dict]) -> None:
    """Run each sparkline query for no keys and no rows, so a query that the guard or
    ClickHouse refuses, or that does not return key / bucket / value, fails the save."""
    today = await _today(db)
    for c in columns:
        spec = c.get("series")
        if not spec:
            continue
        window = engine.series_window(spec["bucket"], spec["points"], today)
        built = engine.build_series(spec, [], window, params, values, limit=0)
        try:
            await _execute(db, ch, built, max_limit=1)
        except HTTPException as e:
            raise HTTPException(422, f"Sparkline column {c['label']!r}: {e.detail}") from None


async def run(db: AsyncSession, ch, report, supplied: dict[str, Any], sort: dict | None,
              offset: int, limit: int | None, as_of: date | None = None,
              rag_column: str | None = None, only: str | None = None) -> dict:
    """`report` is a Report or a ReportBase (an unsaved definition being tested)."""
    params, columns = _as_dicts(report.params), _as_dicts(report.columns)
    if not _learned(columns):
        columns = await describe(db, ch, report.sql, params, columns)
        if isinstance(report, Report):          # a seeded report learns its columns once
            report.columns = columns
            await db.commit()
    want = min(limit or report.row_limit, report.row_limit)
    rag_first = rag_column is not None and sort is None     # the viewer has not chosen one
    sort = sort or (report.default_sort.model_dump() if hasattr(report.default_sort, "model_dump")
                    else report.default_sort)
    hidden = None
    try:
        values = engine.resolve_values(params, supplied, await _today(db, as_of))
        built = engine.build(report.sql, params, values, columns=columns, sort=sort,
                             limit=want, offset=offset, rag_column=rag_column, only=only,
                             rag_first=rag_first)
        if rag_column and only == "breached":
            hidden = engine.build(report.sql, params, values, columns=columns, sort=None, limit=0,
                                  rag_column=rag_column, count_hidden=True)
    except ReportError as e:
        raise HTTPException(422, str(e))
    result = await _execute(db, ch, built, max_limit=want + 1)
    hidden_count = None
    if hidden is not None and offset == 0:
        res = await _execute(db, ch, hidden, max_limit=1)
        hidden_count = int(res.rows[0][0]) if res.rows else 0
    page = result.rows[:want]
    index = {name: i for i, name in enumerate(result.columns)}
    series = await _page_series(db, ch, params, values, columns, index, page, as_of)
    shown = [c for c in columns if c["k"] in index or c["k"] in series.points]
    rows = [[_cell(c, r, index, series) for c in shown] for r in page]
    return {"columns": shown, "rows": rows, "offset": offset, "limit": want,
            "has_more": len(result.rows) > want, "elapsed_ms": result.elapsed_ms,
            "applied": built.applied, "series_buckets": series.buckets,
            "series_errors": series.errors, "hidden_count": hidden_count}


class _PageSeries:
    """The sparkline columns of one page: {column: {key: points}}, each column's point
    dates, and the columns whose query failed."""

    def __init__(self):
        self.points: dict[str, dict[str, list[float]]] = {}
        self.keys: dict[str, str] = {}
        self.buckets: dict[str, list[str]] = {}
        self.starts: dict[str, list] = {}
        self.errors: dict[str, str] = {}


async def _page_series(db: AsyncSession, ch, params: list[dict], values: dict,
                       columns: list[dict], index: dict[str, int], page: list,
                       as_of: date | None) -> _PageSeries:
    """One query per sparkline column for the keys on this page. A failing one leaves
    its cells empty and is reported; it never fails the report."""
    out = _PageSeries()
    specs = [c for c in columns if c.get("series") and c["series"]["key"] in index]
    if not specs:
        return out
    today = await _today(db, as_of)
    for c in specs:
        spec, k = c["series"], c["k"]
        window = engine.series_window(spec["bucket"], spec["points"], today)
        out.keys[k] = spec["key"]
        out.starts[k] = window[2]
        out.buckets[k] = [d.isoformat() for d in window[2]]
        out.points[k] = {}
        keys = sorted({str(v).strip() for r in page
                       if (v := r[index[spec["key"]]]) is not None and str(v).strip()})
        if not keys:
            continue
        built = engine.build_series(spec, keys, window, params, values)
        try:
            res = await _execute(db, ch, built, max_limit=len(keys) * spec["points"])
            out.points[k] = engine.assemble_series(res.rows, window[2])
        except HTTPException as e:
            out.errors[k] = str(e.detail)
    return out


def _cell(c: dict, row, index: dict[str, int], series: _PageSeries):
    k = c["k"]
    if k not in series.points:
        return engine.cell(row[index[k]])
    if k in series.errors:
        return None
    key = row[index[series.keys[k]]]
    if key is None or not str(key).strip():
        return []
    return series.points[k].get(str(key).strip(), [0.0] * len(series.starts[k]))


async def export_csv(db: AsyncSession, ch, report: Report, supplied: dict[str, Any],
                     sort: dict | None, as_of: date | None = None) -> tuple[str, bool]:
    """CSV text (labels as headers) and whether it stopped at EXPORT_MAX_ROWS."""
    params, columns = _as_dicts(report.params), _as_dicts(report.columns)
    if not _learned(columns):
        columns = await describe(db, ch, report.sql, params, columns)
    try:
        values = engine.resolve_values(params, supplied, await _today(db, as_of))
        built = engine.build(report.sql, params, values, columns=columns,
                             sort=sort or report.default_sort, limit=EXPORT_MAX_ROWS - 1)
    except ReportError as e:
        raise HTTPException(422, str(e))
    result = await _execute(db, ch, built, max_limit=EXPORT_MAX_ROWS)
    page = result.rows[:EXPORT_MAX_ROWS]
    index = {name: i for i, name in enumerate(result.columns)}
    series = await _page_series(db, ch, params, values, columns, index, page, as_of)
    shown = [c for c in columns if c["k"] in index or c["k"] in series.points]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([engine.series_heading(c["label"], series.starts[c["k"]]) if c["k"] in series.starts
                else c["label"] for c in shown])
    for r in page:
        w.writerow([_csv_value(_cell(c, r, index, series)) for c in shown])
    return buf.getvalue(), len(result.rows) >= EXPORT_MAX_ROWS


def _csv_value(v):
    """A sparkline's points as space-separated numbers; anything else as it is."""
    if v is None:
        return ""
    if isinstance(v, list):
        return " ".join(str(int(x)) if float(x).is_integer() else f"{x:g}" for x in v)
    return v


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
