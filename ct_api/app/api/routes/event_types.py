from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError
from app.schema.build import get_build_scheduler
from app.db import get_db
from app.models.event_type import EventType, EventField
from app.schemas.event_type import EventTypeCreate, EventTypeUpdate, EventTypeResponse

router = APIRouter(prefix="/event-types", tags=["event-types"])


def _validate_current_config(
    enable: bool,
    entity_key: list[str],
    version_field: str | None,
    field_names: set[str],
) -> None:
    if not enable:
        return
    if not entity_key:
        raise HTTPException(422, "current_entity_key must be non-empty when enable_current_table is true")
    missing = [k for k in entity_key if k not in field_names]
    if missing:
        raise HTTPException(422, f"current_entity_key references unknown fields: {missing}")
    if version_field and version_field not in field_names:
        raise HTTPException(422, f"current_version_field '{version_field}' is not a field of this event type")


def _to_response(et: EventType) -> EventTypeResponse:
    return EventTypeResponse(
        id=et.id,
        name=et.name,
        description=et.description,
        fields=[{"name": f.name, "type": f.type} for f in et.fields],
        enable_current_table=et.enable_current_table,
        current_entity_key=et.current_entity_key,
        current_version_field=et.current_version_field,
        created_at=et.created_at,
        updated_at=et.updated_at,
    )


@router.get("", response_model=list[EventTypeResponse])
async def list_event_types(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(EventType).options(selectinload(EventType.fields)).order_by(EventType.created_at)
    )
    return [_to_response(et) for et in result.scalars().all()]


@router.get("/{event_type_id}", response_model=EventTypeResponse)
async def get_event_type(event_type_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(EventType).options(selectinload(EventType.fields)).where(EventType.id == event_type_id)
    )
    et = result.scalar_one_or_none()
    if not et:
        raise HTTPException(404, "Event type not found")
    return _to_response(et)


@router.post("", response_model=EventTypeResponse, status_code=201)
async def create_event_type(data: EventTypeCreate, db: AsyncSession = Depends(get_db),
                            schedule=Depends(get_build_scheduler)):
    _validate_current_config(
        data.enable_current_table, data.current_entity_key,
        data.current_version_field, {f.name for f in data.fields},
    )
    et = EventType(
        name=data.name,
        description=data.description,
        enable_current_table=data.enable_current_table,
        current_entity_key=data.current_entity_key,
        current_version_field=data.current_version_field,
    )
    et.fields = [EventField(name=f.name, type=f.type) for f in data.fields]
    db.add(et)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f'Event type "{data.name}" already exists')
    await db.refresh(et, ["fields"])
    # Its ct_events tables are built by ct-api now, as ct_writer would on the first event
    # (schema manager Phase 3), so the schema check can record them.
    schedule("event_type", et.id)
    return _to_response(et)


@router.put("/{event_type_id}", response_model=EventTypeResponse)
async def update_event_type(event_type_id: str, data: EventTypeUpdate, db: AsyncSession = Depends(get_db),
                            schedule=Depends(get_build_scheduler)):
    result = await db.execute(
        select(EventType).options(selectinload(EventType.fields)).where(EventType.id == event_type_id)
    )
    et = result.scalar_one_or_none()
    if not et:
        raise HTTPException(404, "Event type not found")

    if data.name is not None:
        et.name = data.name
    if data.description is not None:
        et.description = data.description
    if data.fields is not None:
        et.fields.clear()
        et.fields = [EventField(name=f.name, type=f.type) for f in data.fields]

    enable = data.enable_current_table if data.enable_current_table is not None else et.enable_current_table
    entity_key = data.current_entity_key if data.current_entity_key is not None else et.current_entity_key
    # version_field uses model_fields_set (not `is not None`) on purpose: null is a
    # meaningful value here ("use ingestion time"), so an explicit null must clear it
    # rather than be treated as "omitted". enable/entity_key above can't be null, so
    # the simpler `is not None` is fine for them.
    version_field = (
        data.current_version_field
        if "current_version_field" in data.model_fields_set
        else et.current_version_field
    )
    field_names = {f.name for f in et.fields}
    _validate_current_config(enable, entity_key, version_field, field_names)
    et.enable_current_table = enable
    et.current_entity_key = entity_key
    et.current_version_field = version_field

    await db.commit()
    await db.refresh(et, ["fields"])
    schedule("event_type", et.id)
    return _to_response(et)


@router.delete("/{event_type_id}", status_code=204)
async def delete_event_type(event_type_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EventType).where(EventType.id == event_type_id))
    et = result.scalar_one_or_none()
    if not et:
        raise HTTPException(404, "Event type not found")
    await db.delete(et)
    await db.commit()
