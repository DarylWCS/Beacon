"""GET /values — evaluate a metric formula over measures, query-time from ClickHouse.

The computation lives in app/metrics/service.py so the assistant can preview a metric
without calling its own API over HTTP. This module is now just the HTTP surface.
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.clickhouse import get_ch_query
from app.db import get_db
from app.metrics.service import compute_values, dimension_values
from app.tenancy import Scope, current_scope

router = APIRouter(prefix="/values", tags=["values"])


def parse_filters(raw: list[str]) -> dict[str, str] | None:
    """`filter=warehouse:01` (repeatable) -> {"warehouse": "01"}. Split on the first
    colon, so a value may itself contain one."""
    out: dict[str, str] = {}
    for item in raw:
        name, sep, value = item.partition(":")
        if not sep or not name.strip() or not value.strip():
            raise HTTPException(422, f"filter must be breakdown:value, got {item!r}")
        if name.strip() in out:
            raise HTTPException(422, f"breakdown {name.strip()!r} is filtered twice")
        out[name.strip()] = value.strip()
    return out or None


@router.get("")
async def get_values(
    metric: str,
    window: str,
    bucket: str,
    group_by: str | None = None,
    compare: str | None = None,
    filter: list[str] = Query(default=[]),  # noqa: A002 -- the query parameter's name
    group_series: bool = False,
    as_of: date | None = None,
    board_filter: list[str] = Query(default=[]),
    target: str | None = None,
    stack: bool = False,
    rag_basis: str = "value",
    elapsed_target: bool = False,
    db: AsyncSession = Depends(get_db),
    ch=Depends(get_ch_query),
    scope: Scope = Depends(current_scope),
):
    """`compare=last_year` adds value_ly and delta_yoy; `compare=none` suppresses them
    for a metric that has Show last year ticked. `compare=same_weekday_4w` adds baseline
    (the same window on the same weekday, averaged over the last four weeks with data),
    baseline_weeks, baseline_series and delta_baseline; ungrouped metrics only. `filter=warehouse:01` (repeatable)
    narrows every measure to one breakdown value; `group_series=true` with group_by
    returns one series per group, for a line card. A Beacon board passes its variables:
    `as_of=YYYY-MM-DD` ends the window at that day, and `board_filter=facility:1`
    (repeatable) is a filter the metric takes only if it offers that breakdown and the
    card does not filter or group by it itself. `target=metric:<id>` | `threshold` |
    `value:<n>` adds target, target_series, variance and variance_pct; a target that
    cannot be read is null with a target_note, never an error. `stack=true` (with
    group_by) is a stacked bar: the top 5 groups per bucket plus "Other"; only for a
    metric whose groups add up (a 422 says why otherwise). A progress card adds
    `elapsed_target=true` (an additive plan target is cut to the share of today's shift
    gone: target, target_full, elapsed_share) and `rag_basis=percent_of_target` (the
    thresholds judge value / target * 100; pct_of_target)."""
    return await compute_values(db, ch, metric, window, bucket, group_by, compare,
                                filters=parse_filters(filter), group_series=group_series,
                                scope=scope, release_db=True, as_of=as_of,
                                board_filters=parse_filters(board_filter), target=target,
                                stack=stack, rag_basis=rag_basis, elapsed_target=elapsed_target)


@router.get("/dimensions")
async def get_dimension_values(
    metric: str,
    breakdown: str,
    db: AsyncSession = Depends(get_db),
    ch=Depends(get_ch_query),
    scope: Scope = Depends(current_scope),
):
    """The values one breakdown of a metric has taken recently, for a card's filter picker."""
    return await dimension_values(db, ch, metric, breakdown, scope=scope, release_db=True)
