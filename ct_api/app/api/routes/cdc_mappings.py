from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.db import get_db
from app.models.cdc_mapping import CDCMapping, FieldMapping
from app.schemas.cdc_mapping import CDCMappingCreate, CDCMappingUpdate, CDCMappingResponse, FieldMappingSchema, ComputedFieldSchema, EventLookupSchema, LookupJoinColumnSchema, LookupFieldMappingSchema

router = APIRouter(prefix="/cdc-mappings", tags=["cdc-mappings"])


def _to_response(m: CDCMapping) -> CDCMappingResponse:
    return CDCMappingResponse(
        id=m.id,
        name=m.name,
        source_table=m.source_table,
        source_schema=m.source_schema,
        operations=m.operations,
        event_type=m.event_type,
        field_mappings=[
            FieldMappingSchema(
                source_column=fm.source_column,
                target_field=fm.target_field,
                transform=fm.transform,
            )
            for fm in m.field_mappings
        ],
        computed_fields=[
            ComputedFieldSchema(
                target_field=cf["target_field"],
                expression=cf["expression"],
            )
            for cf in (m.computed_fields or [])
        ],
        lookups=[
            EventLookupSchema(
                lookup_schema=lk["lookup_schema"],
                lookup_table=lk["lookup_table"],
                join_columns=[LookupJoinColumnSchema(**jc) for jc in lk.get("join_columns", [])],
                field_mappings=[LookupFieldMappingSchema(**fm) for fm in lk.get("field_mappings", [])],
            )
            for lk in (m.lookups or [])
        ],
        change_columns=m.change_columns or [],
        row_filter=m.row_filter or '',
        trigger_field=m.trigger_field,
        trigger_from=m.trigger_from,
        trigger_to=m.trigger_to,
        active=m.active,
        description=m.description,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


@router.get("", response_model=list[CDCMappingResponse])
async def list_cdc_mappings(
    active: bool | None = Query(None, description="Filter by active status"),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CDCMapping).options(selectinload(CDCMapping.field_mappings)).order_by(CDCMapping.created_at)
    if active is not None:
        stmt = stmt.where(CDCMapping.active == active)
    result = await db.execute(stmt)
    return [_to_response(m) for m in result.scalars().all()]


@router.get("/{mapping_id}", response_model=CDCMappingResponse)
async def get_cdc_mapping(mapping_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(CDCMapping).options(selectinload(CDCMapping.field_mappings)).where(CDCMapping.id == mapping_id)
    )
    m = result.scalar_one_or_none()
    if not m:
        raise HTTPException(404, "CDC mapping not found")
    return _to_response(m)


@router.post("", response_model=CDCMappingResponse, status_code=201)
async def create_cdc_mapping(data: CDCMappingCreate, db: AsyncSession = Depends(get_db)):
    m = CDCMapping(
        name=data.name,
        source_table=data.source_table,
        source_schema=data.source_schema,
        operations=data.operations,
        event_type=data.event_type,
        computed_fields=[cf.model_dump() for cf in data.computed_fields],
        lookups=[lk.model_dump() for lk in data.lookups],
        change_columns=data.change_columns,
        trigger_field=data.trigger_field,
        trigger_from=data.trigger_from,
        trigger_to=data.trigger_to,
        active=data.active,
        description=data.description,
    )
    m.field_mappings = [
        FieldMapping(
            source_column=fm.source_column,
            target_field=fm.target_field,
            transform=fm.transform,
        )
        for fm in data.field_mappings
    ]
    db.add(m)
    await db.commit()
    await db.refresh(m, ["field_mappings"])
    return _to_response(m)


@router.put("/{mapping_id}", response_model=CDCMappingResponse)
async def update_cdc_mapping(mapping_id: str, data: CDCMappingUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(CDCMapping).options(selectinload(CDCMapping.field_mappings)).where(CDCMapping.id == mapping_id)
    )
    m = result.scalar_one_or_none()
    if not m:
        raise HTTPException(404, "CDC mapping not found")

    update_data = data.model_dump(exclude_unset=True)
    field_mappings_data = update_data.pop("field_mappings", None)

    for key, value in update_data.items():
        setattr(m, key, value)

    if field_mappings_data is not None:
        m.field_mappings.clear()
        m.field_mappings = [
            FieldMapping(
                source_column=fm["source_column"],
                target_field=fm["target_field"],
                transform=fm.get("transform"),
            )
            for fm in field_mappings_data
        ]

    await db.commit()
    await db.refresh(m, ["field_mappings"])
    return _to_response(m)


@router.delete("/{mapping_id}", status_code=204)
async def delete_cdc_mapping(mapping_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(CDCMapping).where(CDCMapping.id == mapping_id))
    m = result.scalar_one_or_none()
    if not m:
        raise HTTPException(404, "CDC mapping not found")
    await db.delete(m)
    await db.commit()
