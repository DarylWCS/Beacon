"""GET /values — evaluate a metric formula over measures, query-time from ClickHouse.

The computation lives in app/metrics/service.py so the assistant can preview a metric
without calling its own API over HTTP. This module is now just the HTTP surface.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.clickhouse import get_ch_query
from app.db import get_db
from app.metrics.service import compute_values

router = APIRouter(prefix="/values", tags=["values"])


@router.get("")
async def get_values(
    metric: str,
    window: str,
    bucket: str,
    group_by: str | None = None,
    compare: str | None = None,
    db: AsyncSession = Depends(get_db),
    ch=Depends(get_ch_query),
):
    """`compare=last_year` adds value_ly and delta_yoy; `compare=none` suppresses them
    for a metric that has Show last year ticked."""
    return await compute_values(db, ch, metric, window, bucket, group_by, compare)
