# Event ClickHouse Connection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an operator designate, in the UI, which named ClickHouse connection stores the event tables, and have ct-event-store, ct-writer, and ct-api's `/values` reader all resolve that one connection (with `CLICKHOUSE_*` env as a non-breaking fallback).

**Architecture:** A single key-value setting in `ct_config` (`app_settings.event_clickhouse_connection_id`) points at a `connections.id`. ct-api owns the setting and the Fernet key; the two worker services resolve the designated connection over the token-gated internal endpoint `GET /connections/for-event-store/resolved` exactly like cdc's `dsn_resolver`. ct-api's own `/values` reader resolves it locally (it already holds the key) and refreshes the cached ClickHouse client on startup and whenever the setting is changed.

**Tech Stack:** FastAPI + async SQLAlchemy + asyncpg (ct-api), `clickhouse-connect`, `requests` (workers), React 19 + TanStack Query + Tailwind (ct_config), pytest.

## Global Constraints

- Python 3.12+ modern type hints (`str | None`, not `Optional[str]`).
- Secrets are encrypted with Fernet keyed by `CT_SECRET_KEY`; decrypted plaintext only ever leaves ct-api over the `X-Internal-Token`-gated `/resolved` endpoints (`CT_INTERNAL_TOKEN`), which are `include_in_schema=False`.
- Absence of the setting == "not designated" → every consumer falls back to its existing `CLICKHOUSE_*` env. First deploy must be non-breaking.
- The setting key constant is `event_clickhouse_connection_id`, exposed as `EVENT_CH_KEY` in `app/models/app_setting.py`. Reuse it everywhere; never re-spell the literal.
- Follow existing patterns: models per `app/models/connection.py`; routes/tests per `app/api/routes/connections.py` + `tests/test_connections_api.py`; worker resolver per `ct_csnx/dsn_resolver.py` + `ct_csnx/tests/test_dsn_resolution.py`; UI per `ct_config/src/api/connections.ts` + `hooks/useConnections.ts`.
- ct-api tests use the `client` / `db_session` fixtures in `ct_api/tests/conftest.py`; the `db_session` fixture only creates a hand-picked subset of tables — new tables must be added to its `wanted` list.

---

### Task 1: `app_settings` model, migration, and test-fixture wiring

**Files:**
- Create: `ct_api/app/models/app_setting.py`
- Modify: `ct_api/app/models/__init__.py`
- Create: `ct_api/alembic/versions/009_add_app_settings.py`
- Modify: `ct_api/tests/conftest.py:24-30` (add `app_settings` to `wanted`)
- Test: `ct_api/tests/test_app_settings_model.py`

**Interfaces:**
- Produces: `AppSetting` ORM model (`__tablename__ = "app_settings"`, columns `key: str` PK, `value: str | None`, plus `created_at`/`updated_at` from `TimestampMixin`); module constant `EVENT_CH_KEY = "event_clickhouse_connection_id"`.

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_app_settings_model.py`:

```python
import pytest
from sqlalchemy import select
from app.models.app_setting import AppSetting, EVENT_CH_KEY


@pytest.mark.asyncio
async def test_app_setting_insert_and_read(db_session):
    db_session.add(AppSetting(key=EVENT_CH_KEY, value="conn-123"))
    await db_session.commit()
    row = (await db_session.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one()
    assert row.value == "conn-123"


def test_event_key_constant():
    assert EVENT_CH_KEY == "event_clickhouse_connection_id"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_app_settings_model.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.models.app_setting'`.

- [ ] **Step 3: Create the model**

Create `ct_api/app/models/app_setting.py`:

```python
from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin

# Well-known key for the UI-designated ClickHouse connection that stores events.
EVENT_CH_KEY = "event_clickhouse_connection_id"


class AppSetting(Base, TimestampMixin):
    """Key-value store for global singleton settings (one row per key)."""
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
```

- [ ] **Step 4: Register the model**

In `ct_api/app/models/__init__.py`, add the import after the `Connection` import (line 10) and add `"AppSetting"` to `__all__`:

```python
from app.models.connection import Connection
from app.models.app_setting import AppSetting
from app.models.atlas import Board, Card, Alert, AlertRead, UserPref
```

```python
    "Connection",
    "AppSetting",
    "Board", "Card", "Alert", "AlertRead", "UserPref",
```

- [ ] **Step 5: Add the table to the test fixture**

In `ct_api/tests/conftest.py`, extend the `wanted` comprehension condition (currently ends `or name == "connections"`) to also include `app_settings`:

```python
            or name == "connections"
            or name == "app_settings"
            or name in ("event_types", "event_fields", "metrics", "accumulators")
```

- [ ] **Step 6: Create the Alembic migration**

Create `ct_api/alembic/versions/009_add_app_settings.py`:

```python
"""add app_settings key-value table

Revision ID: 009_add_app_settings
Revises: 008_add_connections
Create Date: 2026-07-15
"""
from alembic import op
import sqlalchemy as sa

revision = "009_add_app_settings"
down_revision = "008_add_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
```

- [ ] **Step 7: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_app_settings_model.py -v`
Expected: PASS (2 passed).

- [ ] **Step 8: Commit**

```bash
git add ct_api/app/models/app_setting.py ct_api/app/models/__init__.py ct_api/alembic/versions/009_add_app_settings.py ct_api/tests/conftest.py ct_api/tests/test_app_settings_model.py
git commit -m "feat(ct-api): app_settings key-value model + migration"
```

---

### Task 2: Settings API — GET/PUT `/settings/event-clickhouse-connection`

**Files:**
- Create: `ct_api/app/schemas/app_setting.py`
- Create: `ct_api/app/api/routes/settings.py`
- Modify: `ct_api/app/main.py:6-11` (import) and `:69-83` (include_router)
- Test: `ct_api/tests/test_settings_api.py`

**Interfaces:**
- Consumes: `AppSetting`, `EVENT_CH_KEY` (Task 1); `refresh_event_clickhouse(db)` (Task 4) — imported lazily inside the PUT handler so Task 2 is testable before Task 4 lands (see Step 3 note).
- Produces: `GET /api/v1/settings/event-clickhouse-connection` → `{connection_id, connection_name, conn_type}` (nulls when unset); `PUT` with body `{connection_id: str | null}` → same shape; validates target exists + enabled + `conn_type == "clickhouse"` (else 422). Schemas `EventClickhouseConnectionResponse`, `EventClickhouseConnectionUpdate`.

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_settings_api.py`:

```python
import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    import importlib
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


async def _make_ch_conn(client, name="ch-cloud", enabled=True):
    body = {"name": name, "conn_type": "clickhouse", "enabled": enabled,
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "ct_events",
                       "secure": True, "password": "pw"}}
    r = await client.post("/api/v1/connections", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_get_unset_returns_nulls(client):
    r = await client.get("/api/v1/settings/event-clickhouse-connection")
    assert r.status_code == 200
    assert r.json() == {"connection_id": None, "connection_name": None, "conn_type": None}


async def test_put_then_get_roundtrip(client):
    cid = await _make_ch_conn(client)
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 200, r.text
    assert r.json()["connection_id"] == cid
    assert r.json()["conn_type"] == "clickhouse"

    g = await client.get("/api/v1/settings/event-clickhouse-connection")
    assert g.json()["connection_id"] == cid
    assert g.json()["connection_name"] == "ch-cloud"


async def test_put_rejects_non_clickhouse(client):
    body = {"name": "db2-a", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 422


async def test_put_rejects_disabled(client):
    cid = await _make_ch_conn(client, name="ch-off", enabled=False)
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 422


async def test_put_rejects_missing(client):
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": "nope"})
    assert r.status_code == 422


async def test_put_null_clears(client):
    cid = await _make_ch_conn(client)
    await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": None})
    assert r.status_code == 200
    assert r.json()["connection_id"] is None
    g = await client.get("/api/v1/settings/event-clickhouse-connection")
    assert g.json()["connection_id"] is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_settings_api.py -v`
Expected: FAIL — 404s (route not registered) / import error.

- [ ] **Step 3: Create the schemas**

Create `ct_api/app/schemas/app_setting.py`:

```python
from pydantic import BaseModel


class EventClickhouseConnectionResponse(BaseModel):
    connection_id: str | None = None
    connection_name: str | None = None
    conn_type: str | None = None


class EventClickhouseConnectionUpdate(BaseModel):
    connection_id: str | None = None
```

- [ ] **Step 4: Create the router**

Create `ct_api/app/api/routes/settings.py`. Note: `refresh_event_clickhouse` is imported inside the handler (not at module top) so this router loads and its GET/PUT validation tests pass before Task 4 exists; the import is wrapped in try/except so a missing module never breaks the PUT:

```python
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.app_setting import AppSetting, EVENT_CH_KEY
from app.models.connection import Connection
from app.schemas.app_setting import (
    EventClickhouseConnectionResponse,
    EventClickhouseConnectionUpdate,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["settings"])


async def _current(db: AsyncSession) -> EventClickhouseConnectionResponse:
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        return EventClickhouseConnectionResponse()
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if not conn:
        return EventClickhouseConnectionResponse()
    return EventClickhouseConnectionResponse(
        connection_id=conn.id, connection_name=conn.name, conn_type=conn.conn_type,
    )


@router.get("/event-clickhouse-connection", response_model=EventClickhouseConnectionResponse)
async def get_event_clickhouse_connection(db: AsyncSession = Depends(get_db)):
    return await _current(db)


@router.put("/event-clickhouse-connection", response_model=EventClickhouseConnectionResponse)
async def set_event_clickhouse_connection(
    data: EventClickhouseConnectionUpdate,
    db: AsyncSession = Depends(get_db),
):
    if data.connection_id:
        conn = (await db.execute(
            select(Connection).where(Connection.id == data.connection_id)
        )).scalar_one_or_none()
        if not conn:
            raise HTTPException(422, "connection_id does not exist")
        if not conn.enabled:
            raise HTTPException(422, "connection is disabled")
        if conn.conn_type != "clickhouse":
            raise HTTPException(422, "connection is not a clickhouse connection")

    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one_or_none()
    if row is None:
        db.add(AppSetting(key=EVENT_CH_KEY, value=(data.connection_id or None)))
    else:
        row.value = data.connection_id or None
    await db.commit()

    # Push the new target into this process's /values ClickHouse client.
    try:
        from app.event_connection import refresh_event_clickhouse
        await refresh_event_clickhouse(db)
    except Exception:
        logger.exception("Failed to refresh /values ClickHouse client after settings change")

    return await _current(db)
```

- [ ] **Step 5: Register the router**

In `ct_api/app/main.py`, add `settings` to the route import block (lines 6-11):

```python
from app.api.routes import (
    event_types, accumulators, metrics, tags,
    cdc_mappings, entity_trackers, entities, batch_feeds,
    atlas_boards, atlas_alerts, atlas_prefs, atlas_assistant, atlas_groups,
    values, connections, settings,
)
```

And add the include after the `connections` router (line 83):

```python
app.include_router(connections.router, prefix="/api/v1")
app.include_router(settings.router, prefix="/api/v1")
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_settings_api.py -v`
Expected: PASS (6 passed). The `refresh_event_clickhouse` import fails silently (module not yet created) but the try/except keeps PUT green.

- [ ] **Step 7: Commit**

```bash
git add ct_api/app/schemas/app_setting.py ct_api/app/api/routes/settings.py ct_api/app/main.py ct_api/tests/test_settings_api.py
git commit -m "feat(ct-api): settings API for event ClickHouse connection"
```

---

### Task 3: Internal resolve endpoint + delete guard

**Files:**
- Modify: `ct_api/app/api/routes/connections.py` (add import; add `/for-event-store/resolved` route *before* the `/{conn_id}/resolved` route; extend `delete_connection`)
- Test: `ct_api/tests/test_for_event_store_resolved.py`

**Interfaces:**
- Consumes: `AppSetting`, `EVENT_CH_KEY` (Task 1); existing `_check_internal`, `_resolved_payload`, `app.config.settings.internal_token`.
- Produces: `GET /api/v1/connections/for-event-store/resolved` (internal, token-gated, `include_in_schema=False`) → `{id, name, conn_type, params, secrets}`; 404 when unset, 409 when the pointed-at connection is missing/disabled/not clickhouse. `DELETE /connections/{id}` now returns 409 when the connection is the designated event store.

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_for_event_store_resolved.py`:

```python
import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("CT_INTERNAL_TOKEN", "tok")
    import importlib
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


HDR = {"X-Internal-Token": "tok"}


async def _make_ch_conn(client, name="ch-cloud"):
    body = {"name": name, "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "ct_events",
                       "secure": True, "password": "pw"}}
    return (await client.post("/api/v1/connections", json=body)).json()["id"]


async def test_resolved_requires_token(client):
    r = await client.get("/api/v1/connections/for-event-store/resolved")
    assert r.status_code == 401


async def test_resolved_404_when_unset(client):
    r = await client.get("/api/v1/connections/for-event-store/resolved", headers=HDR)
    assert r.status_code == 404


async def test_resolved_returns_secrets(client):
    cid = await _make_ch_conn(client)
    await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    r = await client.get("/api/v1/connections/for-event-store/resolved", headers=HDR)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["conn_type"] == "clickhouse"
    assert data["params"]["host"] == "h"
    assert data["secrets"]["password"] == "pw"


async def test_delete_blocked_when_designated(client):
    cid = await _make_ch_conn(client)
    await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    r = await client.delete(f"/api/v1/connections/{cid}")
    assert r.status_code == 409
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_for_event_store_resolved.py -v`
Expected: FAIL — resolve endpoint 404-not-found routing / delete returns 204 instead of 409.

- [ ] **Step 3: Add the import**

In `ct_api/app/api/routes/connections.py`, after the `from app.models.connection import Connection` line (line 8), add:

```python
from app.models.app_setting import AppSetting, EVENT_CH_KEY
```

- [ ] **Step 4: Add the resolve route BEFORE the `/{conn_id}/resolved` route**

This is critical: `/connections/for-event-store/resolved` would otherwise be captured by the `/{conn_id}/resolved` param route (with `conn_id="for-event-store"`). FastAPI matches in definition order, so insert this new route immediately after the `_check_internal` function (line ~142) and *before* the existing `@router.get("/{conn_id}/resolved", ...)` definition:

```python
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
```

- [ ] **Step 5: Extend the delete guard**

In `delete_connection` (lines 115-128), after the existing batch-feed reference check that raises 409, and before `await db.delete(conn)`, add:

```python
    designated = (await db.execute(
        select(AppSetting).where(
            AppSetting.key == EVENT_CH_KEY, AppSetting.value == conn_id
        )
    )).scalar_one_or_none()
    if designated is not None:
        raise HTTPException(409, "Connection is designated as the event storage connection")
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_for_event_store_resolved.py -v`
Expected: PASS (4 passed).

- [ ] **Step 7: Run the full connections suite (no regressions)**

Run: `cd ct_api && python -m pytest tests/test_connections_api.py -v`
Expected: PASS (all existing tests still green).

- [ ] **Step 8: Commit**

```bash
git add ct_api/app/api/routes/connections.py ct_api/tests/test_for_event_store_resolved.py
git commit -m "feat(ct-api): internal for-event-store/resolved endpoint + delete guard"
```

---

### Task 4: ct-api `/values` reader resolves the designated connection

**Files:**
- Modify: `ct_api/app/clickhouse.py` (add `_override` + `set_clickhouse_params`, make `_get_client` honor it)
- Create: `ct_api/app/event_connection.py`
- Modify: `ct_api/app/main.py` lifespan (best-effort resolve on startup)
- Test: `ct_api/tests/test_clickhouse_override.py`, `ct_api/tests/test_event_connection_resolve.py`

**Interfaces:**
- Consumes: `AppSetting`, `EVENT_CH_KEY` (Task 1); `decrypt_secrets` (existing).
- Produces: `app.clickhouse.set_clickhouse_params(params: dict | None)` — sets a module override (kwargs for `clickhouse_connect.get_client`: `host, port, username, password, database, secure`) and clears the cached client. `app.event_connection.resolve_event_clickhouse_params(db) -> dict | None` and `refresh_event_clickhouse(db) -> None` (called by Task 2's PUT and by startup).

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_clickhouse_override.py`:

```python
import pytest
from app import clickhouse


@pytest.fixture(autouse=True)
def _reset():
    yield
    clickhouse.set_clickhouse_params(None)


def test_override_used_when_set(monkeypatch):
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(clickhouse.clickhouse_connect, "get_client", fake_get_client)
    clickhouse.set_clickhouse_params({
        "host": "cloud.example", "port": 8443, "username": "ct_ingest",
        "password": "pw", "database": "ct_events", "secure": True,
    })
    clickhouse._get_client()
    assert captured["host"] == "cloud.example"
    assert captured["secure"] is True


def test_env_used_when_override_cleared(monkeypatch):
    captured = {}
    monkeypatch.setattr(clickhouse.clickhouse_connect, "get_client",
                        lambda **k: captured.update(k) or object())
    monkeypatch.setenv("CLICKHOUSE_HOST", "clickhouse")
    clickhouse.set_clickhouse_params(None)
    clickhouse._get_client()
    assert captured["host"] == "clickhouse"
```

Create `ct_api/tests/test_event_connection_resolve.py`:

```python
import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    import importlib
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


@pytest.mark.asyncio
async def test_resolve_returns_none_when_unset(db_session):
    from app.event_connection import resolve_event_clickhouse_params
    assert await resolve_event_clickhouse_params(db_session) is None


@pytest.mark.asyncio
async def test_resolve_builds_params_from_connection(db_session):
    from app.crypto import encrypt_secrets
    from app.models.connection import Connection
    from app.models.app_setting import AppSetting, EVENT_CH_KEY
    from app.event_connection import resolve_event_clickhouse_params

    conn = Connection(
        name="ch-cloud", conn_type="clickhouse", enabled=True,
        params={"host": "cloud", "port": "8443", "user": "ct_ingest",
                "database": "ct_events", "secure": True},
        secrets_encrypted=encrypt_secrets({"password": "pw"}),
    )
    db_session.add(conn)
    await db_session.flush()
    db_session.add(AppSetting(key=EVENT_CH_KEY, value=conn.id))
    await db_session.commit()

    params = await resolve_event_clickhouse_params(db_session)
    assert params == {
        "host": "cloud", "port": 8443, "username": "ct_ingest",
        "password": "pw", "database": "ct_events", "secure": True,
    }
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_clickhouse_override.py tests/test_event_connection_resolve.py -v`
Expected: FAIL — `set_clickhouse_params` / `app.event_connection` do not exist.

- [ ] **Step 3: Rewrite `ct_api/app/clickhouse.py`**

Replace the file with:

```python
"""Thin synchronous ClickHouse query wrapper for the /values endpoint.

The client target is env-based by default, but can be overridden at runtime via
set_clickhouse_params() when the operator designates an event-storage ClickHouse
connection in the UI. _get_client is module-level (not inlined) so tests can
monkeypatch it; it is memoized and the cache is cleared whenever the override
changes.
"""

import os
from functools import lru_cache

import clickhouse_connect

# When not None, these kwargs (host/port/username/password/database/secure) are
# passed to clickhouse_connect.get_client instead of the CLICKHOUSE_* env values.
_override: dict | None = None


def set_clickhouse_params(params: dict | None) -> None:
    """Set (or clear, with None) the runtime ClickHouse target and drop the
    cached client so the next query reconnects to the new target."""
    global _override
    _override = params
    _get_client.cache_clear()


@lru_cache(maxsize=1)
def _get_client():
    if _override is not None:
        return clickhouse_connect.get_client(**_override)
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "ct"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        database=os.getenv("CLICKHOUSE_DATABASE", "ct_events"),
        secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    )


def ch_query(sql: str, params: dict[str, object]) -> list[tuple]:
    return _get_client().query(sql, parameters=params).result_rows


def get_ch_query():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_query
```

- [ ] **Step 4: Create `ct_api/app/event_connection.py`**

```python
"""Resolve the UI-designated ClickHouse connection for local (/values) use.

ct-api owns the Fernet key, so it decrypts the designated connection's secrets
in-process (no HTTP hop) and pushes the target into app.clickhouse.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clickhouse
from app.crypto import decrypt_secrets
from app.models.app_setting import AppSetting, EVENT_CH_KEY
from app.models.connection import Connection


def _as_int(value, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _as_bool(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


async def resolve_event_clickhouse_params(db: AsyncSession) -> dict | None:
    """Return clickhouse_connect.get_client kwargs for the designated event
    connection, or None when unset / invalid (caller falls back to env)."""
    row = (await db.execute(
        select(AppSetting).where(AppSetting.key == EVENT_CH_KEY)
    )).scalar_one_or_none()
    if not row or not row.value:
        return None
    conn = (await db.execute(
        select(Connection).where(Connection.id == row.value)
    )).scalar_one_or_none()
    if not conn or not conn.enabled or conn.conn_type != "clickhouse":
        return None
    p = conn.params or {}
    s = decrypt_secrets(conn.secrets_encrypted or "")
    return {
        "host": p.get("host", ""),
        "port": _as_int(p.get("port"), 8443),
        "username": p.get("user", ""),
        "password": s.get("password", ""),
        "database": p.get("database", "ct_events"),
        "secure": _as_bool(p.get("secure"), True),
    }


async def refresh_event_clickhouse(db: AsyncSession) -> None:
    """Resolve the designated connection and push it into the /values client."""
    clickhouse.set_clickhouse_params(await resolve_event_clickhouse_params(db))
```

- [ ] **Step 5: Resolve on ct-api startup**

In `ct_api/app/main.py` lifespan, after the `seed_connections` block (line ~47) and before `yield`, add a best-effort resolve so a designation set in a previous run is honored on boot:

```python
    try:
        from app.event_connection import refresh_event_clickhouse
        async with async_session() as session:
            await refresh_event_clickhouse(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("event clickhouse resolve failed (non-fatal)")
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_clickhouse_override.py tests/test_event_connection_resolve.py -v`
Expected: PASS (4 passed).

- [ ] **Step 7: Run the values suite (no regressions)**

Run: `cd ct_api && python -m pytest tests/test_values.py -v`
Expected: PASS (the `get_ch_query` dependency override is unchanged, so these are unaffected).

- [ ] **Step 8: Commit**

```bash
git add ct_api/app/clickhouse.py ct_api/app/event_connection.py ct_api/app/main.py ct_api/tests/test_clickhouse_override.py ct_api/tests/test_event_connection_resolve.py
git commit -m "feat(ct-api): /values reader resolves designated ClickHouse connection"
```

---

### Task 5: ct-event-store resolves the designated connection

**Files:**
- Create: `ct_event_store/event_conn.py`
- Modify: `ct_event_store/config.py` (add `ct_api_url`, `internal_token`)
- Modify: `ct_event_store/service.py:55-61` (resolve before building the sink)
- Test: `ct_event_store/tests/test_event_conn.py`

**Interfaces:**
- Consumes: `GET {ct_api_url}/connections/for-event-store/resolved` with header `X-Internal-Token` (Task 3).
- Produces: `event_conn.resolve_event_clickhouse(config) -> None` — mutates `config.clickhouse_{host,port,user,password,database,secure}` in place on success; leaves them untouched on 404 / non-clickhouse / any error.

- [ ] **Step 1: Write the failing test**

Create `ct_event_store/tests/test_event_conn.py` (mirrors `ct_csnx/tests/test_dsn_resolution.py` — self-inserts the service dir on `sys.path`):

```python
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_conn  # noqa: E402


class _Cfg:
    ct_api_url = "http://api/api/v1"
    internal_token = "tok"
    clickhouse_host = "localenv"
    clickhouse_port = 8123
    clickhouse_user = "ct"
    clickhouse_password = "local"
    clickhouse_database = "ct_events"
    clickhouse_secure = False


class _Resp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_no_api_url_leaves_env(monkeypatch):
    cfg = _Cfg()
    cfg.ct_api_url = ""
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "localenv"


def test_overwrites_from_connection(monkeypatch):
    cfg = _Cfg()
    payload = {"conn_type": "clickhouse",
               "params": {"host": "cloud", "port": "8443", "user": "ct_ingest",
                          "database": "ct_events", "secure": True},
               "secrets": {"password": "pw"}}
    monkeypatch.setattr(event_conn.requests, "get", lambda *a, **k: _Resp(200, payload))
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "cloud"
    assert cfg.clickhouse_port == 8443
    assert cfg.clickhouse_user == "ct_ingest"
    assert cfg.clickhouse_password == "pw"
    assert cfg.clickhouse_secure is True


def test_404_leaves_env(monkeypatch):
    cfg = _Cfg()
    monkeypatch.setattr(event_conn.requests, "get", lambda *a, **k: _Resp(404))
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "localenv"


def test_error_leaves_env(monkeypatch):
    cfg = _Cfg()
    def boom(*a, **k):
        raise Exception("down")
    monkeypatch.setattr(event_conn.requests, "get", boom)
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "localenv"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_event_store && python -m pytest tests/test_event_conn.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'event_conn'`.

- [ ] **Step 3: Create `ct_event_store/event_conn.py`**

```python
"""Resolve the UI-designated event-store ClickHouse connection from ct-api.

Mirrors ct_csnx/dsn_resolver.py: fetch the token-gated /resolved endpoint and,
on success, overwrite the config's clickhouse_* attributes in place. Any failure
(no api url/token, 404 = not designated, wrong type, ct-api down) leaves the
CLICKHOUSE_* env values untouched.
"""

import logging

import requests

logger = logging.getLogger(__name__)


def _as_int(value, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _as_bool(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def resolve_event_clickhouse(config) -> None:
    api_url = getattr(config, "ct_api_url", "") or ""
    token = getattr(config, "internal_token", "") or ""
    if not api_url or not token:
        return
    url = f"{api_url.rstrip('/')}/connections/for-event-store/resolved"
    try:
        resp = requests.get(url, headers={"X-Internal-Token": token}, timeout=10)
        if resp.status_code == 404:
            logger.info("No event storage connection designated; using env ClickHouse config")
            return
        resp.raise_for_status()
        data = resp.json()
        if data.get("conn_type") != "clickhouse":
            logger.warning("Designated event connection is not clickhouse; using env config")
            return
        p = data.get("params", {}) or {}
        s = data.get("secrets", {}) or {}
        config.clickhouse_host = p.get("host", "")
        config.clickhouse_port = _as_int(p.get("port"), 8443)
        config.clickhouse_user = p.get("user", "")
        config.clickhouse_password = s.get("password", "")
        config.clickhouse_database = p.get("database", "ct_events")
        config.clickhouse_secure = _as_bool(p.get("secure"), True)
        logger.info(
            "Resolved event ClickHouse connection host=%s db=%s secure=%s",
            config.clickhouse_host, config.clickhouse_database, config.clickhouse_secure,
        )
    except Exception:
        logger.warning("Could not resolve event ClickHouse connection at %s; using env config",
                       url, exc_info=True)
```

- [ ] **Step 4: Add config fields**

In `ct_event_store/config.py`, add to the `Config` dataclass (after the Redis fields, before the sink selection block):

```python
    # --- ct-api (for resolving the UI-designated ClickHouse connection) ---
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", ""))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
```

- [ ] **Step 5: Resolve before building the sink**

In `ct_event_store/service.py` `main()`, between `config = Config()` (line 55) and the `logger.info("Event Store starting ...")` call, add:

```python
    if config.event_sink.lower().strip() == "clickhouse":
        from event_conn import resolve_event_clickhouse
        resolve_event_clickhouse(config)
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd ct_event_store && python -m pytest tests/test_event_conn.py -v`
Expected: PASS (4 passed).

- [ ] **Step 7: Run the event-store suite (no regressions)**

Run: `cd ct_event_store && python -m pytest -v`
Expected: PASS (existing sink/buffer tests unaffected).

- [ ] **Step 8: Commit**

```bash
git add ct_event_store/event_conn.py ct_event_store/config.py ct_event_store/service.py ct_event_store/tests/test_event_conn.py
git commit -m "feat(ct-event-store): resolve UI-designated ClickHouse connection"
```

---

### Task 6: ct-writer resolves the designated connection

**Files:**
- Create: `ct_writer/event_conn.py` (identical to Task 5's module)
- Modify: `ct_writer/config.py` (add `internal_token`; `ct_api_url` already present)
- Modify: `ct_writer/service.py:129-133` (resolve before constructing the writer)
- Test: `ct_writer/tests/test_event_conn.py`

**Interfaces:**
- Consumes: same `/connections/for-event-store/resolved` endpoint (Task 3).
- Produces: `event_conn.resolve_event_clickhouse(config) -> None` (same contract as Task 5).

- [ ] **Step 1: Write the failing test**

Create `ct_writer/tests/test_event_conn.py` with the **exact same content** as `ct_event_store/tests/test_event_conn.py` from Task 5, Step 1 (copy verbatim — the module contract is identical, and the two services share no package).

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_writer && python -m pytest tests/test_event_conn.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'event_conn'`.

- [ ] **Step 3: Create `ct_writer/event_conn.py`**

Copy the **exact same content** as `ct_event_store/event_conn.py` from Task 5, Step 3 (verbatim).

- [ ] **Step 4: Add the config field**

In `ct_writer/config.py`, add to the `Config` dataclass in the "Config API" section (after `refresh_interval_s`, line ~19):

```python
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
```

- [ ] **Step 5: Resolve before constructing the writer**

In `ct_writer/service.py` `main()`, between `config = Config()` (line 129) and `writer = ClickHouseWriter(config)` (line 132), add:

```python
    from event_conn import resolve_event_clickhouse
    resolve_event_clickhouse(config)
```

(Place it before the existing `logger.info("ct-writer starting ...")` line is fine too, as long as it runs before `ClickHouseWriter(config)`.)

- [ ] **Step 6: Run test to verify it passes**

Run: `cd ct_writer && python -m pytest tests/test_event_conn.py -v`
Expected: PASS (4 passed).

- [ ] **Step 7: Run the writer suite (no regressions)**

Run: `cd ct_writer && python -m pytest -v`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add ct_writer/event_conn.py ct_writer/config.py ct_writer/service.py ct_writer/tests/test_event_conn.py
git commit -m "feat(ct-writer): resolve UI-designated ClickHouse connection"
```

---

### Task 7: Wire the workers to ct-api in docker-compose

**Files:**
- Modify: `docker-compose.yml` (`ct-event-store-clickhouse` and `ct-writer` service blocks)

**Interfaces:**
- Consumes: nothing new; supplies `CT_API_URL` / `CT_INTERNAL_TOKEN` to the two workers so their resolvers (Tasks 5-6) are active. `CLICKHOUSE_*` env stays as the fallback.

- [ ] **Step 1: Add ct-api wiring to `ct-event-store-clickhouse`**

In `docker-compose.yml`, in the `ct-event-store-clickhouse` service: add `ct-api` to `depends_on` and two envs. The block becomes:

```yaml
  ct-event-store-clickhouse:
    build:
      context: ./ct_event_store
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
      clickhouse:
        condition: service_healthy
      ct-api:
        condition: service_healthy
    environment:
      EVENT_SINK: clickhouse
      CONSUMER_GROUP: event-store-clickhouse
      REDIS_URL: redis://redis:6379
      INPUT_STREAM: ct.events
      BATCH_SIZE: "500"
      FLUSH_INTERVAL_S: "10"
      # Resolve the UI-designated event ClickHouse connection from ct-api; the
      # CLICKHOUSE_* values below remain the fallback when none is designated.
      CT_API_URL: http://ct-api:8001/api/v1
      CT_INTERNAL_TOKEN: ${CT_INTERNAL_TOKEN}
      CLICKHOUSE_HOST: clickhouse
      CLICKHOUSE_PORT: "8123"
      CLICKHOUSE_USER: ct
      CLICKHOUSE_PASSWORD: ct_local_pw
      CLICKHOUSE_DATABASE: ct_events
      CLICKHOUSE_SECURE: "false"
    restart: unless-stopped
```

- [ ] **Step 2: Add the internal token to `ct-writer`**

In the `ct-writer` service `environment:` block, add `CT_INTERNAL_TOKEN` (it already has `CT_API_URL`), just below the `CT_API_URL` line:

```yaml
      CT_API_URL: http://ct-api:8001/api/v1
      CT_INTERNAL_TOKEN: ${CT_INTERNAL_TOKEN}
```

- [ ] **Step 3: Validate compose parses**

Run: `docker compose config >/dev/null && echo OK`
Expected: `OK` (no YAML/interpolation errors; `CT_INTERNAL_TOKEN` resolves from `.env`).

- [ ] **Step 4: Commit**

```bash
git add docker-compose.yml
git commit -m "chore(compose): wire event-store + writer to ct-api for connection resolution"
```

---

### Task 8: UI — "Event storage" selector on the Connections page

**Files:**
- Create: `ct_config/src/types/appSettings.ts`
- Create: `ct_config/src/api/settings.ts`
- Create: `ct_config/src/hooks/useEventClickhouseConnection.ts`
- Modify: `ct_config/src/pages/connections/ConnectionListPage.tsx` (add the panel)

**Interfaces:**
- Consumes: `GET/PUT /settings/event-clickhouse-connection` (Task 2); `GET /connections?conn_type=clickhouse&enabled=true` (existing).
- Produces: `EventClickhouseConnection` type; `settingsApi.getEventClickhouseConnection()` / `.setEventClickhouseConnection(id)`; `useEventClickhouseConnection()` query + `useSetEventClickhouseConnection()` mutation; a panel rendered above the connections table.

- [ ] **Step 1: Create the type**

Create `ct_config/src/types/appSettings.ts`:

```typescript
export interface EventClickhouseConnection {
  connection_id: string | null;
  connection_name: string | null;
  conn_type: string | null;
}
```

- [ ] **Step 2: Create the API client**

Create `ct_config/src/api/settings.ts`:

```typescript
import { apiClient } from './client';
import type { EventClickhouseConnection } from '../types/appSettings';

export const settingsApi = {
  getEventClickhouseConnection: () =>
    apiClient.get<EventClickhouseConnection>('/settings/event-clickhouse-connection'),
  setEventClickhouseConnection: (connection_id: string | null) =>
    apiClient.put<EventClickhouseConnection>('/settings/event-clickhouse-connection', { connection_id }),
};
```

- [ ] **Step 3: Create the hooks**

Create `ct_config/src/hooks/useEventClickhouseConnection.ts`:

```typescript
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { settingsApi } from '../api/settings';

const KEY = ['settings', 'event-clickhouse-connection'];

export function useEventClickhouseConnection() {
  return useQuery({ queryKey: KEY, queryFn: settingsApi.getEventClickhouseConnection });
}

export function useSetEventClickhouseConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (connectionId: string | null) =>
      settingsApi.setEventClickhouseConnection(connectionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
```

- [ ] **Step 4: Add the panel to ConnectionListPage**

Rewrite `ct_config/src/pages/connections/ConnectionListPage.tsx` to add the "Event storage" panel above the table:

```tsx
import { Link } from 'react-router-dom';
import { useConnections, useDeleteConnection } from '../../hooks/useConnections';
import {
  useEventClickhouseConnection,
  useSetEventClickhouseConnection,
} from '../../hooks/useEventClickhouseConnection';

function EventStoragePanel() {
  const { data: connections = [] } = useConnections();
  const { data: current } = useEventClickhouseConnection();
  const setConn = useSetEventClickhouseConnection();

  const chOptions = connections.filter((c) => c.conn_type === 'clickhouse' && c.enabled);
  const value = current?.connection_id ?? '';

  return (
    <div className="mb-6 p-4 rounded border bg-gray-50">
      <div className="font-medium mb-1">Event storage (ClickHouse)</div>
      <div className="text-sm text-gray-600 mb-2">
        The connection where event tables are written and read. Empty = local default (env).
      </div>
      <select
        className="border rounded px-2 py-1 text-sm"
        value={value}
        onChange={(e) =>
          setConn.mutate(e.target.value || null, { onError: (err) => alert(String(err)) })
        }
      >
        <option value="">Using local default (env)</option>
        {chOptions.map((c) => (
          <option key={c.id} value={c.id}>{c.name}</option>
        ))}
      </select>
      {setConn.isSuccess && (
        <div className="text-xs text-amber-700 mt-2">
          Restart the event-store and writer for this to take effect
          (docker compose restart ct-event-store-clickhouse ct-writer).
        </div>
      )}
    </div>
  );
}

export function ConnectionListPage() {
  const { data: connections = [], isLoading } = useConnections();
  const del = useDeleteConnection();

  if (isLoading) return <div className="p-6">Loading…</div>;

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-4">
        <h1 className="text-xl font-semibold">Connections</h1>
        <Link to="/connections/new" className="px-3 py-2 rounded bg-blue-600 text-white text-sm">
          New Connection
        </Link>
      </div>
      <EventStoragePanel />
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="text-left border-b">
            <th className="py-2">Name</th><th>Type</th><th>Summary</th><th>Enabled</th><th></th>
          </tr>
        </thead>
        <tbody>
          {connections.map((c) => (
            <tr key={c.id} className="border-b hover:bg-gray-50">
              <td className="py-2"><Link className="text-blue-600" to={`/connections/${c.id}`}>{c.name}</Link></td>
              <td><span className="px-2 py-0.5 rounded bg-gray-100 text-xs">{c.conn_type}</span></td>
              <td className="text-gray-500">{String(c.params.host ?? c.params.instance ?? c.params.account ?? '')}</td>
              <td>{c.enabled ? 'Yes' : 'No'}</td>
              <td>
                <button
                  className="text-red-600 text-xs"
                  onClick={() => {
                    if (confirm(`Delete connection ${c.name}?`)) {
                      del.mutate(c.id, { onError: (e) => alert(String(e)) });
                    }
                  }}
                >Delete</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

- [ ] **Step 5: Typecheck + build (ct_config has no unit-test runner)**

Run: `cd ct_config && npm run build`
Expected: `tsc -b` passes with no type errors and `vite build` completes.

- [ ] **Step 6: Commit**

```bash
git add ct_config/src/types/appSettings.ts ct_config/src/api/settings.ts ct_config/src/hooks/useEventClickhouseConnection.ts ct_config/src/pages/connections/ConnectionListPage.tsx
git commit -m "feat(ct-config): event storage ClickHouse connection selector"
```

---

## Manual end-to-end verification (after all tasks)

1. `docker compose up -d --build`.
2. In the UI Connections page, create (or confirm) a `clickhouse` connection pointing at the cloud instance (`bxjk4dj60o.us-central1.gcp.clickhouse.cloud`, port `8443`, user `ct_ingest`, database `ct_events`, **secure = true**, password from `.env`). Use the connection form's **Test connection** to confirm it connects.
3. In the "Event storage" panel, select that connection and save.
4. `docker compose restart ct-event-store-clickhouse ct-writer`.
5. Generate an event (e.g. via the event simulator or a real CDC change).
6. Confirm rows land in the **cloud** instance: `SELECT count() FROM ct_events.events` against ClickHouse Cloud, and confirm the metrics UI (`/values`) reads them back (ct-api picked up the target immediately on the PUT).
7. Confirm the fallback: with no designation, all three still use the local `clickhouse` container.

---

## Self-Review Notes

- **Spec coverage:** app_settings table (T1); GET/PUT settings API with validation (T2); internal `/for-event-store/resolved` + delete guard (T3); `/values` local resolve + cache-clear on PUT + startup resolve (T2 PUT calls `refresh_event_clickhouse`, T4 implements it, T4 startup hook); event-store resolver + wiring (T5); ct-writer resolver + wiring (T6); compose env + depends_on (T7); UI selector with restart note + empty state (T8); non-breaking env fallback (every resolver/`_get_client`); manual e2e (final section). All spec sections mapped.
- **Type consistency:** `EVENT_CH_KEY` constant reused across T1/T2/T3/T4. `set_clickhouse_params(params | None)` (T4) called only by `refresh_event_clickhouse` (T4) and imported lazily by the T2 PUT handler. Worker `resolve_event_clickhouse(config)` contract identical in T5/T6. `clickhouse_connect.get_client` kwargs (`host/port/username/password/database/secure`) match between `_get_client`, `set_clickhouse_params` override, and `resolve_event_clickhouse_params`.
- **Ordering hazard flagged:** T3 Step 4 requires the literal `/for-event-store/resolved` route be defined *before* the `/{conn_id}/resolved` param route.
