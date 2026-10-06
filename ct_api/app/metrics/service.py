"""Metric evaluation for GET /values and the assistant's preview_metric.

Each measure the metric's formula uses is read from its view, ct_reporting.kv_<id>
(plan Phase 2). The formula is applied here in Python (formula.py), the same way the
DAX export applies it in Power BI. Windows are tenant-local wall-clock (window.py).

Error mapping is deliberate: a measure that is not live, a bad stored formula or an
unsupported type is a configuration problem (500); a window, bucket or breakdown the
card asked for that the measures cannot serve is the request's fault (422); anything
else from ClickHouse is transport (503). Collapsing them would report a bad definition
as the database being down.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import ddl, thresholds
from app.metrics.definition import normalise_breakdowns
from app.metrics.formula import FormulaError, evaluate, referenced_accumulator_ids
from app.metrics.sql import (
    MetricSqlError, build_grouped_sql, build_latest_bucket_sql, build_series_sql,
    build_status_sql, build_total_sql, slug,
)
from app.metrics.tz import ZoneError, tenant_tz
from app.metrics.window import (
    WindowError, bucket_count, check_grain, first_scalar, last_year_bounds, local_now,
    parse_bucket, parse_span, pct_change, to_labels, to_spark, window_bounds,
)
from app.models.accumulator import Accumulator
from app.models.metric import Metric

TOP_N = 12


def view_of(acc: Accumulator) -> str:
    return f"{ddl.REPORTING_DB}.kv_{acc.id}"


def resolve_breakdown(group_by: str, accs: list[Accumulator]) -> str:
    """The conformed column every measure exposes for `group_by`. Accepts the conformed
    name (warehouse_code) or the source field (Warehouse), compared as slugs, so cards
    bound before measure views existed keep working."""
    wanted = slug(group_by)
    names: set[str] = set()
    for a in accs:
        match = None
        for b in normalise_breakdowns(a.group_by, slug_fields=a.source_kind == "event"):
            if wanted in (slug(b.as_), slug(b.field)):
                match = b.as_
                break
        if match is None:
            raise HTTPException(422, f"breakdown {group_by!r} is not offered by measure {a.id!r}; "
                                     f"a metric can only be split by breakdowns all its measures share")
        names.add(match)
    if len(names) != 1:
        raise HTTPException(422, f"breakdown {group_by!r} means different columns in this metric's "
                                 f"measures ({', '.join(sorted(names))})")
    return names.pop()


def _local_from_utc(value, tz: str):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(ZoneInfo(tz)).replace(tzinfo=None)


async def _freshness(ch, accs: list[Accumulator], tz: str, now_local: datetime) -> dict:
    """as_of = the oldest last refresh among pre-aggregated measures (a card is only as
    fresh as its stalest part); plain views are read live, so they are as of now.
    A missing or unreadable kv__status never fails the card: freshness is then unknown."""
    sql, params = build_status_sql([a.id for a in accs], ddl.REPORTING_DB)
    try:
        rows = await asyncio.to_thread(ch, sql, params)
        rows = [r for r in rows if isinstance(r, (tuple, list)) and len(r) == 5]
    except Exception:  # noqa: BLE001
        return {"as_of": None, "age_seconds": None, "stale": False}
    preagg = [r for r in rows if r[1] == "preagg"]
    if not preagg:
        return {"as_of": now_local.isoformat(), "age_seconds": 0, "stale": False}
    times = [r[2] for r in preagg if r[2] is not None]
    ages = [int(r[3]) for r in preagg if r[3] is not None]
    as_of = _local_from_utc(min(times), tz) if times else None
    return {"as_of": as_of.isoformat() if as_of else None,
            "age_seconds": max(ages) if ages else None,
            "stale": any(bool(r[4]) for r in preagg)}


async def compute_values(db: AsyncSession, ch, metric: str, window: str, bucket: str,
                         group_by: str | None = None, compare: str | None = None,
                         cache: bool = True) -> dict:
    """`cache` adds the query-cache SETTINGS clause; pass False for a read-only ClickHouse
    user (ct_ai), which may not change settings and gets them from its profile instead."""
    try:
        span, bkt = parse_span(window), parse_bucket(bucket)
        n = bucket_count(span, bkt)
    except WindowError as e:
        raise HTTPException(422, str(e))
    if group_by is not None and not group_by.strip():
        raise HTTPException(422, "group_by must be a non-empty field name")
    if compare not in (None, "", "none", "last_year"):
        raise HTTPException(422, "compare must be last_year or none")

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
    for a in accs:
        if a.build_status != "live" and a.built_mode is None:
            raise HTTPException(500, f"Measure {a.id!r} has no live view (status: {a.build_status}"
                                     f"{' — ' + a.build_error if a.build_error else ''}). "
                                     f"Rebuild it in the Config UI.")
        try:
            check_grain(bkt, a.detail_level)
        except WindowError as e:
            raise HTTPException(422, f"{e} ({a.id})")

    try:
        tz = await tenant_tz(db)
    except ZoneError as e:
        raise HTTPException(500, f"Tenant time zone: {e}")
    now = local_now(tz)
    bounds = window_bounds(now, span, bkt)
    window_info = {"start": bounds.cur_start.isoformat(), "end": bounds.cur_end.isoformat(),
                   "timezone": tz}

    common = {"metric": m.id, "display_name": m.display_name, "unit": m.unit,
              "window": window_info, "definition_version": m.definition_version or 1}
    common.update(await _freshness(ch, list(accs), tz, now))

    if group_by is not None:
        column = resolve_breakdown(group_by, list(accs))
        return {**common, **await _grouped(m, by_id, ch, bounds, column, cache)}
    with_ly = compare == "last_year" or (compare in (None, "") and bool(m.compare_last_year))
    return {**common, **await _series(m, by_id, ch, bounds, bkt, n, window, with_ly, cache)}


async def _run(ch, sql_params):
    sql, params = sql_params
    return await asyncio.to_thread(ch, sql, params)


async def _grouped(m, by_id, ch, bounds, column, cache):
    per_acc: dict[str, dict[str, float | None]] = {}
    try:
        for aid, acc in by_id.items():
            rows = await _run(ch, build_grouped_sql(view_of(acc), acc.type, column, bounds.cur_start,
                                                    bounds.cur_end, is_snapshot=acc.is_snapshot, cache=cache))
            per_acc[aid] = {str(r[0]): r[1] for r in rows if r[0] is not None}
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    categories: set[str] = set()
    for d in per_acc.values():
        categories |= d.keys()
    scored: list[tuple[str, float]] = []
    try:
        for cat in categories:
            r = evaluate(m.formula, {aid: per_acc[aid].get(cat) for aid in by_id})
            if r is not None:
                scored.append((cat, r))
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")
    scored.sort(key=lambda x: x[1], reverse=True)
    top = scored[:TOP_N]
    return {"group_by": column,
            "groups": {"labels": [c for c, _ in top], "values": [v for _, v in top],
                       "rag": [thresholds.evaluate(v, m.thresholds) for _, v in top]}}


async def _series(m, by_id, ch, bounds, bkt, n, window, with_ly, cache):
    cur, prev, ly = {}, {}, {}
    series: dict[str, list[float]] = {}
    series_rows = None
    latest = None
    try:
        for aid, acc in by_id.items():
            view, snap = view_of(acc), acc.is_snapshot
            cur[aid] = first_scalar(await _run(ch, build_total_sql(
                view, acc.type, bounds.cur_start, bounds.cur_end, is_snapshot=snap, cache=cache)))
            prev[aid] = first_scalar(await _run(ch, build_total_sql(
                view, acc.type, bounds.prev_start, bounds.prev_end, is_snapshot=snap, cache=cache)))
            if with_ly:
                ly_start, ly_end = last_year_bounds(bounds)
                ly[aid] = first_scalar(await _run(ch, build_total_sql(
                    view, acc.type, ly_start, ly_end, is_snapshot=snap, cache=cache)))
            rows = await _run(ch, build_series_sql(view, acc.type, bkt, bounds.cur_start,
                                                   bounds.cur_end, is_snapshot=snap, cache=cache))
            series[aid] = to_spark(rows, n)
            if series_rows is None:
                series_rows = rows
            lb = await _run(ch, build_latest_bucket_sql(view, bounds.cur_end, cache=cache))
            if lb and lb[0] and isinstance(lb[0][0], datetime) and lb[0][0].year > 1970:
                latest = lb[0][0] if latest is None else max(latest, lb[0][0])
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    try:
        value = evaluate(m.formula, cur)
        value_prev = evaluate(m.formula, prev)
        spark = [evaluate(m.formula, {aid: series[aid][i] for aid in by_id}) for i in range(n)]
        value_ly = evaluate(m.formula, ly) if with_ly else None
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    delta = pct_change(value, value_prev)
    out = {
        "value": value,
        "delta": 0.0 if delta is None else delta,
        "delta_label": f"vs same point, prev {window}",
        "spark": [s if s is not None else 0.0 for s in spark],
        "bucket_labels": to_labels(series_rows, n) if series_rows is not None else [],
        "partial_last_bucket": bounds.partial,
        "latest_bucket": latest.isoformat() if latest else None,
        "rag": thresholds.evaluate(value, m.thresholds),
    }
    if with_ly:
        out["value_ly"] = value_ly
        out["delta_yoy"] = pct_change(value, value_ly)
    return out
