"""Executing a saved plan: every step, no model.

Metric steps go through `compute_values`, the function behind GET /values, so a step
reads a metric exactly as a metric card does (target, groups, thresholds, RAG). SQL
steps are re-validated with the guard on every run, as query cards are, then run as
`ct_ai` with the board's placeholders and the reader's tenant bound. Each step becomes
a small table (columns + rows of strings) the analyst reads and the figure check
searches.

A step that fails because the catalogue moved under it -- a hidden or dropped table, a
column gone, a metric deleted -- is a *plan* failure: the plan has to be rebuilt. A
timeout or any other error is only that run's problem, reported in `checked`.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select

from app.ai.sql_guard import SqlNotAllowed, validate_sql
from app.atlas.board_vars import board_query_params
from app.schemas.atlas import MAX_STEP_ROWS, TargetMetric, TargetThreshold, TargetValue, target_param

MAX_CELL_CHARS = 200
STEP_TIMEOUT_S = 10
CONCURRENCY = 4

# ClickHouse: UNKNOWN_IDENTIFIER, UNKNOWN_TABLE, UNKNOWN_DATABASE, NO_SUCH_COLUMN_IN_TABLE.
_SCHEMA_CODES = re.compile(r"\bCode:\s*(47|60|81|16)\b")


@dataclass
class RunContext:
    scope: object                   # app.tenancy.Scope
    as_of: date | None
    variables: dict[str, str]
    today: date
    ch: object                      # ch_ai_query(sql, params) -> ChResult
    known_tables: set[str]
    session_factory: object | None = None   # async_sessionmaker; None = share `db`, serially
    now: object | None = None               # tenant-local datetime for {now:DateTime}


def _cell(value) -> str:
    if isinstance(value, float):
        value = _num(value)              # two decimals, whole numbers without .0
    text = "" if value is None else str(value)
    return text[:MAX_CELL_CHARS] + "…" if len(text) > MAX_CELL_CHARS else text


def _table(columns, rows) -> tuple[list[str], list[dict]]:
    cols = [str(c) for c in columns]
    return cols, [{c: _cell(v) for c, v in zip(cols, row)} for row in rows]


async def run_sql_step(step: dict, rc: RunContext) -> dict:
    try:
        safe = validate_sql(step["sql"], rc.known_tables, max_limit=MAX_STEP_ROWS)
    except SqlNotAllowed as e:
        return {"error": str(e), "plan_error": True}
    params = board_query_params(safe.sql, rc.as_of, rc.variables, rc.today,
                                tenant=rc.scope.tenant_id, now=rc.now)
    try:
        res = await asyncio.wait_for(asyncio.to_thread(rc.ch, safe.sql, params), STEP_TIMEOUT_S)
    except asyncio.TimeoutError:
        return {"error": f"timed out after {STEP_TIMEOUT_S} s"}
    except Exception as e:  # noqa: BLE001 -- ClickHouse's message is the report
        msg = str(e)
        return {"error": f"ClickHouse rejected the query: {msg[:300]}",
                "plan_error": bool(_SCHEMA_CODES.search(msg))}
    cols, rows = _table(res.columns, res.rows)
    return {"columns": cols, "rows": rows, "row_count": len(rows), "sql": safe.sql}


def _target_of(step: dict):
    t = step.get("target")
    if not t:
        return None
    kind = t.get("kind")
    if kind == "metric":
        return TargetMetric(kind="metric", metric_id=t["metric_id"])
    if kind == "value":
        return TargetValue(kind="value", value=float(t["value"]))
    return TargetThreshold(kind="threshold")


def _num(v):
    """A metric's float to two decimals: the analyst copies numbers as they are, and a
    card should not read 0.09473389583577545."""
    if isinstance(v, float):
        v = round(v, 2)
        return int(v) if v.is_integer() else v
    return v


def metric_table(step: dict, out: dict) -> tuple[list[str], list[dict]]:
    """compute_values' answer as rows: one per group, or one for the whole metric."""
    good = step.get("good") or "up"
    unit = out.get("unit") or ""
    groups = out.get("groups")
    if step.get("group_by") and groups:
        labels = groups.get("labels") or []
        values = groups.get("values") or []
        rags = groups.get("rag") or [None] * len(labels)
        targets = groups.get("target")
        cols = [step["group_by"], "value", "unit", "rag"]
        if targets is not None:
            cols += ["target", "good"]
        rows = []
        for i, label in enumerate(labels):
            row = [label, _num(values[i]) if i < len(values) else None, unit,
                   rags[i] if i < len(rags) else None]
            if targets is not None:
                row += [_num(targets[i]) if i < len(targets) else None, good]
            rows.append(row)
        return _table(cols, rows)
    cols = ["metric", "value", "unit", "rag"]
    row = [out.get("display_name") or step.get("metric_id"), _num(out.get("value")), unit, out.get("rag")]
    if out.get("target") is not None:
        cols += ["target", "variance", "variance_pct", "good"]
        row += [_num(out.get("target")), _num(out.get("variance")), _num(out.get("variance_pct")), good]
    elif out.get("target_note"):
        cols += ["target_note"]
        row += [out["target_note"]]
    return _table(cols, [row])


async def run_metric_step(step: dict, rc: RunContext, db) -> dict:
    from app.metrics.service import compute_values

    def rows(sql, params=None):
        res = rc.ch(sql, params)
        return res.rows if hasattr(res, "rows") else res

    async def call(session):
        return await compute_values(
            session, rows, step["metric_id"], step["window"], step["bucket"],
            step.get("group_by"), cache=False, filters=step.get("filters") or None,
            scope=rc.scope, as_of=rc.as_of, board_filters=rc.variables or None,
            target=target_param(_target_of(step)))

    try:
        if rc.session_factory is not None:
            async with rc.session_factory() as session:
                out = await asyncio.wait_for(call(session), STEP_TIMEOUT_S)
        else:
            out = await asyncio.wait_for(call(db), STEP_TIMEOUT_S)
    except asyncio.TimeoutError:
        return {"error": f"timed out after {STEP_TIMEOUT_S} s"}
    except HTTPException as e:
        # 404 / 422: the metric or a breakdown is gone -- the plan no longer fits.
        return {"error": str(e.detail), "plan_error": e.status_code in (404, 422)}
    except Exception as e:  # noqa: BLE001
        return {"error": f"The metric could not be evaluated: {str(e)[:300]}"}
    cols, rows_ = metric_table(step, out)
    return {"columns": cols, "rows": rows_, "row_count": len(rows_)}


async def run_steps(steps: list[dict], rc: RunContext, db) -> list[dict]:
    """Every step, at most CONCURRENCY at once (metric steps one at a time when they
    must share `db`). Never raises: a failed step is a result with an error."""
    gate = asyncio.Semaphore(CONCURRENCY)
    shared = asyncio.Lock()

    async def one(step: dict) -> dict:
        async with gate:
            t0 = time.monotonic()
            if step["kind"] == "sql":
                out = await run_sql_step(step, rc)
            elif rc.session_factory is None:
                async with shared:
                    out = await run_metric_step(step, rc, db)
            else:
                out = await run_metric_step(step, rc, db)
            base = {"id": step["id"], "kind": step["kind"], "purpose": step.get("purpose", ""),
                    "columns": [], "rows": [], "row_count": 0, "error": None,
                    "plan_error": False, "ms": int((time.monotonic() - t0) * 1000)}
            if step["kind"] == "sql":
                base["sql"] = out.get("sql") or step.get("sql")
            else:
                base["binding"] = {k: step.get(k) for k in
                                   ("metric_id", "window", "bucket", "group_by", "filters",
                                    "target", "good") if step.get(k) is not None}
            base.update({k: v for k, v in out.items() if k != "sql"})
            return base

    return list(await asyncio.gather(*[one(s) for s in steps]))


async def known_tables(db) -> set[str]:
    from app.models.ai_catalog import AiCatalogTable
    rows = (await db.execute(
        select(AiCatalogTable.database, AiCatalogTable.table_name)
        .where(AiCatalogTable.hidden.is_(False)))).all()
    return {f"{d}.{t}".lower() for d, t in rows}
