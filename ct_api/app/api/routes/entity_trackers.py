from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.db import get_db
from app.models.entity_tracker import EntityTracker, EntityState
from app.schemas.entity_tracker import (
    EntityTrackerCreate, EntityTrackerUpdate, EntityTrackerResponse,
    LifecycleEventSchema, TimingMetricSchema, EntityStateResponse,
    EntityColumn,
)

router = APIRouter(prefix="/entity-trackers", tags=["entity-trackers"])


def _to_response(t: EntityTracker) -> EntityTrackerResponse:
    return EntityTrackerResponse(
        id=t.id,
        name=t.name,
        entity_type=t.entity_type,
        key_field=t.key_field or "",
        key_fields=list(t.key_fields or []),
        key_separator=t.key_separator or ":",
        group_by=t.group_by or [],
        lifecycle_events=[
            LifecycleEventSchema(**le) for le in (t.lifecycle_events or [])
        ],
        timing_metrics=[
            TimingMetricSchema(**tm) for tm in (t.timing_metrics or [])
        ],
        output_event_type=t.output_event_type or "",
        columns=[EntityColumn(**c) for c in (t.columns or [])],
        active=t.active,
        description=t.description,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


@router.get("", response_model=list[EntityTrackerResponse])
async def list_entity_trackers(
    active: bool | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(EntityTracker).order_by(EntityTracker.created_at)
    if active is not None:
        stmt = stmt.where(EntityTracker.active == active)
    result = await db.execute(stmt)
    return [_to_response(t) for t in result.scalars().all()]


@router.get("/{tracker_id}", response_model=EntityTrackerResponse)
async def get_entity_tracker(tracker_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EntityTracker).where(EntityTracker.id == tracker_id))
    t = result.scalar_one_or_none()
    if not t:
        raise HTTPException(404, "Entity tracker not found")
    return _to_response(t)


@router.post("", response_model=EntityTrackerResponse, status_code=201)
async def create_entity_tracker(data: EntityTrackerCreate, db: AsyncSession = Depends(get_db)):
    t = EntityTracker(
        name=data.name,
        entity_type=data.entity_type,
        key_field=data.key_field or "",
        key_fields=list(data.key_fields or []),
        key_separator=data.key_separator or ":",
        group_by=data.group_by,
        lifecycle_events=[le.model_dump() for le in data.lifecycle_events],
        timing_metrics=[tm.model_dump() for tm in data.timing_metrics],
        output_event_type=data.output_event_type,
        columns=[c.model_dump(mode="json") for c in data.columns],
        active=data.active,
        description=data.description,
    )
    db.add(t)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f'Entity tracker "{data.name}" already exists')
    await db.refresh(t)
    return _to_response(t)


@router.put("/{tracker_id}", response_model=EntityTrackerResponse)
async def update_entity_tracker(tracker_id: str, data: EntityTrackerUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EntityTracker).where(EntityTracker.id == tracker_id))
    t = result.scalar_one_or_none()
    if not t:
        raise HTTPException(404, "Entity tracker not found")

    update_data = data.model_dump(exclude_unset=True)
    if "lifecycle_events" in update_data and data.lifecycle_events is not None:
        update_data["lifecycle_events"] = [le.model_dump() for le in data.lifecycle_events]
    if "timing_metrics" in update_data and data.timing_metrics is not None:
        update_data["timing_metrics"] = [tm.model_dump() for tm in data.timing_metrics]
    if "columns" in update_data and data.columns is not None:
        update_data["columns"] = [c.model_dump(mode="json") for c in data.columns]

    for key, value in update_data.items():
        setattr(t, key, value)

    await db.commit()
    await db.refresh(t)
    return _to_response(t)


@router.delete("/{tracker_id}", status_code=204)
async def delete_entity_tracker(tracker_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EntityTracker).where(EntityTracker.id == tracker_id))
    t = result.scalar_one_or_none()
    if not t:
        raise HTTPException(404, "Entity tracker not found")
    await db.delete(t)
    await db.commit()


# --- Entity State History ---

@router.get("/{tracker_id}/states", response_model=list[EntityStateResponse])
async def list_entity_states(
    tracker_id: str,
    entity_key: str | None = Query(None),
    limit: int = Query(100, le=1000),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(EntityState)
        .where(EntityState.tracker_id == tracker_id)
        .order_by(EntityState.event_timestamp.desc())
        .limit(limit)
    )
    if entity_key:
        stmt = stmt.where(EntityState.entity_key == entity_key)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{tracker_id}/states/{entity_key}", response_model=list[EntityStateResponse])
async def get_entity_timeline(tracker_id: str, entity_key: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(EntityState)
        .where(EntityState.tracker_id == tracker_id, EntityState.entity_key == entity_key)
        .order_by(EntityState.event_timestamp.asc())
    )
    return result.scalars().all()
