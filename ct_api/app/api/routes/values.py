"""GET /values — evaluate a metric formula over accumulators, query-time from
ClickHouse _raw. Two modes: series/scalar (kpi, line) or grouped (bar, donut)."""

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.clickhouse import get_ch_query
from app.models.metric import Metric
from app.models.accumulator import Accumulator
from app.metrics.window import (
    parse_duration, bucket_count, window_bounds, to_spark, to_labels, pct_change,
    first_scalar, WindowError,
)
from app.metrics.formula import referenced_accumulator_ids, evaluate, FormulaError
from app.metrics.predicate import compile_filter, PredicateError
from app.metrics.sql import build_total_sql, build_series_sql, build_grouped_sql, MetricSqlError

router = APIRouter(prefix="/values", tags=["values"])

CH_DATABASE = "ct_events"
TOP_N = 12


def _filter_sql(acc: Accumulator) -> str:
    """The measure's row filter as SQL (validated at save time; re-parsed here)."""
    return compile_filter(acc.filter or "")


@router.get("")
async def get_values(
    metric: str,
    window: str,
    bucket: str,
    group_by: str | None = None,
    db: AsyncSession = Depends(get_db),
    ch=Depends(get_ch_query),
):
    # 1. parse + validate window/bucket
    try:
        w = parse_duration(window)
        b = parse_duration(bucket)
        n = bucket_count(w, b)
    except WindowError as e:
        raise HTTPException(422, str(e))

    if group_by is not None and not group_by.strip():
        raise HTTPException(422, "group_by must be a non-empty field name")

    # 2. load the metric
    m = (await db.execute(select(Metric).where(Metric.id == metric))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")

    # 3. parse the formula -> referenced accumulator ids
    try:
        ids = referenced_accumulator_ids(m.formula)
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    # 4. load the accumulators; every referenced id must exist
    accs = (await db.execute(select(Accumulator).where(Accumulator.id.in_(ids)))).scalars().all()
    by_id = {a.id: a for a in accs}
    missing = ids - by_id.keys()
    if missing:
        raise HTTPException(500, f"Metric references unknown accumulators: {sorted(missing)}")

    now = datetime.now(timezone.utc)
    prev_start, cur_start, cur_end = window_bounds(now, w)

    if group_by is not None:
        return await _grouped(m, by_id, ch, cur_start, cur_end, group_by)
    return await _series(m, by_id, ch, prev_start, cur_start, cur_end, n, int(b.total_seconds()), window)


async def _grouped(m: Metric, by_id: dict[str, Accumulator], ch, cur_start, cur_end, group_by):
    per_acc: dict[str, dict[str, float | None]] = {}
    try:
        for aid, acc in by_id.items():
            sql_g, p_g = build_grouped_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end, group_by,
                                           _filter_sql(acc))
            rows = await asyncio.to_thread(ch, sql_g, p_g)
            per_acc[aid] = {str(r[0]): r[1] for r in rows if r[0] is not None}
    except HTTPException:
        raise
    except (MetricSqlError, PredicateError) as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:  # ClickHouse unreachable / bad group_by column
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


async def _series(m: Metric, by_id: dict[str, Accumulator], ch, prev_start, cur_start, cur_end, n, bucket_seconds, window):
    cur_vals: dict[str, float | None] = {}
    prev_vals: dict[str, float | None] = {}
    series: dict[str, list[float]] = {}
    series_rows = None
    try:
        for aid, acc in by_id.items():
            f = _filter_sql(acc)
            sql_c, p_c = build_total_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end, f)
            sql_p, p_p = build_total_sql(acc.type, acc.event_sources, CH_DATABASE, prev_start, cur_start, f)
            sql_s, p_s = build_series_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end, bucket_seconds, f)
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
    except Exception as e:  # ClickHouse unreachable / query error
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
