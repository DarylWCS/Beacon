import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.crypto import encrypt_secrets, decrypt_secrets
from app.connections_spec import split_fields, secret_field_names, CONN_TYPES
from app.models.connection import Connection
from app.models.app_setting import AppSetting, CDC_SOURCE_KEY, EVENT_CH_KEY, ODATA_CH_KEY, QUERY_CH_KEY
from app.models.batch_feed import BatchFeed
from app.schemas.connection import ConnectionCreate, ConnectionUpdate, ConnectionResponse
# NOTE: intentionally `import app.config` (not `from app.config import settings`).
# app.main -- and therefore this module -- is imported exactly once, at test
# collection time. Several test fixtures in this suite do
# `importlib.reload(app.config)` or even `del sys.modules['app.config']` +
# re-import to rotate CT_SECRET_KEY between tests, which replaces the
# Settings singleton (and, for the del+reimport case, the app.config
# submodule object itself). A name captured via `from app.config import
# settings` at collection time would go stale the moment any later test file
# does that swap. Referencing `app.config.settings` as a fully-qualified
# attribute chain performs a live lookup on the (never-replaced) `app`
# package at call time, so it always sees whichever Settings instance is
# currently installed.
import app.config

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/connections", tags=["connections"])


def _to_response(conn: Connection) -> ConnectionResponse:
    """One connection as the UI sees it.

    A secret that will not decrypt must not fail the request. This endpoint builds the
    Connections page, and raising here took the whole page down over a single bad row --
    which meant the one screen that could fix the connection was the screen you could not
    open. The row is returned with secrets_readable=false so the UI can prompt for a new
    password instead.
    """
    try:
        secrets = decrypt_secrets(conn.secrets_encrypted or "")
        readable = True
    except Exception:
        logger.warning(
            "Connection %s (%s): stored secret does not decrypt with the current "
            "CT_SECRET_KEY; re-enter its password to repair it", conn.name, conn.id,
        )
        secrets, readable = {}, False
    has_secret = {name: bool(secrets.get(name)) for name in secret_field_names(conn.conn_type)}
    return ConnectionResponse(
        id=conn.id, name=conn.name, description=conn.description,
        conn_type=conn.conn_type, enabled=conn.enabled, params=conn.params,
        has_secret=has_secret, secrets_readable=readable,
        created_at=conn.created_at, updated_at=conn.updated_at,
    )


@router.get("", response_model=list[ConnectionResponse])
async def list_connections(
    enabled: bool | None = Query(None),
    conn_type: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Connection).order_by(Connection.name)
    if enabled is not None:
        stmt = stmt.where(Connection.enabled == enabled)
    if conn_type is not None:
        stmt = stmt.where(Connection.conn_type == conn_type)
    rows = (await db.execute(stmt)).scalars().all()
    return [_to_response(c) for c in rows]


@router.get("/{conn_id}", response_model=ConnectionResponse)
async def get_connection(conn_id: str, db: AsyncSession = Depends(get_db)):
    conn = (await db.execute(select(Connection).where(Connection.id == conn_id))).scalar_one_or_none()
    if not conn:
        raise HTTPException(404, "Connection not found")
    return _to_response(conn)


@router.post("", response_model=ConnectionResponse, status_code=201)
async def create_connection(data: ConnectionCreate, db: AsyncSession = Depends(get_db)):
    if data.conn_type not in CONN_TYPES:
        raise HTTPException(400, f"Unknown conn_type {data.conn_type!r}")
    params, secrets = split_fields(data.conn_type, data.fields)
    conn = Connection(
        name=data.name, description=data.description, conn_type=data.conn_type,
        enabled=data.enabled, params=params, secrets_encrypted=encrypt_secrets(secrets),
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)
    return _to_response(conn)


@router.patch("/{conn_id}", response_model=ConnectionResponse)
async def update_connection(conn_id: str, data: ConnectionUpdate, db: AsyncSession = Depends(get_db)):
    conn = (await db.execute(select(Connection).where(Connection.id == conn_id))).scalar_one_or_none()
    if not conn:
        raise HTTPException(404, "Connection not found")

    # Names are stable identifiers: CDC references a connection by name via
    # CDC_SOURCE_CONNECTION, so a silent rename would break that lookup. Reject
    # a rename rather than orphan the reference; callers should create a new
    # connection instead. (DELETE already guards feed references with a 409.)
    if data.name is not None and data.name != conn.name:
        raise HTTPException(
            409,
            "Connection name is immutable (it may be referenced by name, e.g. "
            "CDC_SOURCE_CONNECTION); create a new connection instead of renaming.",
        )
    if data.description is not None:
        conn.description = data.description
    if data.enabled is not None:
        conn.enabled = data.enabled

    if data.fields is not None:
        new_params, new_secrets = split_fields(conn.conn_type, data.fields)
        # merge params (only provided keys change)
        merged_params = dict(conn.params)
        merged_params.update(new_params)
        conn.params = merged_params
        # merge secrets: a provided non-empty value replaces; blank/absent preserves.
        # An unreadable stored secret starts from empty rather than raising, so entering
        # a new password repairs the connection instead of hitting the same wall.
        try:
            stored = decrypt_secrets(conn.secrets_encrypted or "")
        except Exception:
            logger.warning(
                "Connection %s: replacing a secret that no longer decrypts", conn.name
            )
            stored = {}
        for k, v in new_secrets.items():
            if v:
                stored[k] = v
        conn.secrets_encrypted = encrypt_secrets(stored)

    await db.commit()
    await db.refresh(conn)

    # If this connection is the currently-designated event-storage connection,
    # push the edit (host/secret/enabled change, etc.) into the /values
    # ClickHouse client immediately -- mirroring the settings PUT handler --
    # so it doesn't keep querying a stale target until ct-api restarts.
    designated = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY, AppSetting.value == conn_id)
    )).scalar_one_or_none()
    if designated is not None:
        try:
            from app.event_connection import refresh_event_clickhouse
            await refresh_event_clickhouse(db)
        except Exception:
            logger.exception("Failed to refresh /values ClickHouse client after connection edit")

    return _to_response(conn)


@router.delete("/{conn_id}", status_code=204)
async def delete_connection(conn_id: str, db: AsyncSession = Depends(get_db)):
    conn = (await db.execute(select(Connection).where(Connection.id == conn_id))).scalar_one_or_none()
    if not conn:
        raise HTTPException(404, "Connection not found")
    ref = (await db.execute(
        select(BatchFeed.id).where(
            (BatchFeed.source_connection_id == conn_id) | (BatchFeed.target_connection_id == conn_id)
        ).limit(1)
    )).scalar_one_or_none()
    if ref is not None:
        raise HTTPException(409, "Connection is referenced by a batch feed")
    designated = (await db.execute(
        select(AppSetting).where(
            AppSetting.key.in_((EVENT_CH_KEY, QUERY_CH_KEY, ODATA_CH_KEY)),
            AppSetting.value == conn_id
        ).limit(1)
    )).scalar_one_or_none()
    if designated is not None:
        raise HTTPException(
            409, "Connection is designated as the event storage, query or OData connection")
    await db.delete(conn)
    await db.commit()


def _resolved_payload(conn: Connection) -> dict:
    return {
        "id": conn.id, "name": conn.name, "conn_type": conn.conn_type,
        "params": conn.params, "secrets": decrypt_secrets(conn.secrets_encrypted or ""),
    }


def _check_internal(token: str | None) -> None:
    internal_token = app.config.settings.internal_token
    if not internal_token or token != internal_token:
        raise HTTPException(401, "invalid internal token")


@router.get("/for-event-store/resolved", include_in_schema=False)
async def resolve_event_store_connection(
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    _check_internal(x_internal_token)
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        raise HTTPException(404, "No event storage connection designated")
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if not conn or not conn.enabled or conn.conn_type != "clickhouse":
        raise HTTPException(
            409, "Designated event storage connection is missing, disabled, or not clickhouse"
        )
    return _resolved_payload(conn)


@router.get("/for-query/resolved", include_in_schema=False)
async def resolve_query_connection(
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """The connection ct-query should use: the designated query connection,
    falling back to the event-storage connection when no query pointer is set."""
    _check_internal(x_internal_token)
    for key in (QUERY_CH_KEY, EVENT_CH_KEY):
        row = (await db.execute(
            select(AppSetting).where(AppSetting.key == key)
        )).scalar_one_or_none()
        if not row or not row.value:
            continue
        conn = (await db.execute(
            select(Connection).where(Connection.id == row.value)
        )).scalar_one_or_none()
        if conn and conn.enabled and conn.conn_type == "clickhouse":
            return _resolved_payload(conn)
    raise HTTPException(404, "No query or event storage connection designated")


@router.get("/for-odata/resolved", include_in_schema=False)
async def resolve_odata_connection(
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """The connection ct-odata reads data with. No fallback: the query and event
    connections may sign in as a service account that reads every tenant."""
    _check_internal(x_internal_token)
    conn = await designated_odata_connection(db)
    if conn is None:
        raise HTTPException(404, "No OData connection designated")
    return _resolved_payload(conn)


async def designated_odata_connection(db: AsyncSession) -> Connection | None:
    """The enabled ClickHouse connection designated for OData, or None."""
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == ODATA_CH_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        return None
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if conn and conn.enabled and conn.conn_type == "clickhouse":
        return conn
    return None


@router.get("/for-cdc-source/resolved", include_in_schema=False)
async def resolve_cdc_source_connection(
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """The DB2 connection cdc-service polls.

    404 when nothing is chosen: the caller then falls back to its DB2_DSN env, which
    is how the service behaved before this setting existed. 409 when a choice exists
    but is unusable, so a misconfiguration is not silently mistaken for "unset".
    """
    _check_internal(x_internal_token)
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == CDC_SOURCE_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        raise HTTPException(404, "No cdc source connection chosen")
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if not conn or not conn.enabled or conn.conn_type != "db2":
        raise HTTPException(
            409, "Chosen cdc source connection is missing, disabled, or not db2"
        )
    return _resolved_payload(conn)


@router.get("/{conn_id}/resolved", include_in_schema=False)
async def resolve_connection(
    conn_id: str,
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    _check_internal(x_internal_token)
    conn = (await db.execute(select(Connection).where(Connection.id == conn_id))).scalar_one_or_none()
    if not conn:
        raise HTTPException(404, "Connection not found")
    return _resolved_payload(conn)


@router.get("/by-name/{name}/resolved", include_in_schema=False)
async def resolve_connection_by_name(
    name: str,
    x_internal_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    _check_internal(x_internal_token)
    conn = (await db.execute(select(Connection).where(Connection.name == name))).scalar_one_or_none()
    if not conn:
        raise HTTPException(404, "Connection not found")
    return _resolved_payload(conn)
