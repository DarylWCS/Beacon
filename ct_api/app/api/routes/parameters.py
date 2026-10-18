"""Operating parameters (app/parameters): CRUD, the key vocabulary, resync and the DDL.

Every write commits to Postgres, then pushes to ClickHouse (app/parameters/sync.py); a
failed push does not fail the request (sync.status = 'pending'), POST /parameters/resync
finishes it. Every route is scoped to the caller's tenant.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.atlas.deps import current_user
from app.db import get_db
from app.metrics.ch_builder import get_builder
from app.models.parameter import Parameter
from app.parameters import ddl, sync
from app.parameters.keys import KEYS, ParameterValueError, normalise
from app.tenancy import Scope, current_scope

router = APIRouter(prefix="/parameters", tags=["parameters"])


class ParameterIn(BaseModel):
    key: str
    value: str = Field(min_length=1, max_length=40)
    facility_code: str = Field(default="", max_length=10)
    carrier_code: str = Field(default="", max_length=40)
    effective_from: date | None = None
    notes: str | None = None


class ParameterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    key: str
    value: str
    facility_code: str
    carrier_code: str
    effective_from: date
    notes: str | None = None
    updated_by: str | None = None
    synced_at: datetime | None = None


class ParameterWrite(BaseModel):
    parameter: ParameterOut | None
    sync: dict


def _check(data: ParameterIn) -> str:
    spec = KEYS.get(data.key)
    try:
        value, _ = normalise(data.key, data.value)
    except ParameterValueError as e:
        raise HTTPException(422, str(e))
    if data.carrier_code.strip() and not (spec and spec.carrier):
        raise HTTPException(422, f"{spec.label if spec else data.key} cannot be set per carrier.")
    return value


def _touch(p: Parameter, user: str) -> None:
    p.sync_version = (p.sync_version or 0) + 1
    p.synced_at = None
    p.updated_by = user
    p.updated_at = datetime.now(timezone.utc)


async def _get(db: AsyncSession, pid: str, scope: Scope) -> Parameter:
    p = await db.get(Parameter, pid)
    if p is None or p.tenant_id != scope.tenant_id or p.deleted_at is not None:
        raise HTTPException(404, "Parameter not found")
    return p


async def _clash(db: AsyncSession, scope: Scope, data: ParameterIn, effective: date,
                 own_id: str | None = None) -> None:
    other = await db.scalar(select(Parameter.id).where(
        Parameter.tenant_id == scope.tenant_id, Parameter.key == data.key,
        Parameter.facility_code == data.facility_code.strip(),
        Parameter.carrier_code == data.carrier_code.strip(),
        Parameter.effective_from == effective, Parameter.deleted_at.is_(None)))
    if other and other != own_id:
        raise HTTPException(409, "There is already a value for this parameter, scope and date; edit it instead.")


async def _write(db, builder, p: Parameter) -> ParameterWrite:
    error = await sync.push_and_mark(db, builder, [p])
    await db.refresh(p)
    return ParameterWrite(parameter=ParameterOut.model_validate(p),
                          sync={"status": "pending" if error else "synced", "error": error})


@router.get("/keys")
async def list_keys():
    return [{"key": k.key, "label": k.label, "kind": k.kind, "unit": k.unit,
             "description": k.description, "per_carrier": k.carrier} for k in KEYS.values()]


@router.get("", response_model=list[ParameterOut])
async def list_parameters(db: AsyncSession = Depends(get_db), scope: Scope = Depends(current_scope)):
    rows = (await db.execute(select(Parameter).where(
        Parameter.tenant_id == scope.tenant_id, Parameter.deleted_at.is_(None))
        .order_by(Parameter.key, Parameter.facility_code, Parameter.carrier_code,
                  Parameter.effective_from))).scalars().all()
    return rows


@router.post("", response_model=ParameterWrite, status_code=201)
async def create_parameter(data: ParameterIn, db: AsyncSession = Depends(get_db),
                           scope: Scope = Depends(current_scope), builder=Depends(get_builder),
                           user: str = Depends(current_user)):
    value = _check(data)
    effective = data.effective_from or date.today()
    await _clash(db, scope, data, effective)
    p = Parameter(tenant_id=scope.tenant_id, facility_code=data.facility_code.strip(),
                  carrier_code=data.carrier_code.strip(), key=data.key, value=value,
                  effective_from=effective, notes=data.notes, updated_by=user, sync_version=1)
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return await _write(db, builder, p)


@router.put("/{parameter_id}", response_model=ParameterWrite)
async def update_parameter(parameter_id: str, data: ParameterIn, db: AsyncSession = Depends(get_db),
                           scope: Scope = Depends(current_scope), builder=Depends(get_builder),
                           user: str = Depends(current_user)):
    p = await _get(db, parameter_id, scope)
    effective = data.effective_from or p.effective_from
    if (data.key, data.facility_code.strip(), data.carrier_code.strip(), effective) != \
            (p.key, p.facility_code, p.carrier_code, p.effective_from):
        raise HTTPException(422, "A parameter's key, scope and date cannot change; add a new value "
                                 "with its own effective date instead.")
    p.value = _check(data)
    p.notes = data.notes
    _touch(p, user)
    await db.commit()
    return await _write(db, builder, p)


@router.delete("/{parameter_id}", response_model=ParameterWrite)
async def delete_parameter(parameter_id: str, db: AsyncSession = Depends(get_db),
                           scope: Scope = Depends(current_scope), builder=Depends(get_builder),
                           user: str = Depends(current_user)):
    p = await _get(db, parameter_id, scope)
    p.deleted_at = datetime.now(timezone.utc)
    _touch(p, user)
    await db.commit()
    error = await sync.push_and_mark(db, builder, [p])
    return ParameterWrite(parameter=None, sync={"status": "pending" if error else "synced", "error": error})


@router.post("/resync")
async def resync(db: AsyncSession = Depends(get_db), builder=Depends(get_builder)):
    return await sync.resync(db, builder)


@router.get("/ddl", response_class=PlainTextResponse)
async def get_ddl():
    return ";\n\n".join(ddl.ensure_statements()) + ";\n"
