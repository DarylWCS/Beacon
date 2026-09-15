"""Metric evaluation, callable as a function.

Extracted from app/api/routes/values.py so the assistant can preview a metric before
binding a card to it without going back out over HTTP to its own API.

Behaviour is unchanged from the route, including the error mapping, which matters:
PredicateError and MetricSqlError are configuration problems (500) while anything else
from ClickHouse is a transport problem (503). Collapsing the two would report a bad
stored filter as the database being down.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.formula import FormulaError, evaluate, referenced_accumulator_ids
from app.metrics.predicate import PredicateError, compile_filter
from app.metrics.sql import (
    MetricSqlError, build_grouped_sql, build_series_sql, build_total_sql,
)
from app.metrics.window import (
    WindowError, bucket_count, first_scalar, parse_duration, pct_change, to_labels,
    to_spark, window_bounds,
)
from app.models.accumulator import Accumulator
from app.models.metric import Metric

CH_DATABASE = "ct_events"
TOP_N = 12


def filter_sql(acc: Accumulator) -> str:
    """The measure's row filter as SQL. Validated at save time; re-parsed here."""
    return compile_filter(acc.filter or "")


async def compute_values(db: AsyncSession, ch, metric: str, window: str, bucket: str,
                         group_by: str | None = None) -> dict:
    try:
        w = parse_duration(window)
        b = parse_duration(bucket)
        n = bucket_count(w, b)
    except WindowError as e:
        raise HTTPException(422, str(e))

    if group_by is not None and not group_by.strip():
        raise HTTPException(422, "group_by must be a non-empty field name")

    m = (await db.execute(select(Metric).where(Metric.id == metric))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")

    try:
        ids = referenced_accumulator_ids(m.formula)
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    accs = (await db.execute(select(Accumulator).where(Accumulator.id.in_(ids)))).scalars().all()
    by_id = {a.id: a for a in accs}
    missing = ids - by_id.keys()
    if missing:
        raise HTTPException(500, f"Metric references unknown accumulators: {sorted(missing)}")

    now = datetime.now(timezone.utc)
    prev_start, cur_start, cur_end = window_bounds(now, w)

    if group_by is not None:
        return await _grouped(m, by_id, ch, cur_start, cur_end, group_by)
    return await _series(m, by_id, ch, prev_start, cur_start, cur_end,
                         n, int(b.total_seconds()), window)


async def _grouped(m, by_id, ch, cur_start, cur_end, group_by):
    per_acc: dict[str, dict[str, float | None]] = {}
    try:
        for aid, acc in by_id.items():
            sql_g, p_g = build_grouped_sql(acc.type, acc.event_sources, CH_DATABASE,
                                           cur_start, cur_end, group_by, filter_sql(acc))
            rows = await asyncio.to_thread(ch, sql_g, p_g)
            per_acc[aid] = {str(r[0]): r[1] for r in rows if r[0] is not None}
    except HTTPException:
        raise
    except (MetricSqlError, PredicateError) as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    categories: set[str] = set()
    for d in per_acc.values():
        categories |= d.keys()

    scored: list[tuple[str, float]] = []
    try:
        for cat in categories:
            vals = {aid: per_acc[aid].get(cat) for aid in by_id}
            r = evaluate(m.formula, vals)
            if r is not None:
                scored.append((cat, r))
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    scored.sort(key=lambda x: x[1], reverse=True)
    top = scored[:TOP_N]
    return {
        "metric": m.id, "display_name": m.display_name, "unit": m.unit,
        "groups": {"labels": [c for c, _ in top], "values": [v for _, v in top]},
    }


async def _series(m, by_id, ch, prev_start, cur_start, cur_end, n, bucket_seconds, window):
    cur_vals: dict[str, float | None] = {}
    prev_vals: dict[str, float | None] = {}
    series: dict[str, list[float]] = {}
    series_rows = None
    try:
        for aid, acc in by_id.items():
            f = filter_sql(acc)
            sql_c, p_c = build_total_sql(acc.type, acc.event_sources, CH_DATABASE,
                                         cur_start, cur_end, f)
            sql_p, p_p = build_total_sql(acc.type, acc.event_sources, CH_DATABASE,
                                         prev_start, cur_start, f)
            sql_s, p_s = build_series_sql(acc.type, acc.event_sources, CH_DATABASE,
                                          cur_start, cur_end, bucket_seconds, f)
            cur_vals[aid] = first_scalar(await asyncio.to_thread(ch, sql_c, p_c))
            prev_vals[aid] = first_scalar(await asyncio.to_thread(ch, sql_p, p_p))
            rows_s = await asyncio.to_thread(ch, sql_s, p_s)
            series[aid] = to_spark(rows_s, n)
            if series_rows is None:
                series_rows = rows_s
    except HTTPException:
        raise
    except (MetricSqlError, PredicateError) as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    try:
        value = evaluate(m.formula, cur_vals)
        value_prev = evaluate(m.formula, prev_vals)
        spark = [evaluate(m.formula, {aid: series[aid][i] for aid in by_id}) for i in range(n)]
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    delta = pct_change(value, value_prev)
    delta = 0.0 if delta is None else delta

    return {
        "metric": m.id,
        "display_name": m.display_name,
        "unit": m.unit,
        "value": value,
        "delta": delta,
        "delta_label": f"vs prev {window}",
        "spark": [s if s is not None else 0.0 for s in spark],
        "bucket_labels": to_labels(series_rows, n) if series_rows is not None else [],
    }
