import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.app_setting import AppSetting, CDC_SOURCE_KEY, EVENT_CH_KEY, QUERY_CH_KEY
from app.models.connection import Connection
from app.schemas.app_setting import (
    CdcSourceConnectionResponse,
    CdcSourceConnectionUpdate,
    EventClickhouseConnectionResponse,
    EventClickhouseConnectionUpdate,
    QueryClickhouseConnectionResponse,
    QueryClickhouseConnectionUpdate,
    TenantTimezoneResponse,
    TenantTimezoneUpdate,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["settings"])


async def _current(db: AsyncSession, key: str = EVENT_CH_KEY) -> EventClickhouseConnectionResponse:
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == key)
    )).scalar_one_or_none()
    if not row or not row.value:
        return EventClickhouseConnectionResponse()
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if not conn:
        return EventClickhouseConnectionResponse()
    return EventClickhouseConnectionResponse(
        connection_id=conn.id, connection_name=conn.name, conn_type=conn.conn_type,
    )


@router.get("/event-clickhouse-connection", response_model=EventClickhouseConnectionResponse)
async def get_event_clickhouse_connection(db: AsyncSession = Depends(get_db)):
    return await _current(db)


@router.put("/event-clickhouse-connection", response_model=EventClickhouseConnectionResponse)
async def set_event_clickhouse_connection(
    data: EventClickhouseConnectionUpdate,
    db: AsyncSession = Depends(get_db),
):
    if data.connection_id:
        conn = (await db.execute(
            select(Connection).where(Connection.id == data.connection_id)
        )).scalar_one_or_none()
        if not conn:
            raise HTTPException(422, "connection_id does not exist")
        if not conn.enabled:
            raise HTTPException(422, "connection is disabled")
        if conn.conn_type != "clickhouse":
            raise HTTPException(422, "connection is not a clickhouse connection")

    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one_or_none()
    if row is None:
        db.add(AppSetting(key=EVENT_CH_KEY, value=(data.connection_id or None)))
    else:
        row.value = data.connection_id or None
    await db.commit()

    # Push the new target into this process's /values ClickHouse client.
    try:
        from app.event_connection import refresh_event_clickhouse
        await refresh_event_clickhouse(db)
    except Exception:
        logger.exception("Failed to refresh /values ClickHouse client after settings change")

    return await _current(db)


@router.get("/query-clickhouse-connection", response_model=QueryClickhouseConnectionResponse)
async def get_query_clickhouse_connection(db: AsyncSession = Depends(get_db)):
    current = await _current(db, QUERY_CH_KEY)
    return QueryClickhouseConnectionResponse(**current.model_dump())


@router.put("/query-clickhouse-connection", response_model=QueryClickhouseConnectionResponse)
async def set_query_clickhouse_connection(
    data: QueryClickhouseConnectionUpdate,
    db: AsyncSession = Depends(get_db),
):
    if data.connection_id:
        conn = (await db.execute(
            select(Connection).where(Connection.id == data.connection_id)
        )).scalar_one_or_none()
        if not conn:
            raise HTTPException(422, "connection_id does not exist")
        if not conn.enabled:
            raise HTTPException(422, "connection is disabled")
        if conn.conn_type != "clickhouse":
            raise HTTPException(422, "connection is not a clickhouse connection")

    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == QUERY_CH_KEY)
    )).scalar_one_or_none()
    if row is None:
        db.add(AppSetting(key=QUERY_CH_KEY, value=(data.connection_id or None)))
    else:
        row.value = data.connection_id or None
    await db.commit()

    # No refresh push here: ct-query resolves its connection at its own startup.
    current = await _current(db, QUERY_CH_KEY)
    return QueryClickhouseConnectionResponse(**current.model_dump())


@router.get("/cdc-source-connection", response_model=CdcSourceConnectionResponse)
async def get_cdc_source_connection(db: AsyncSession = Depends(get_db)):
    current = await _current(db, CDC_SOURCE_KEY)
    return CdcSourceConnectionResponse(**current.model_dump())


@router.put("/cdc-source-connection", response_model=CdcSourceConnectionResponse)
async def set_cdc_source_connection(
    data: CdcSourceConnectionUpdate,
    db: AsyncSession = Depends(get_db),
):
    """The DB2 connection cdc-service polls.

    Clearing it (a null connection_id) is allowed and means "fall back to DB2_DSN",
    which is how the service behaved before this setting was wired up.
    """
    if data.connection_id:
        conn = (await db.execute(
            select(Connection).where(Connection.id == data.connection_id)
        )).scalar_one_or_none()
        if not conn:
            raise HTTPException(422, "connection_id does not exist")
        if not conn.enabled:
            raise HTTPException(422, "connection is disabled")
        if conn.conn_type != "db2":
            raise HTTPException(422, "connection is not a db2 connection")

    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == CDC_SOURCE_KEY)
    )).scalar_one_or_none()
    if row is None:
        db.add(AppSetting(key=CDC_SOURCE_KEY, value=(data.connection_id or None)))
    else:
        row.value = data.connection_id or None
    await db.commit()

    # No refresh push: cdc-service re-resolves on its own reconnect cycle.
    current = await _current(db, CDC_SOURCE_KEY)
    return CdcSourceConnectionResponse(**current.model_dump())


# --- tenant time zone (metric definitions, decision D7) ------------------------------

def _tz_note(changed: bool) -> str:
    return ("Every measure view buckets in this zone. Rebuild them all with "
            "POST /api/v1/accumulators/build." if changed else "")


@router.get("/tenant-timezone", response_model=TenantTimezoneResponse)
async def get_tenant_timezone(db: AsyncSession = Depends(get_db)):
    import os
    from app.metrics.tz import DEFAULT_TZ, TENANT_TZ_KEY
    row = (await db.execute(select(AppSetting).where(AppSetting.key == TENANT_TZ_KEY))).scalar_one_or_none()
    if row and row.value:
        return TenantTimezoneResponse(timezone=row.value, source="setting")
    if os.getenv("CT_TENANT_TZ"):
        return TenantTimezoneResponse(timezone=os.getenv("CT_TENANT_TZ"), source="environment")
    return TenantTimezoneResponse(timezone=DEFAULT_TZ, source="default")


@router.put("/tenant-timezone", response_model=TenantTimezoneResponse)
async def set_tenant_timezone(data: TenantTimezoneUpdate, db: AsyncSession = Depends(get_db)):
    from app.metrics.tz import TENANT_TZ_KEY, ZoneError, tenant_tz, validate_zone
    try:
        name = validate_zone(data.timezone.strip())
    except ZoneError as e:
        raise HTTPException(422, str(e))
    before = await tenant_tz(db)
    row = (await db.execute(select(AppSetting).where(AppSetting.key == TENANT_TZ_KEY))).scalar_one_or_none()
    if row is None:
        db.add(AppSetting(key=TENANT_TZ_KEY, value=name))
    else:
        row.value = name
    await db.commit()
    return TenantTimezoneResponse(timezone=name, source="setting", note=_tz_note(name != before))
