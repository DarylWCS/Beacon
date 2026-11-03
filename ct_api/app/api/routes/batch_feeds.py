from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.db import get_db
from app.models.batch_feed import BatchFeed, BatchFeedColumn, BatchFeedRun
from app.models.connection import Connection
from app.schema.build import get_build_scheduler
from app.schema.shared_tables import check_can_share
from app.schemas.batch_feed import (
    BatchFeedCreate,
    BatchFeedUpdate,
    BatchFeedResponse,
    BatchFeedRunResponse,
    LoadMode,
    check_load_mode_rules,
)

router = APIRouter(prefix="/batch-feeds", tags=["batch-feeds"])

VALID_TARGET_TYPES = ("postgres", "snowflake", "clickhouse")
VALID_SOURCE_TYPES = ("db2", "csv")
# A csv source is a daily snapshot file; it only makes sense as the source of a cdc replica
# (docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md).
CSV_LOAD_MODES = ("cdc",)


def _check_source_config(cfg: dict | None) -> None:
    """source_config.final_state puts every load of a csv feed in ct_csv_feed's FINAL_BAND,
    so its rows win over another feed's on the same target table (the CSnx ship tables
    over the plan tables). It must be a real boolean, and an audit feed mints its own
    versions, so the two cannot be combined."""
    if not cfg or "final_state" not in cfg:
        return
    if not isinstance(cfg["final_state"], bool):
        raise HTTPException(400, "source_config.final_state must be true or false")
    if cfg["final_state"] and cfg.get("audit"):
        raise HTTPException(400, "source_config.final_state cannot be used on an audit-sourced feed")


async def _check_shared_table(db: AsyncSession, *, feed_id: str | None, load_mode: str, enabled: bool,
                              connection_id: str | None, schema: str, table: str,
                              primary_key: list[str], columns: list[dict]) -> None:
    """A cdc feed may write a table another enabled cdc feed writes (the ship feeds write
    the plan tables) only if both agree on the key and on every shared column's type."""
    if load_mode != "cdc" or not enabled:
        return
    problems = await check_can_share(db, feed_id=feed_id, connection_id=connection_id, schema=schema,
                                     table=table, primary_key=primary_key, columns=columns)
    if problems:
        raise HTTPException(422, f"{schema}.{table} is written by another feed and they do not agree: "
                                 + "; ".join(problems))


def _columns_from_payload(items: list[dict]) -> list[BatchFeedColumn]:
    return [
        BatchFeedColumn(
            source_column=c["source_column"],
            source_type=c.get("source_type"),
            target_column=c["target_column"],
            target_type=c["target_type"],
            transform=c.get("transform"),
            nullable=c.get("nullable", True),
            is_primary_key=c.get("is_primary_key", False),
            ordinal=c["ordinal"],
        )
        for c in items
    ]


async def _resolve_conn_type(db: AsyncSession, conn_id: str) -> str:
    conn = (await db.execute(select(Connection).where(Connection.id == conn_id))).scalar_one_or_none()
    if conn is None:
        raise HTTPException(400, f"Unknown connection_id {conn_id!r}")
    return conn.conn_type


@router.get("", response_model=list[BatchFeedResponse])
async def list_batch_feeds(
    enabled: bool | None = Query(None, description="Filter by enabled status"),
    load_mode: LoadMode | None = Query(None, description="Filter by load mode (e.g. cdc)"),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(BatchFeed).options(selectinload(BatchFeed.columns)).order_by(BatchFeed.created_at)
    if enabled is not None:
        stmt = stmt.where(BatchFeed.enabled == enabled)
    if load_mode is not None:
        stmt = stmt.where(BatchFeed.load_mode == load_mode)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{feed_id}", response_model=BatchFeedResponse)
async def get_batch_feed(feed_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(BatchFeed).options(selectinload(BatchFeed.columns)).where(BatchFeed.id == feed_id)
    )
    feed = result.scalar_one_or_none()
    if not feed:
        raise HTTPException(404, "Batch feed not found")
    return feed


@router.post("", response_model=BatchFeedResponse, status_code=201)
async def create_batch_feed(data: BatchFeedCreate, db: AsyncSession = Depends(get_db),
                            schedule=Depends(get_build_scheduler)):
    source_type = data.source_type
    target_type = data.target_type
    if data.source_connection_id:
        source_type = await _resolve_conn_type(db, data.source_connection_id)
    if data.target_connection_id:
        target_type = await _resolve_conn_type(db, data.target_connection_id)

    if source_type not in VALID_SOURCE_TYPES:
        raise HTTPException(400, f"source_type {source_type!r} is not a valid batch-feed source type")
    if source_type == "csv" and data.load_mode not in CSV_LOAD_MODES:
        raise HTTPException(400, "a csv source is only supported with load_mode='cdc'")
    _check_source_config(data.source_config)
    if target_type not in VALID_TARGET_TYPES:
        raise HTTPException(400, f"target_type {target_type!r} is not a valid batch-feed target type")
    if data.load_mode == "snapshot_append" and target_type not in ("snowflake", "clickhouse"):
        raise HTTPException(
            400,
            "load_mode='snapshot_append' is only supported with target_type='snowflake' or target_type='clickhouse'",
        )

    await _check_shared_table(
        db, feed_id=None, load_mode=data.load_mode, enabled=data.enabled,
        connection_id=data.target_connection_id, schema=data.target_schema, table=data.target_table,
        primary_key=list(data.primary_key_columns or []), columns=[c.model_dump() for c in data.columns])

    feed = BatchFeed(
        name=data.name,
        description=data.description,
        source_type=source_type,
        source_config=data.source_config,
        target_type=target_type,
        target_config=data.target_config,
        target_schema=data.target_schema,
        target_table=data.target_table,
        load_mode=data.load_mode,
        watermark_column=data.watermark_column,
        snapshot_date_column=data.snapshot_date_column,
        primary_key_columns=data.primary_key_columns,
        schedule_cron=data.schedule_cron,
        enabled=data.enabled,
        batch_size=data.batch_size,
        auto_create_target=data.auto_create_target,
        keep_history=data.keep_history,
        retention_months=data.retention_months,
        source_connection_id=data.source_connection_id,
        target_connection_id=data.target_connection_id,
    )
    feed.columns = _columns_from_payload([c.model_dump() for c in data.columns])
    db.add(feed)
    await db.commit()
    await db.refresh(feed, ["columns"])
    # A cdc feed's ClickHouse objects are built by ct-api now (schema manager Phase 3).
    if feed.load_mode == "cdc" and feed.enabled:
        schedule("feed", feed.id)
    return feed


@router.put("/{feed_id}", response_model=BatchFeedResponse)
async def update_batch_feed(feed_id: str, data: BatchFeedUpdate, db: AsyncSession = Depends(get_db),
                            schedule=Depends(get_build_scheduler)):
    result = await db.execute(
        select(BatchFeed).options(selectinload(BatchFeed.columns)).where(BatchFeed.id == feed_id)
    )
    feed = result.scalar_one_or_none()
    if not feed:
        raise HTTPException(404, "Batch feed not found")

    update_data = data.model_dump(exclude_unset=True)
    columns_data = update_data.pop("columns", None)

    if update_data.get("source_connection_id"):
        update_data["source_type"] = await _resolve_conn_type(db, update_data["source_connection_id"])
    if update_data.get("target_connection_id"):
        update_data["target_type"] = await _resolve_conn_type(db, update_data["target_connection_id"])

    new_load_mode = update_data.get("load_mode", feed.load_mode)
    new_watermark = update_data.get("watermark_column", feed.watermark_column)
    new_source_type = update_data.get("source_type", feed.source_type)
    new_target_type = update_data.get("target_type", feed.target_type)
    if new_source_type not in VALID_SOURCE_TYPES:
        raise HTTPException(400, f"source_type {new_source_type!r} is not a valid batch-feed source type")
    if new_source_type == "csv" and new_load_mode not in CSV_LOAD_MODES:
        raise HTTPException(400, "a csv source is only supported with load_mode='cdc'")
    if "source_config" in update_data:
        _check_source_config(update_data["source_config"])
    if new_target_type not in VALID_TARGET_TYPES:
        raise HTTPException(400, f"target_type {new_target_type!r} is not a valid batch-feed target type")
    if new_load_mode == "incremental" and new_watermark:
        # The watermark must resolve to a mapped column (see BatchFeedCreate).
        if columns_data is not None:
            mapped = {c["target_column"] for c in columns_data}
        else:
            mapped = {c.target_column for c in feed.columns}
        if new_watermark not in mapped:
            raise HTTPException(
                400,
                f"watermark_column {new_watermark!r} must match one of the mapped "
                f"target columns when load_mode='incremental'",
            )

    try:
        # The types above are already resolved, so the target_type rules run here
        # against the derived value rather than the one the caller sent.
        check_load_mode_rules(
            load_mode=new_load_mode,
            target_type=new_target_type,
            watermark_column=new_watermark,
            primary_key_columns=update_data.get("primary_key_columns", feed.primary_key_columns) or [],
            schedule_cron=update_data.get("schedule_cron", feed.schedule_cron),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))

    await _check_shared_table(
        db, feed_id=feed.id, load_mode=new_load_mode, enabled=update_data.get("enabled", feed.enabled),
        connection_id=update_data.get("target_connection_id", feed.target_connection_id),
        schema=update_data.get("target_schema", feed.target_schema),
        table=update_data.get("target_table", feed.target_table),
        primary_key=list(update_data.get("primary_key_columns", feed.primary_key_columns) or []),
        columns=columns_data if columns_data is not None else [
            {"target_column": c.target_column, "target_type": c.target_type, "nullable": c.nullable}
            for c in feed.columns])

    for key, value in update_data.items():
        setattr(feed, key, value)

    if columns_data is not None:
        feed.columns.clear()
        # Flush deletes first so the (feed_id, target_column) and
        # (feed_id, ordinal) unique constraints don't fire when the new
        # columns are inserted in the same flush as the old ones.
        await db.flush()
        feed.columns = _columns_from_payload(columns_data)

    await db.commit()
    await db.refresh(feed, ["columns"])
    if feed.load_mode == "cdc" and feed.enabled:
        schedule("feed", feed.id)
    return feed


@router.delete("/{feed_id}", status_code=204)
async def delete_batch_feed(feed_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(BatchFeed).where(BatchFeed.id == feed_id))
    feed = result.scalar_one_or_none()
    if not feed:
        raise HTTPException(404, "Batch feed not found")
    await db.delete(feed)
    await db.commit()


@router.get("/{feed_id}/runs", response_model=list[BatchFeedRunResponse])
async def list_batch_feed_runs(
    feed_id: str,
    limit: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    feed_check = await db.execute(select(BatchFeed.id).where(BatchFeed.id == feed_id))
    if feed_check.scalar_one_or_none() is None:
        raise HTTPException(404, "Batch feed not found")
    result = await db.execute(
        select(BatchFeedRun)
        .where(BatchFeedRun.feed_id == feed_id)
        .order_by(BatchFeedRun.started_at.desc())
        .limit(limit)
    )
    return result.scalars().all()
