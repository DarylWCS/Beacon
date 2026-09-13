"""Read-only endpoints for entity instances. Reads from the ct_data database
where the ct-entity worker writes."""

import asyncio
from fastapi import APIRouter, HTTPException, Query
from google.cloud.sql.connector import Connector
from sqlalchemy.ext.asyncio import create_async_engine, AsyncEngine
from sqlalchemy import text

from app.config import settings
from app.schemas.entity import EntityResponse


router = APIRouter(prefix="/entities", tags=["entities"])

# Lazily-initialised engine pointing at the ct_data database (where the worker writes).
_ct_data_engine: AsyncEngine | None = None
_ct_data_connector: Connector | None = None


async def _get_engine() -> AsyncEngine:
    global _ct_data_engine, _ct_data_connector

    if _ct_data_engine is not None:
        return _ct_data_engine

    if settings.uses_plain_postgres:
        # Docker / Azure: direct asyncpg connection to ct_data.
        _ct_data_engine = create_async_engine(
            settings.ct_data_url,
            connect_args=settings.asyncpg_connect_args,
            echo=settings.echo_sql,
            pool_pre_ping=True,
        )
        return _ct_data_engine

    if _ct_data_connector is None:
        _ct_data_connector = Connector(loop=asyncio.get_running_loop())

    async def _connect():
        return await _ct_data_connector.connect_async(
            settings.cloud_sql_instance,
            "asyncpg",
            user=settings.db_user,
            password=settings.db_password,
            db=settings.db_data_name,
        )

    _ct_data_engine = create_async_engine(
        "postgresql+asyncpg://",
        async_creator=_connect,
        echo=settings.echo_sql,
    )
    return _ct_data_engine


async def close_ct_data_connector() -> None:
    global _ct_data_engine, _ct_data_connector
    if _ct_data_engine is not None:
        await _ct_data_engine.dispose()
        _ct_data_engine = None
    if _ct_data_connector is not None:
        await _ct_data_connector.close_async()
        _ct_data_connector = None


@router.get("", response_model=list[EntityResponse])
async def list_entities(
    tracker_id: str = Query(..., description="entity_tracker id"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    engine = await _get_engine()
    async with engine.connect() as conn:
        result = await conn.execute(
            text("""
                SELECT tracker_id, entity_key, data, created_at, updated_at
                FROM entities
                WHERE tracker_id = :tid
                ORDER BY updated_at DESC
                LIMIT :lim OFFSET :off
            """),
            {"tid": tracker_id, "lim": limit, "off": offset},
        )
        rows = result.mappings().all()
    return [EntityResponse(**dict(r)) for r in rows]


@router.get("/{tracker_id}/{entity_key}", response_model=EntityResponse)
async def get_entity(tracker_id: str, entity_key: str):
    engine = await _get_engine()
    async with engine.connect() as conn:
        result = await conn.execute(
            text("""
                SELECT tracker_id, entity_key, data, created_at, updated_at
                FROM entities
                WHERE tracker_id = :tid AND entity_key = :ek
            """),
            {"tid": tracker_id, "ek": entity_key},
        )
        row = result.mappings().first()
    if row is None:
        raise HTTPException(404, "Entity not found")
    return EntityResponse(**dict(row))
