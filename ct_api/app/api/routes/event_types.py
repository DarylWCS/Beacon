from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError
from app.db import get_db
from app.models.event_type import EventType, EventField
from app.schemas.event_type import EventTypeCreate, EventTypeUpdate, EventTypeResponse

router = APIRouter(prefix="/event-types", tags=["event-types"])


def _to_response(et: EventType) -> EventTypeResponse:
    return EventTypeResponse(
        id=et.id,
        name=et.name,
        description=et.description,
        fields=[{"name": f.name, "type": f.type} for f in et.fields],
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
async def create_event_type(data: EventTypeCreate, db: AsyncSession = Depends(get_db)):
    et = EventType(name=data.name, description=data.description)
    et.fields = [EventField(name=f.name, type=f.type) for f in data.fields]
    db.add(et)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f'Event type "{data.name}" already exists')
    await db.refresh(et, ["fields"])
    return _to_response(et)


@router.put("/{event_type_id}", response_model=EventTypeResponse)
async def update_event_type(event_type_id: str, data: EventTypeUpdate, db: AsyncSession = Depends(get_db)):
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

    await db.commit()
    await db.refresh(et, ["fields"])
    return _to_response(et)


@router.delete("/{event_type_id}", status_code=204)
async def delete_event_type(event_type_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(EventType).where(EventType.id == event_type_id))
    et = result.scalar_one_or_none()
    if not et:
        raise HTTPException(404, "Event type not found")
    await db.delete(et)
    await db.commit()
