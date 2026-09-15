from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.api_dataset import ApiDataset
from app.schemas.api_dataset import ApiDatasetCreate, ApiDatasetResponse, ApiDatasetUpdate

router = APIRouter(prefix="/api-datasets", tags=["api-datasets"])


def _to_response(d: ApiDataset) -> ApiDatasetResponse:
    return ApiDatasetResponse(
        id=d.id, name=d.name, description=d.description,
        sql_template=d.sql_template, params=d.params, enabled=d.enabled,
        created_at=d.created_at, updated_at=d.updated_at,
    )


@router.get("", response_model=list[ApiDatasetResponse])
async def list_api_datasets(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ApiDataset).order_by(ApiDataset.name))).scalars().all()
    return [_to_response(d) for d in rows]


@router.post("", response_model=ApiDatasetResponse, status_code=201)
async def create_api_dataset(data: ApiDatasetCreate, db: AsyncSession = Depends(get_db)):
    existing = (await db.execute(
        select(ApiDataset).where(ApiDataset.name == data.name))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, f"dataset name {data.name!r} already exists")
    d = ApiDataset(name=data.name, description=data.description,
                   sql_template=data.sql_template,
                   params=[p.model_dump() for p in data.params], enabled=data.enabled)
    db.add(d)
    await db.commit()
    await db.refresh(d)
    return _to_response(d)


@router.patch("/{ds_id}", response_model=ApiDatasetResponse)
async def update_api_dataset(ds_id: str, data: ApiDatasetUpdate,
                             db: AsyncSession = Depends(get_db)):
    d = (await db.execute(
        select(ApiDataset).where(ApiDataset.id == ds_id))).scalar_one_or_none()
    if not d:
        raise HTTPException(404, "Dataset not found")
    if data.description is not None:
        d.description = data.description
    if data.sql_template is not None:
        d.sql_template = data.sql_template
    if data.params is not None:
        d.params = [p.model_dump() for p in data.params]
    if data.enabled is not None:
        d.enabled = data.enabled
    await db.commit()
    await db.refresh(d)
    return _to_response(d)


@router.delete("/{ds_id}", status_code=204)
async def delete_api_dataset(ds_id: str, db: AsyncSession = Depends(get_db)):
    d = (await db.execute(
        select(ApiDataset).where(ApiDataset.id == ds_id))).scalar_one_or_none()
    if not d:
        raise HTTPException(404, "Dataset not found")
    await db.delete(d)
    await db.commit()
