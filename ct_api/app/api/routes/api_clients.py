import hashlib
import logging
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.api_client import ApiClient
from app.schemas.api_client import (
    ApiClientCreate, ApiClientCreated, ApiClientResponse, ApiClientUpdate,
    normalise_scopes, validate_scopes,
)
# Live attribute-chain lookup; see the comment in connections.py for why not
# `from app.config import settings`.
import app.config

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api-clients", tags=["api-clients"])


def generate_key() -> tuple[str, str, str]:
    """(full_key, key_prefix, sha256_hex). The full key is never stored."""
    key = "ctq_" + secrets.token_urlsafe(32)
    return key, key[:12], hashlib.sha256(key.encode()).hexdigest()


def _to_response(c: ApiClient) -> ApiClientResponse:
    return ApiClientResponse(
        id=c.id, name=c.name, description=c.description, enabled=c.enabled,
        key_prefix=c.key_prefix, scopes=c.scopes,
        rate_limit_per_min=c.rate_limit_per_min, max_result_rows=c.max_result_rows,
        odata_page_size=c.odata_page_size, max_window_days=c.max_window_days,
        tenant_db=c.tenant_db,
        revoked_at=c.revoked_at, last_used_at=c.last_used_at,
        created_at=c.created_at, updated_at=c.updated_at,
    )


def _check_internal(token: str | None) -> None:
    internal_token = app.config.settings.internal_token
    if not internal_token or token != internal_token:
        raise HTTPException(401, "invalid internal token")


def _validate_scopes_or_400(scopes: list[str]) -> None:
    try:
        validate_scopes(scopes)
    except ValueError as e:
        raise HTTPException(400, str(e))


# NOTE: static paths must be declared before the /{client_id} routes.

@router.get("/resolved", include_in_schema=False)
async def resolved_clients(
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """Internal feed for ct-query and ct-odata: every enabled, unrevoked client with its
    key hash and limits. Token-gated; never exposed in the OpenAPI schema."""
    _check_internal(x_internal_token)
    rows = (await db.execute(
        select(ApiClient).where(ApiClient.enabled == True,  # noqa: E712
                                ApiClient.revoked_at.is_(None))
    )).scalars().all()
    return [
        {"id": c.id, "name": c.name, "key_hash": c.key_hash, "scopes": c.scopes,
         "rate_limit_per_min": c.rate_limit_per_min,
         "max_result_rows": c.max_result_rows,
         "odata_page_size": c.odata_page_size, "max_window_days": c.max_window_days,
         "tenant_db": c.tenant_db}
        for c in rows
    ]


@router.post("/last-used", include_in_schema=False, status_code=204)
async def report_last_used(
    payload: dict[str, str],
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """ct-query reports {client_id: iso_timestamp} in batches; unknown ids are
    ignored (client may have been deleted between report and flush)."""
    _check_internal(x_internal_token)
    for client_id, ts in payload.items():
        c = (await db.execute(
            select(ApiClient).where(ApiClient.id == client_id))).scalar_one_or_none()
        if c is not None:
            try:
                c.last_used_at = datetime.fromisoformat(ts)
            except ValueError:
                continue
    await db.commit()


@router.get("", response_model=list[ApiClientResponse])
async def list_api_clients(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ApiClient).order_by(ApiClient.name))).scalars().all()
    return [_to_response(c) for c in rows]


@router.post("", response_model=ApiClientCreated, status_code=201)
async def create_api_client(data: ApiClientCreate, db: AsyncSession = Depends(get_db)):
    _validate_scopes_or_400(data.scopes)
    existing = (await db.execute(
        select(ApiClient).where(ApiClient.name == data.name))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, f"client name {data.name!r} already exists")
    key, prefix, key_hash = generate_key()
    c = ApiClient(name=data.name, description=data.description,
                  key_prefix=prefix, key_hash=key_hash, scopes=normalise_scopes(data.scopes),
                  rate_limit_per_min=data.rate_limit_per_min,
                  max_result_rows=data.max_result_rows,
                  odata_page_size=data.odata_page_size,
                  max_window_days=data.max_window_days, tenant_db=data.tenant_db)
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return ApiClientCreated(**_to_response(c).model_dump(), api_key=key)


@router.patch("/{client_id}", response_model=ApiClientResponse)
async def update_api_client(client_id: str, data: ApiClientUpdate,
                            db: AsyncSession = Depends(get_db)):
    c = (await db.execute(
        select(ApiClient).where(ApiClient.id == client_id))).scalar_one_or_none()
    if not c:
        raise HTTPException(404, "API client not found")
    if data.scopes is not None:
        _validate_scopes_or_400(data.scopes)
        c.scopes = normalise_scopes(data.scopes)
    if data.description is not None:
        c.description = data.description
    if data.enabled is not None:
        if c.revoked_at is not None and data.enabled:
            raise HTTPException(409, "revoked client cannot be re-enabled")
        c.enabled = data.enabled
    if data.rate_limit_per_min is not None:
        c.rate_limit_per_min = data.rate_limit_per_min
    if data.max_result_rows is not None:
        c.max_result_rows = data.max_result_rows
    if data.odata_page_size is not None:
        c.odata_page_size = data.odata_page_size
    if data.max_window_days is not None:
        c.max_window_days = data.max_window_days
    if data.tenant_db is not None:
        c.tenant_db = data.tenant_db
    await db.commit()
    await db.refresh(c)
    return _to_response(c)


@router.post("/{client_id}/revoke", response_model=ApiClientResponse)
async def revoke_api_client(client_id: str, db: AsyncSession = Depends(get_db)):
    c = (await db.execute(
        select(ApiClient).where(ApiClient.id == client_id))).scalar_one_or_none()
    if not c:
        raise HTTPException(404, "API client not found")
    c.enabled = False
    c.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(c)
    return _to_response(c)
