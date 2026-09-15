# CT Query API (`ct_query`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new external-facing FastAPI service (`ct_query`, port 8003) giving Power BI and anyLogistix audited, scope-restricted read access to the event ClickHouse data, with API-client management in ct-api + the Config UI.

**Architecture:** ct-query is stateless: it resolves API clients, dataset definitions, and the ClickHouse target from ct-api over the internal docker network (token-gated, same trust model as ct-writer). Two query tiers — curated dataset endpoints and a sqlglot-validated read-only SQL endpoint — both audited to a ClickHouse `api_audit_log` table via an async batcher. Auth is an API-key middleware designed so an Entra JWT link can be added later.

**Tech Stack:** Python 3.12, FastAPI, requests, clickhouse-connect, sqlglot, pytest/httpx; SQLAlchemy async + Alembic in ct_api; React 19 + TanStack Query in ct_config.

**Spec:** `docs/superpowers/specs/2026-07-16-ct-query-api-design.md` — read it first.

## Global Constraints

- Python 3.12+, modern type hints (`str | None`, not `Optional[str]`).
- ct-query listens on port **8003** (8002 is taken by ct-batch).
- API keys: format `ctq_` + `secrets.token_urlsafe(32)`; store only SHA-256 hex hash; `key_prefix` = first 12 chars; full key returned exactly once at creation.
- Scope strings: `dataset:<name>`, `dataset:*`, `sql`.
- Client header: `X-API-Key`. Internal service calls: `X-Internal-Token` (existing `CT_INTERNAL_TOKEN`).
- Error semantics: 401 missing/unknown/revoked/disabled key; 403 out-of-scope; 429 rate limit; 400 validator rejection with reason; 504 ClickHouse timeout.
- Audit failures must never fail the request.
- ct_api tests: `cd ct_api && python -m pytest tests/<file> -v` (venv `.venv/Scripts/activate` on Windows). ct_query tests: `cd ct_query && python -m pytest tests -v`.
- New ct_api tables must be added to the `wanted` list in `ct_api/tests/conftest.py` or CRUD tests will fail with "no such table".
- Commit after every task (at minimum); follow existing commit-message style `feat(ct-query): ...`, `feat(ct-api/api-clients): ...`.

## File Structure

```
ct_api/
  alembic/versions/010_add_api_clients.py      (new)
  alembic/versions/011_add_api_datasets.py     (new)
  app/models/api_client.py                     (new)
  app/models/api_dataset.py                    (new)
  app/models/__init__.py                       (modify: export new models)
  app/schemas/api_client.py                    (new)
  app/schemas/api_dataset.py                   (new)
  app/api/routes/api_clients.py                (new: CRUD + internal resolved + last-used)
  app/api/routes/api_datasets.py               (new: CRUD)
  app/api/routes/connections.py                (modify: /for-query/resolved)
  app/api/routes/settings.py                   (modify: query-clickhouse-connection GET/PUT)
  app/models/app_setting.py                    (modify: QUERY_CH_KEY)
  app/main.py                                  (modify: register routers)
ct_query/                                      (new service)
  config.py        env-driven Config dataclass
  registry.py      ClientRegistry (fetch clients from ct-api, TTL refresh)
  auth.py          ClientContext, get_client dependency, scope checks, RateLimiter
  chclient.py      ClickHouse target resolution + query()/raw_stream() wrapper
  catalog.py       Dataset catalog (auto-derived from event types + defined datasets)
  queries.py       tier-1 SQL builder (pure, no I/O)
  sqlguard.py      tier-2 sqlglot validator (pure, no I/O)
  audit.py         AuditBuffer + api_audit_log DDL + last-used reporting
  main.py          app factory, middleware, routes
  requirements.txt, Dockerfile
  tests/           (mirrors module layout)
ct_config/src/
  types/apiClient.ts                           (new)
  api/apiClients.ts                            (new)
  hooks/useApiClients.ts                       (new)
  pages/apiClients/ApiClientListPage.tsx       (new)
  pages/apiClients/ApiClientCreatePage.tsx     (new)
  App.tsx, components/layout/Sidebar.tsx       (modify: routes + nav)
docker-compose.yml                             (modify: ct-query service)
docs/db2-cdc-setup.md style ops doc:
docs/ct-query-api.md                           (new: consumer + ops guide)
CLAUDE.md                                      (modify: service table + notes)
```

---

### Task 1: ct-api — `ApiClient` model, migration, schemas

**Files:**
- Create: `ct_api/app/models/api_client.py`
- Create: `ct_api/alembic/versions/010_add_api_clients.py`
- Create: `ct_api/app/schemas/api_client.py`
- Modify: `ct_api/app/models/__init__.py`
- Modify: `ct_api/tests/conftest.py` (add `api_clients` to `wanted`)
- Test: `ct_api/tests/test_api_client_model.py`

**Interfaces:**
- Produces: `app.models.api_client.ApiClient` (columns below), schemas `ApiClientCreate`, `ApiClientUpdate`, `ApiClientResponse`, `ApiClientCreated` (Task 2 routes and Task 14 UI rely on these exact field names).

- [ ] **Step 1: Write the failing test**

```python
# ct_api/tests/test_api_client_model.py
import pytest
from sqlalchemy import select

from app.models.api_client import ApiClient


@pytest.mark.asyncio
async def test_api_client_defaults(db_session):
    c = ApiClient(name="anylogistix", key_prefix="ctq_abcd1234",
                  key_hash="a" * 64, scopes=["dataset:*", "sql"])
    db_session.add(c)
    await db_session.commit()
    row = (await db_session.execute(
        select(ApiClient).where(ApiClient.name == "anylogistix"))).scalar_one()
    assert row.enabled is True
    assert row.rate_limit_per_min == 120
    assert row.max_result_rows == 100_000
    assert row.revoked_at is None
    assert row.scopes == ["dataset:*", "sql"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_api_client_model.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.models.api_client'`

- [ ] **Step 3: Write the model**

```python
# ct_api/app/models/api_client.py
from datetime import datetime

from sqlalchemy import String, Boolean, Integer, JSON, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid


class ApiClient(Base, TimestampMixin):
    """A registered API client (application) of ct-query, with hashed key,
    scope allowlist, and per-client limits."""
    __tablename__ = "api_clients"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    key_prefix: Mapped[str] = mapped_column(String(20), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # JSON list of scope strings: "dataset:<name>", "dataset:*", "sql"
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rate_limit_per_min: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    max_result_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=100_000)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

Add to `ct_api/app/models/__init__.py` next to the other model imports:

```python
from app.models.api_client import ApiClient  # noqa: F401
```

In `ct_api/tests/conftest.py`, extend the `wanted` list condition with:

```python
            or name == "api_clients"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_api_client_model.py -v`
Expected: PASS

- [ ] **Step 5: Write the Alembic migration**

```python
# ct_api/alembic/versions/010_add_api_clients.py
"""add api_clients table

Revision ID: 010_add_api_clients
Revises: 009_add_app_settings
Create Date: 2026-07-16
"""
from alembic import op
import sqlalchemy as sa

revision = "010_add_api_clients"
down_revision = "009_add_app_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_clients",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("key_prefix", sa.String(20), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("rate_limit_per_min", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("max_result_rows", sa.Integer(), nullable=False, server_default="100000"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("api_clients")
```

(Note: ct-api's lifespan `create_all` also creates the table on next container start, matching how `app_settings` shipped.)

- [ ] **Step 6: Write the Pydantic schemas**

```python
# ct_api/app/schemas/api_client.py
from datetime import datetime

from pydantic import BaseModel, Field

VALID_SCOPE_PREFIXES = ("dataset:", "sql")


def validate_scopes(scopes: list[str]) -> list[str]:
    for s in scopes:
        if s != "sql" and not s.startswith("dataset:"):
            raise ValueError(f"invalid scope {s!r}")
    return scopes


class ApiClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    scopes: list[str] = Field(default_factory=list)
    rate_limit_per_min: int = 120
    max_result_rows: int = 100_000


class ApiClientUpdate(BaseModel):
    description: str | None = None
    enabled: bool | None = None
    scopes: list[str] | None = None
    rate_limit_per_min: int | None = None
    max_result_rows: int | None = None


class ApiClientResponse(BaseModel):
    id: str
    name: str
    description: str | None
    enabled: bool
    key_prefix: str
    scopes: list[str]
    rate_limit_per_min: int
    max_result_rows: int
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None


class ApiClientCreated(ApiClientResponse):
    """Returned only from POST — the sole time the full key is visible."""
    api_key: str
```

- [ ] **Step 7: Run the full ct_api suite to check for regressions**

Run: `cd ct_api && python -m pytest tests -q`
Expected: all pass

- [ ] **Step 8: Commit**

```bash
git add ct_api/app/models/api_client.py ct_api/app/models/__init__.py \
        ct_api/alembic/versions/010_add_api_clients.py \
        ct_api/app/schemas/api_client.py ct_api/tests/conftest.py \
        ct_api/tests/test_api_client_model.py
git commit -m "feat(ct-api/api-clients): ApiClient model, migration, schemas"
```

---

### Task 2: ct-api — key generation, `/api-clients` CRUD, internal resolved + last-used endpoints

**Files:**
- Create: `ct_api/app/api/routes/api_clients.py`
- Modify: `ct_api/app/main.py` (import + `app.include_router(api_clients.router, prefix="/api/v1")` — match how `connections` is registered)
- Test: `ct_api/tests/test_api_clients_api.py`

**Interfaces:**
- Consumes: `ApiClient` model + schemas from Task 1.
- Produces (HTTP, all under `/api/v1`):
  - `GET /api-clients` → `list[ApiClientResponse]`
  - `POST /api-clients` → `ApiClientCreated` (201; includes `api_key` once)
  - `PATCH /api-clients/{id}` → `ApiClientResponse`
  - `POST /api-clients/{id}/revoke` → `ApiClientResponse` (sets `revoked_at`, `enabled=False`)
  - `GET /api-clients/resolved` (internal, `X-Internal-Token`) → `[{id, name, key_hash, scopes, rate_limit_per_min, max_result_rows}]` for enabled+unrevoked clients — **this is ct-query's client feed (Task 6)**
  - `POST /api-clients/last-used` (internal) — body `{"<client_id>": "<iso ts>", ...}`
- Produces (Python): `generate_key() -> tuple[str, str, str]` (full_key, prefix, sha256_hex).

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_api_clients_api.py
import hashlib

import pytest

from app.api.routes.api_clients import generate_key

INTERNAL = {"X-Internal-Token": "test-internal-token"}


def test_generate_key_shape():
    key, prefix, key_hash = generate_key()
    assert key.startswith("ctq_")
    assert prefix == key[:12]
    assert key_hash == hashlib.sha256(key.encode()).hexdigest()


@pytest.mark.asyncio
async def test_create_returns_key_once_then_hidden(client):
    r = await client.post("/api/v1/api-clients", json={
        "name": "anylogistix", "scopes": ["dataset:*", "sql"]})
    assert r.status_code == 201
    body = r.json()
    assert body["api_key"].startswith("ctq_")
    assert body["key_prefix"] == body["api_key"][:12]
    r2 = await client.get("/api/v1/api-clients")
    assert r2.status_code == 200
    listed = r2.json()[0]
    assert "api_key" not in listed
    assert "key_hash" not in listed


@pytest.mark.asyncio
async def test_invalid_scope_rejected(client):
    r = await client.post("/api/v1/api-clients", json={
        "name": "bad", "scopes": ["tables:everything"]})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_revoke_disables_and_stamps(client):
    r = await client.post("/api/v1/api-clients", json={"name": "pbi", "scopes": []})
    cid = r.json()["id"]
    r2 = await client.post(f"/api/v1/api-clients/{cid}/revoke")
    assert r2.status_code == 200
    assert r2.json()["enabled"] is False
    assert r2.json()["revoked_at"] is not None


@pytest.mark.asyncio
async def test_resolved_requires_internal_token_and_filters(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    a = await client.post("/api/v1/api-clients", json={"name": "a", "scopes": ["sql"]})
    b = await client.post("/api/v1/api-clients", json={"name": "b", "scopes": []})
    await client.post(f"/api/v1/api-clients/{b.json()['id']}/revoke")

    assert (await client.get("/api/v1/api-clients/resolved")).status_code == 401
    r = await client.get("/api/v1/api-clients/resolved", headers=INTERNAL)
    assert r.status_code == 200
    rows = r.json()
    assert [c["name"] for c in rows] == ["a"]
    assert set(rows[0]) == {"id", "name", "key_hash", "scopes",
                            "rate_limit_per_min", "max_result_rows"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_api_clients_api.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.api.routes.api_clients'`

- [ ] **Step 3: Write the routes**

```python
# ct_api/app/api/routes/api_clients.py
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
    validate_scopes,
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
    """Internal feed for ct-query: every enabled, unrevoked client with its
    key hash and limits. Token-gated; never exposed in the OpenAPI schema."""
    _check_internal(x_internal_token)
    rows = (await db.execute(
        select(ApiClient).where(ApiClient.enabled == True,  # noqa: E712
                                ApiClient.revoked_at.is_(None))
    )).scalars().all()
    return [
        {"id": c.id, "name": c.name, "key_hash": c.key_hash, "scopes": c.scopes,
         "rate_limit_per_min": c.rate_limit_per_min,
         "max_result_rows": c.max_result_rows}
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
                  key_prefix=prefix, key_hash=key_hash, scopes=data.scopes,
                  rate_limit_per_min=data.rate_limit_per_min,
                  max_result_rows=data.max_result_rows)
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
        c.scopes = data.scopes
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
```

In `ct_api/app/main.py`, add `api_clients` to the routes import tuple and register it exactly like `connections` (same prefix pattern used by the existing `include_router` calls).

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_api_clients_api.py -v`
Expected: PASS (all 5)

- [ ] **Step 5: Full suite + commit**

```bash
cd ct_api && python -m pytest tests -q
git add ct_api/app/api/routes/api_clients.py ct_api/app/main.py ct_api/tests/test_api_clients_api.py
git commit -m "feat(ct-api/api-clients): CRUD, key generation, internal resolved + last-used endpoints"
```

---

### Task 3: ct-api — `ApiDataset` (defined datasets) model, migration, CRUD

**Files:**
- Create: `ct_api/app/models/api_dataset.py`
- Create: `ct_api/alembic/versions/011_add_api_datasets.py`
- Create: `ct_api/app/schemas/api_dataset.py`
- Create: `ct_api/app/api/routes/api_datasets.py`
- Modify: `ct_api/app/models/__init__.py`, `ct_api/app/main.py`, `ct_api/tests/conftest.py` (add `api_datasets`)
- Test: `ct_api/tests/test_api_datasets_api.py`

**Interfaces:**
- Produces: `GET /api/v1/api-datasets` (public, like `/event-types`) → `[{id, name, description, sql_template, params, enabled}]`; POST/PATCH/DELETE for management. `params` is a JSON list of `{name, type, required, default}` where `type ∈ {"string","number","date"}`. ct-query (Task 9) consumes the GET list and treats each row as a defined dataset whose `name` is the dataset name.

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_api_datasets_api.py
import pytest

PAYLOAD = {
    "name": "alx_demand_by_site",
    "description": "Demand volumes for anyLogistix network optimization",
    "sql_template": (
        "SELECT site, toDate(timestamp) AS day, count() AS demand "
        "FROM {db}.task_completed_raw "
        "WHERE timestamp >= %(from)s AND timestamp < %(to)s "
        "GROUP BY site, day"
    ),
    "params": [
        {"name": "from", "type": "date", "required": True, "default": None},
        {"name": "to", "type": "date", "required": True, "default": None},
    ],
}


@pytest.mark.asyncio
async def test_create_and_list(client):
    r = await client.post("/api/v1/api-datasets", json=PAYLOAD)
    assert r.status_code == 201
    r2 = await client.get("/api/v1/api-datasets")
    assert r2.status_code == 200
    row = r2.json()[0]
    assert row["name"] == "alx_demand_by_site"
    assert row["enabled"] is True
    assert row["params"][0]["name"] == "from"


@pytest.mark.asyncio
async def test_duplicate_name_conflict(client):
    await client.post("/api/v1/api-datasets", json=PAYLOAD)
    r = await client.post("/api/v1/api-datasets", json=PAYLOAD)
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_delete(client):
    r = await client.post("/api/v1/api-datasets", json=PAYLOAD)
    ds_id = r.json()["id"]
    assert (await client.delete(f"/api/v1/api-datasets/{ds_id}")).status_code == 204
    assert (await client.get("/api/v1/api-datasets")).json() == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_api_datasets_api.py -v`
Expected: FAIL — 404s (router not registered)

- [ ] **Step 3: Write model, migration, schemas, routes**

```python
# ct_api/app/models/api_dataset.py
from sqlalchemy import String, Boolean, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, gen_uuid


class ApiDataset(Base, TimestampMixin):
    """A defined (curated) dataset: a vetted SQL template with declared,
    typed parameters, served by ct-query as /v1/datasets/{name}."""
    __tablename__ = "api_datasets"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # SQL with a {db} placeholder for the database and %(param)s bind markers.
    sql_template: Mapped[str] = mapped_column(Text, nullable=False)
    # list of {"name","type","required","default"}
    params: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
```

```python
# ct_api/alembic/versions/011_add_api_datasets.py
"""add api_datasets table

Revision ID: 011_add_api_datasets
Revises: 010_add_api_clients
Create Date: 2026-07-16
"""
from alembic import op
import sqlalchemy as sa

revision = "011_add_api_datasets"
down_revision = "010_add_api_clients"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_datasets",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sql_template", sa.Text(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("api_datasets")
```

```python
# ct_api/app/schemas/api_dataset.py
from datetime import datetime

from pydantic import BaseModel, Field


class DatasetParam(BaseModel):
    name: str
    type: str = Field(pattern="^(string|number|date)$")
    required: bool = False
    default: str | float | None = None


class ApiDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    sql_template: str
    params: list[DatasetParam] = Field(default_factory=list)
    enabled: bool = True


class ApiDatasetUpdate(BaseModel):
    description: str | None = None
    sql_template: str | None = None
    params: list[DatasetParam] | None = None
    enabled: bool | None = None


class ApiDatasetResponse(BaseModel):
    id: str
    name: str
    description: str | None
    sql_template: str
    params: list[DatasetParam]
    enabled: bool
    created_at: datetime | None
    updated_at: datetime | None
```

```python
# ct_api/app/api/routes/api_datasets.py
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
```

Register in `main.py`; export model in `models/__init__.py`; add `api_datasets` to conftest `wanted`.

- [ ] **Step 4: Run tests, full suite, commit**

Run: `cd ct_api && python -m pytest tests/test_api_datasets_api.py tests -q`
Expected: PASS

```bash
git add ct_api/app/models/api_dataset.py ct_api/alembic/versions/011_add_api_datasets.py \
        ct_api/app/schemas/api_dataset.py ct_api/app/api/routes/api_datasets.py \
        ct_api/app/main.py ct_api/app/models/__init__.py ct_api/tests/conftest.py \
        ct_api/tests/test_api_datasets_api.py
git commit -m "feat(ct-api/api-datasets): defined-dataset model + CRUD"
```

---

### Task 4: ct-api — query-connection pointer (`QUERY_CH_KEY`) + `/connections/for-query/resolved`

**Files:**
- Modify: `ct_api/app/models/app_setting.py` (add `QUERY_CH_KEY`)
- Modify: `ct_api/app/api/routes/settings.py` (GET/PUT `/settings/query-clickhouse-connection`)
- Modify: `ct_api/app/api/routes/connections.py` (add `/for-query/resolved`; extend DELETE guard)
- Modify: `ct_api/app/schemas/app_setting.py` (reuse the existing update/response shapes — check the file; if they are named `EventClickhouseConnection*`, add generic aliases `DesignatedConnectionUpdate = EventClickhouseConnectionUpdate` style or duplicate the two tiny models with `QueryClickhouseConnection*` names)
- Test: `ct_api/tests/test_for_query_resolved.py`

**Interfaces:**
- Produces: `GET /api/v1/connections/for-query/resolved` (internal token) — returns the designated **query** connection payload `{id, name, conn_type, params, secrets}`; when `QUERY_CH_KEY` is unset, **falls back to the event connection** (`EVENT_CH_KEY`); 404 only when neither is designated. ct-query (Task 8) consumes this.
- Produces: `QUERY_CH_KEY = "query_clickhouse_connection_id"` in `app.models.app_setting`.

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_for_query_resolved.py
import pytest

INTERNAL = {"X-Internal-Token": "test-internal-token"}


async def _mk_ch_conn(client, name):
    r = await client.post("/api/v1/connections", json={
        "name": name, "conn_type": "clickhouse", "enabled": True,
        "fields": {"host": f"{name}.example.com", "port": "8443", "user": "u",
                   "password": "pw", "database": "ct_events", "secure": "true"},
    })
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_falls_back_to_event_connection(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    event_id = await _mk_ch_conn(client, "ch-event")
    await client.put("/api/v1/settings/event-clickhouse-connection",
                     json={"connection_id": event_id})
    r = await client.get("/api/v1/connections/for-query/resolved", headers=INTERNAL)
    assert r.status_code == 200
    assert r.json()["id"] == event_id


@pytest.mark.asyncio
async def test_query_pointer_wins_when_set(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    event_id = await _mk_ch_conn(client, "ch-event")
    query_id = await _mk_ch_conn(client, "ch-readonly")
    await client.put("/api/v1/settings/event-clickhouse-connection",
                     json={"connection_id": event_id})
    await client.put("/api/v1/settings/query-clickhouse-connection",
                     json={"connection_id": query_id})
    r = await client.get("/api/v1/connections/for-query/resolved", headers=INTERNAL)
    assert r.json()["id"] == query_id


@pytest.mark.asyncio
async def test_404_when_nothing_designated(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    r = await client.get("/api/v1/connections/for-query/resolved", headers=INTERNAL)
    assert r.status_code == 404
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_for_query_resolved.py -v`
Expected: FAIL (404 route / missing settings PUT)

- [ ] **Step 3: Implement**

`app_setting.py` — add below `EVENT_CH_KEY`:

```python
# Well-known key for the UI-designated read-only ClickHouse connection used by
# ct-query. When unset, ct-query falls back to the event connection.
QUERY_CH_KEY = "query_clickhouse_connection_id"
```

`settings.py` — add GET/PUT `query-clickhouse-connection` mirroring the event pair exactly (same validation: exists, enabled, clickhouse), parameterizing `_current` by key, but **without** the `refresh_event_clickhouse` push (ct-query resolves at its own startup). Follow the existing response schema shape in `app/schemas/app_setting.py` (add `QueryClickhouseConnectionResponse`/`Update` duplicating the two-field models if the existing ones are event-named).

`connections.py` — add (before `/{conn_id}` routes, next to `for-event-store`):

```python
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
```

(import `QUERY_CH_KEY` at top). Extend the DELETE guard in `delete_connection` to also 409 when the connection is designated as the query connection (check both keys in one `AppSetting.key.in_((EVENT_CH_KEY, QUERY_CH_KEY))` query).

- [ ] **Step 4: Run tests, full suite, commit**

Run: `cd ct_api && python -m pytest tests/test_for_query_resolved.py tests -q`
Expected: PASS

```bash
git add ct_api/app/models/app_setting.py ct_api/app/api/routes/settings.py \
        ct_api/app/api/routes/connections.py ct_api/app/schemas/app_setting.py \
        ct_api/tests/test_for_query_resolved.py
git commit -m "feat(ct-api): query ClickHouse connection pointer with event fallback"
```

---

### Task 5: ct_query — service skeleton, config, healthz, Docker, compose

**Files:**
- Create: `ct_query/config.py`, `ct_query/main.py`, `ct_query/requirements.txt`, `ct_query/Dockerfile`, `ct_query/__init__.py`, `ct_query/tests/__init__.py`
- Modify: `docker-compose.yml` (ct-query service block)
- Test: `ct_query/tests/test_healthz.py`

**Interfaces:**
- Produces: `config.Config` dataclass (fields below — every later ct_query task reads these exact attribute names); `main.create_app(cfg, registry=None, catalog=None, ch=None, audit=None) -> FastAPI` app factory taking injectable collaborators (tests pass fakes; `main.run()` builds real ones); `GET /healthz`.

- [ ] **Step 1: Write the failing test**

```python
# ct_query/tests/test_healthz.py
from fastapi.testclient import TestClient

from config import Config
from main import create_app


def test_healthz_no_auth_required():
    app = create_app(Config())
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "clickhouse" in body and "audit_buffer" in body
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_query && python -m pytest tests -v`
Expected: FAIL — imports missing

- [ ] **Step 3: Implement config + app factory**

```python
# ct_query/config.py
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Config API (internal)
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    client_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("CLIENT_REFRESH_INTERVAL_S", "30")))
    catalog_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("CATALOG_REFRESH_INTERVAL_S", "60")))

    # HTTP
    api_host: str = field(default_factory=lambda: os.getenv("API_HOST", "0.0.0.0"))
    api_port: int = field(default_factory=lambda: int(os.getenv("API_PORT", "8003")))

    # ClickHouse fallback (used when ct-api resolution is unavailable)
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8123")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "ct_events"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true")

    # Limits / audit
    query_timeout_s: int = field(default_factory=lambda: int(os.getenv("QUERY_TIMEOUT_S", "120")))
    audit_flush_interval_s: float = field(default_factory=lambda: float(os.getenv("AUDIT_FLUSH_INTERVAL_S", "5")))
    audit_batch_size: int = field(default_factory=lambda: int(os.getenv("AUDIT_BATCH_SIZE", "200")))
```

```python
# ct_query/main.py
"""App factory and entrypoint for ct-query.

create_app() takes injectable collaborators so tests can pass fakes; run()
builds the real ones (registry/catalog refresh threads, ClickHouse client,
audit buffer) and serves with uvicorn.
"""

import logging

from fastapi import FastAPI

from config import Config

logger = logging.getLogger(__name__)


def create_app(cfg: Config, registry=None, catalog=None, ch=None, audit=None) -> FastAPI:
    app = FastAPI(title="CT Query API", version="0.1.0")
    app.state.cfg = cfg
    app.state.registry = registry
    app.state.catalog = catalog
    app.state.ch = ch
    app.state.audit = audit

    @app.get("/healthz")
    def healthz():
        ch_ok = bool(ch) and ch.ping()
        return {
            "status": "ok",
            "clickhouse": {"reachable": ch_ok,
                           "target": ch.describe_target() if ch else None},
            "audit_buffer": audit.stats() if audit else None,
            "clients_loaded": registry.count() if registry else 0,
        }

    return app


def run() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = Config()
    # Later tasks flesh these out; keep imports local so the skeleton runs.
    from registry import ClientRegistry
    from catalog import Catalog
    from chclient import ChClient
    from audit import AuditBuffer

    ch = ChClient(cfg)
    registry = ClientRegistry(cfg)
    catalog = Catalog(cfg)
    audit = AuditBuffer(cfg, ch)
    registry.start()
    catalog.start()
    audit.start()

    app = create_app(cfg, registry=registry, catalog=catalog, ch=ch, audit=audit)

    import uvicorn
    uvicorn.run(app, host=cfg.api_host, port=cfg.api_port)


if __name__ == "__main__":
    run()
```

For this task only, `healthz` must tolerate `ch=None`/`audit=None`/`registry=None` (the test passes none) — the code above already does. The `run()` imports reference modules created in Tasks 6–13; that's fine because `run()` is only exercised in Docker after those tasks land.

```text
# ct_query/requirements.txt
fastapi==0.115.*
uvicorn[standard]==0.34.*
requests==2.32.*
clickhouse-connect==0.8.*
sqlglot==26.*
python-dotenv==1.0.*
pytest==8.*
httpx==0.28.*
```

```dockerfile
# ct_query/Dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "main.py"]
```

(Match `ct_writer/Dockerfile` conventions if they differ — check it before writing.)

`docker-compose.yml` — add after the `ct-batch` block:

```yaml
  ct-query:
    build:
      context: ./ct_query
      dockerfile: Dockerfile
    ports:
      - "8003:8003"
    depends_on:
      ct-api:
        condition: service_healthy
    environment:
      CT_API_URL: http://ct-api:8001/api/v1
      CT_INTERNAL_TOKEN: ${CT_INTERNAL_TOKEN}
      API_PORT: "8003"
      CLIENT_REFRESH_INTERVAL_S: "30"
      CATALOG_REFRESH_INTERVAL_S: "60"
      # local ClickHouse fallback; the designated query/event connection from
      # ct-api takes precedence when resolvable. Hardcoded (not ${...}) so the
      # cloud values in .env can't override it.
      CLICKHOUSE_HOST: clickhouse
      CLICKHOUSE_PORT: "8123"
      CLICKHOUSE_USER: ct
      CLICKHOUSE_PASSWORD: ct_local_pw
      CLICKHOUSE_DATABASE: ct_events
      CLICKHOUSE_SECURE: "false"
    restart: unless-stopped
```

- [ ] **Step 4: Run test, commit**

Run: `cd ct_query && python -m pytest tests -v`
Expected: PASS

```bash
git add ct_query docker-compose.yml
git commit -m "feat(ct-query): service skeleton, config, healthz, compose wiring"
```

---

### Task 6: ct_query — client registry

**Files:**
- Create: `ct_query/registry.py`
- Test: `ct_query/tests/test_registry.py`

**Interfaces:**
- Consumes: ct-api `GET /api-clients/resolved` (Task 2).
- Produces: `ClientRegistry(cfg)` with `.fetch() -> dict[str, dict]` (key_hash → client), `.refresh()`, `.lookup(key_hash) -> dict | None`, `.count() -> int`, `.start()` (daemon refresh thread, interval `cfg.client_refresh_interval_s`). Task 7 consumes `.lookup`.

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_registry.py
from config import Config
from registry import ClientRegistry, parse_clients

RESOLVED = [
    {"id": "c1", "name": "anylogistix", "key_hash": "h1",
     "scopes": ["dataset:*", "sql"], "rate_limit_per_min": 120,
     "max_result_rows": 100000},
]


def test_parse_clients_indexes_by_hash():
    idx = parse_clients(RESOLVED)
    assert idx["h1"]["name"] == "anylogistix"


def test_lookup_after_manual_refresh(monkeypatch):
    reg = ClientRegistry(Config())
    monkeypatch.setattr(reg, "fetch", lambda: parse_clients(RESOLVED))
    reg.refresh()
    assert reg.lookup("h1")["id"] == "c1"
    assert reg.lookup("nope") is None
    assert reg.count() == 1


def test_refresh_failure_keeps_last_good(monkeypatch):
    reg = ClientRegistry(Config())
    monkeypatch.setattr(reg, "fetch", lambda: parse_clients(RESOLVED))
    reg.refresh()
    monkeypatch.setattr(reg, "fetch", lambda: (_ for _ in ()).throw(RuntimeError("api down")))
    reg.refresh()  # must not raise
    assert reg.lookup("h1") is not None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_registry.py -v`
Expected: FAIL — module missing

- [ ] **Step 3: Implement (mirror `ct_writer/loader.py` shape)**

```python
# ct_query/registry.py
"""Fetches enabled API clients from ct-api and indexes them by key hash.

Mirrors ct_writer/loader.py: thread-safe snapshot semantics, refresh failures
keep the last good set (so a ct-api blip never locks every client out).
"""

import logging
import threading

import requests

logger = logging.getLogger(__name__)


def parse_clients(data: list[dict]) -> dict[str, dict]:
    return {c["key_hash"]: c for c in data}


class ClientRegistry:
    def __init__(self, cfg):
        self._cfg = cfg
        self._by_hash: dict[str, dict] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, dict]:
        url = f"{self._cfg.ct_api_url.rstrip('/')}/api-clients/resolved"
        resp = requests.get(url, headers={"X-Internal-Token": self._cfg.internal_token},
                            timeout=10)
        resp.raise_for_status()
        return parse_clients(resp.json())

    def refresh(self) -> None:
        try:
            clients = self.fetch()
            with self._lock:
                self._by_hash = clients
            logger.info("Loaded %d API clients", len(clients))
        except Exception:
            logger.exception("Failed to refresh API clients; keeping last good set")

    def lookup(self, key_hash: str) -> dict | None:
        with self._lock:
            return self._by_hash.get(key_hash)

    def count(self) -> int:
        with self._lock:
            return len(self._by_hash)

    def start(self) -> None:
        self.refresh()
        def loop():
            import time
            while True:
                time.sleep(self._cfg.client_refresh_interval_s)
                self.refresh()
        threading.Thread(target=loop, daemon=True, name="client-registry").start()
```

- [ ] **Step 4: Run tests, commit**

Run: `cd ct_query && python -m pytest tests/test_registry.py -v` → PASS

```bash
git add ct_query/registry.py ct_query/tests/test_registry.py
git commit -m "feat(ct-query): client registry with TTL refresh"
```

---

### Task 7: ct_query — auth dependency, scope checks, rate limiter

**Files:**
- Create: `ct_query/auth.py`
- Test: `ct_query/tests/test_auth.py`

**Interfaces:**
- Consumes: `ClientRegistry.lookup` (Task 6).
- Produces:
  - `ClientContext` dataclass: `client_id: str, name: str, scopes: list[str], rate_limit_per_min: int, max_result_rows: int`.
  - `get_client(request) -> ClientContext` FastAPI dependency (reads `X-API-Key`, hashes, looks up via `request.app.state.registry`, rate-limits via `request.app.state.limiter`); raises HTTPException 401/429.
  - `require_dataset(ctx, name)` / `require_sql(ctx)` → raise HTTPException 403.
  - `allowed_datasets(ctx, all_names: list[str]) -> list[str]`.
  - `RateLimiter` with `.allow(client_id, limit_per_min, now=None) -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_auth.py
import hashlib

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from auth import ClientContext, RateLimiter, allowed_datasets, require_dataset, require_sql
from config import Config
from main import create_app

KEY = "ctq_testkey123456"
KEY_HASH = hashlib.sha256(KEY.encode()).hexdigest()


class FakeRegistry:
    def __init__(self, clients):  # {key_hash: client-dict}
        self._c = clients
    def lookup(self, h):
        return self._c.get(h)
    def count(self):
        return len(self._c)


def make_ctx(scopes):
    return ClientContext(client_id="c1", name="t", scopes=scopes,
                         rate_limit_per_min=120, max_result_rows=1000)


def test_scope_checks():
    require_dataset(make_ctx(["dataset:*"]), "task_completed_raw")
    require_dataset(make_ctx(["dataset:task_completed_raw"]), "task_completed_raw")
    with pytest.raises(HTTPException) as e:
        require_dataset(make_ctx(["dataset:other"]), "task_completed_raw")
    assert e.value.status_code == 403
    require_sql(make_ctx(["sql"]))
    with pytest.raises(HTTPException):
        require_sql(make_ctx(["dataset:*"]))


def test_allowed_datasets():
    names = ["a_raw", "b_raw"]
    assert allowed_datasets(make_ctx(["dataset:*"]), names) == names
    assert allowed_datasets(make_ctx(["dataset:b_raw"]), names) == ["b_raw"]


def test_rate_limiter_window():
    rl = RateLimiter()
    assert rl.allow("c1", 2, now=100.0)
    assert rl.allow("c1", 2, now=101.0)
    assert not rl.allow("c1", 2, now=102.0)
    assert rl.allow("c1", 2, now=161.0)  # next minute window


def _app_with(clients):
    app = create_app(Config(), registry=FakeRegistry(clients))
    # /whoami is added in this task for auth integration testing
    return TestClient(app)


def test_401_and_200_via_whoami():
    good = {KEY_HASH: {"id": "c1", "name": "t", "scopes": ["sql"],
                       "rate_limit_per_min": 120, "max_result_rows": 1000}}
    c = _app_with(good)
    assert c.get("/v1/whoami").status_code == 401
    assert c.get("/v1/whoami", headers={"X-API-Key": "ctq_wrong"}).status_code == 401
    r = c.get("/v1/whoami", headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert r.json() == {"client_id": "c1", "name": "t", "scopes": ["sql"]}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_auth.py -v` → FAIL

- [ ] **Step 3: Implement**

```python
# ct_query/auth.py
"""API-key authentication and per-client scope/rate enforcement.

Auth is a chain with one link today (API key). A phase-2 Entra JWT link adds
a second way to produce ClientContext; nothing downstream changes.
"""

import hashlib
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class ClientContext:
    client_id: str
    name: str
    scopes: list[str]
    rate_limit_per_min: int
    max_result_rows: int


class RateLimiter:
    """Fixed-window per-minute counter. Single-instance service, so in-process
    state is authoritative."""

    def __init__(self):
        self._counts: dict[tuple[str, int], int] = {}

    def allow(self, client_id: str, limit_per_min: int, now: float | None = None) -> bool:
        minute = int((now if now is not None else time.time()) // 60)
        # drop stale windows so the dict can't grow unbounded
        for k in [k for k in self._counts if k[1] < minute - 1]:
            del self._counts[k]
        key = (client_id, minute)
        n = self._counts.get(key, 0) + 1
        self._counts[key] = n
        return n <= limit_per_min


def get_client(request: Request) -> ClientContext:
    key = request.headers.get("X-API-Key")
    if not key:
        raise HTTPException(401, "missing X-API-Key header")
    registry = request.app.state.registry
    row = registry.lookup(hashlib.sha256(key.encode()).hexdigest()) if registry else None
    if row is None:
        raise HTTPException(401, "unknown or revoked API key")
    ctx = ClientContext(client_id=row["id"], name=row["name"], scopes=row["scopes"],
                        rate_limit_per_min=row["rate_limit_per_min"],
                        max_result_rows=row["max_result_rows"])
    limiter = getattr(request.app.state, "limiter", None)
    if limiter is not None and not limiter.allow(ctx.client_id, ctx.rate_limit_per_min):
        raise HTTPException(429, "rate limit exceeded")
    # stash for the audit middleware (Task 13)
    request.state.client = ctx
    return ctx


def has_dataset_scope(ctx: ClientContext, name: str) -> bool:
    return "dataset:*" in ctx.scopes or f"dataset:{name}" in ctx.scopes


def require_dataset(ctx: ClientContext, name: str) -> None:
    if not has_dataset_scope(ctx, name):
        raise HTTPException(403, f"client {ctx.name!r} lacks scope dataset:{name}")


def require_sql(ctx: ClientContext) -> None:
    if "sql" not in ctx.scopes:
        raise HTTPException(403, f"client {ctx.name!r} lacks scope sql")


def allowed_datasets(ctx: ClientContext, all_names: list[str]) -> list[str]:
    return [n for n in all_names if has_dataset_scope(ctx, n)]
```

In `main.py` `create_app`, set `app.state.limiter = RateLimiter()` and add the whoami route:

```python
    from auth import RateLimiter, get_client
    app.state.limiter = RateLimiter()

    @app.get("/v1/whoami")
    def whoami(ctx=Depends(get_client)):
        return {"client_id": ctx.client_id, "name": ctx.name, "scopes": ctx.scopes}
```

(add `from fastapi import Depends` to main.py imports).

- [ ] **Step 4: Run tests, commit**

Run: `cd ct_query && python -m pytest tests -v` → PASS (all files)

```bash
git add ct_query/auth.py ct_query/main.py ct_query/tests/test_auth.py
git commit -m "feat(ct-query): API-key auth, scope enforcement, rate limiter"
```

---

### Task 8: ct_query — ClickHouse client + target resolution

**Files:**
- Create: `ct_query/chclient.py`
- Test: `ct_query/tests/test_chclient.py`

**Interfaces:**
- Consumes: ct-api `GET /connections/for-query/resolved` (Task 4); `Config` clickhouse fallback fields.
- Produces: `ChClient(cfg)` with:
  - `.resolve()` — one-shot at startup: try ct-api, else env fallback (mirror `ct_writer/event_conn.py` semantics; all-or-nothing overwrite)
  - `.query(sql: str, params: dict) -> QueryResult` (clickhouse_connect result: `.result_rows`, `.column_names`)
  - `.raw_stream(sql: str, params: dict, fmt: str)` — returns an iterable of byte chunks (`clickhouse_connect` `raw_stream`, fmt e.g. `CSVWithNames`, `JSONEachRow`)
  - `.command(sql: str)` — DDL (audit table creation)
  - `.ping() -> bool`, `.describe_target() -> dict` (host/database/user — no password), `.database` property.
  Tasks 10–13 consume these exact names.

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_chclient.py
from chclient import ChClient, params_from_resolved
from config import Config


def test_params_from_resolved_maps_fields():
    payload = {"conn_type": "clickhouse",
               "params": {"host": "h", "port": "8443", "user": "ro",
                          "database": "ct_events", "secure": "true"},
               "secrets": {"password": "pw"}}
    p = params_from_resolved(payload)
    assert p == {"host": "h", "port": 8443, "username": "ro", "password": "pw",
                 "database": "ct_events", "secure": True}


def test_params_from_resolved_rejects_non_clickhouse():
    assert params_from_resolved({"conn_type": "db2", "params": {}, "secrets": {}}) is None


def test_env_fallback_when_api_unreachable(monkeypatch):
    cfg = Config()
    cfg.clickhouse_host = "envhost"
    cfg.clickhouse_user = "ct"
    cfg.ct_api_url = "http://127.0.0.1:1"  # nothing listens
    cfg.internal_token = "t"
    ch = ChClient(cfg)
    ch.resolve()
    t = ch.describe_target()
    assert t["host"] == "envhost"
    assert "password" not in t
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_chclient.py -v` → FAIL

- [ ] **Step 3: Implement**

```python
# ct_query/chclient.py
"""ClickHouse target resolution and query wrapper for ct-query.

Resolution order (once, at startup): ct-api /connections/for-query/resolved
(the UI-designated read-only query connection, falling back server-side to the
event connection) -> CLICKHOUSE_* env values. Mirrors ct_writer/event_conn.py.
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


def params_from_resolved(data: dict) -> dict | None:
    """clickhouse_connect.get_client kwargs from a resolved-connection payload,
    or None when it isn't a usable clickhouse connection."""
    if data.get("conn_type") != "clickhouse":
        return None
    p = data.get("params", {}) or {}
    s = data.get("secrets", {}) or {}
    return {
        "host": p.get("host", ""),
        "port": _as_int(p.get("port"), 8443),
        "username": p.get("user", ""),
        "password": s.get("password", ""),
        "database": p.get("database", "ct_events"),
        "secure": _as_bool(p.get("secure"), True),
    }


class ChClient:
    def __init__(self, cfg):
        self._cfg = cfg
        self._params: dict | None = None
        self._client = None

    def resolve(self) -> None:
        url = f"{self._cfg.ct_api_url.rstrip('/')}/connections/for-query/resolved"
        try:
            resp = requests.get(url, headers={"X-Internal-Token": self._cfg.internal_token},
                                timeout=10)
            if resp.status_code == 200:
                params = params_from_resolved(resp.json())
                if params:
                    self._params = params
                    logger.info("Resolved query ClickHouse connection host=%s db=%s",
                                params["host"], params["database"])
                    return
            logger.info("No designated query connection (status %s); using env config",
                        resp.status_code)
        except Exception:
            logger.warning("Could not resolve query connection at %s; using env config",
                           url, exc_info=True)
        self._params = {
            "host": self._cfg.clickhouse_host, "port": self._cfg.clickhouse_port,
            "username": self._cfg.clickhouse_user, "password": self._cfg.clickhouse_password,
            "database": self._cfg.clickhouse_database, "secure": self._cfg.clickhouse_secure,
        }

    def _get(self):
        if self._client is None:
            import clickhouse_connect
            if self._params is None:
                self.resolve()
            self._client = clickhouse_connect.get_client(**self._params)
        return self._client

    @property
    def database(self) -> str:
        if self._params is None:
            self.resolve()
        return self._params["database"]

    def query(self, sql: str, params: dict | None = None):
        return self._get().query(sql, parameters=params or {})

    def raw_stream(self, sql: str, params: dict | None = None, fmt: str = "CSVWithNames"):
        return self._get().raw_stream(sql, parameters=params or {}, fmt=fmt)

    def command(self, sql: str):
        return self._get().command(sql)

    def ping(self) -> bool:
        try:
            return self._get().ping()
        except Exception:
            return False

    def describe_target(self) -> dict:
        if self._params is None:
            self.resolve()
        return {"host": self._params["host"], "database": self._params["database"],
                "username": self._params["username"], "secure": self._params["secure"]}
```

In `main.py run()`, call `ch.resolve()` before starting the app (already constructed there).

- [ ] **Step 4: Run tests, commit**

Run: `cd ct_query && python -m pytest tests -v` → PASS

```bash
git add ct_query/chclient.py ct_query/main.py ct_query/tests/test_chclient.py
git commit -m "feat(ct-query): ClickHouse client with designated-connection resolution"
```

---

### Task 9: ct_query — dataset catalog + `GET /v1/datasets`

**Files:**
- Create: `ct_query/catalog.py`
- Modify: `ct_query/main.py` (route)
- Test: `ct_query/tests/test_catalog.py`

**Interfaces:**
- Consumes: ct-api `GET /event-types` (public; shape per `ct_writer/loader.py`: each has `name`, `fields: [{name,type},...]`, `enable_current_table`, `current_entity_key`, `current_version_field`) and `GET /api-datasets` (Task 3).
- Produces:
  - `Dataset` dataclass: `name: str, kind: str` (`"raw" | "current" | "defined"`), `table: str | None` (auto-derived only), `columns: list[tuple[str, str]]` (auto-derived; defined datasets have `columns=[]`), `time_column: str | None`, `sql_template: str | None`, `params: list[dict]` (defined only), `description: str | None`.
  - `slug(name)`, `ch_type(t)` — copied verbatim from `ct_writer/schema.py` (small, stable helpers; a shared package isn't warranted for two functions).
  - `build_datasets(event_types: list[dict], defined: list[dict]) -> dict[str, Dataset]` (pure).
  - `Catalog(cfg)` with `.fetch()`, `.refresh()`, `.get(name) -> Dataset | None`, `.names() -> list[str]`, `.start()` — same thread pattern as `ClientRegistry`.
  - Route `GET /v1/datasets` (auth required) → `[{name, kind, description, columns: [{name, type}], params}]` filtered by the caller's scopes.

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_catalog.py
from catalog import build_datasets

EVENT_TYPES = [
    {"name": "Task Completed",
     "fields": [{"name": "Task Id", "type": "number"},
                {"name": "Employee Code", "type": "string"}],
     "enable_current_table": True,
     "current_entity_key": ["Task Id"], "current_version_field": None},
    {"name": "Adjustment", "fields": [{"name": "Qty", "type": "number"}],
     "enable_current_table": False,
     "current_entity_key": [], "current_version_field": None},
]

DEFINED = [
    {"name": "alx_demand_by_site", "description": "demand", "enabled": True,
     "sql_template": "SELECT 1", "params": [{"name": "from", "type": "date",
                                             "required": True, "default": None}]},
    {"name": "disabled_one", "description": None, "enabled": False,
     "sql_template": "SELECT 1", "params": []},
]


def test_build_datasets_auto_and_defined():
    ds = build_datasets(EVENT_TYPES, DEFINED)
    assert set(ds) == {"task_completed_raw", "task_completed_current",
                       "adjustment_raw", "alx_demand_by_site"}
    raw = ds["task_completed_raw"]
    assert raw.kind == "raw"
    assert raw.table == "task_completed_raw"
    assert ("task_id", "Float64") in raw.columns
    assert ("event_id", "String") in raw.columns
    assert raw.time_column == "timestamp"
    cur = ds["task_completed_current"]
    assert cur.kind == "current"
    assert cur.time_column == "version"
    defined = ds["alx_demand_by_site"]
    assert defined.kind == "defined"
    assert defined.sql_template == "SELECT 1"


def test_disabled_defined_dataset_excluded():
    ds = build_datasets([], DEFINED)
    assert "disabled_one" not in ds
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_catalog.py -v` → FAIL

- [ ] **Step 3: Implement**

```python
# ct_query/catalog.py
"""Dataset catalog: auto-derived per-event-type tables + defined SQL datasets.

Auto-derivation mirrors ct_writer/schema.py table naming (slug + _raw/_current)
so the catalog always matches what ct-writer actually created.
"""

import logging
import re
import threading
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)

_TYPE_MAP = {"string": "String", "number": "Float64", "boolean": "Bool",
             "date": "DateTime64(3)"}
RESERVED = {"event_id", "timestamp", "source", "data", "ingested_at"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def ch_type(field_type: str) -> str:
    return _TYPE_MAP.get(field_type, "String")


@dataclass(frozen=True)
class Dataset:
    name: str
    kind: str                     # "raw" | "current" | "defined"
    table: str | None = None      # auto-derived only
    columns: list = field(default_factory=list)   # [(name, ch_type)]
    time_column: str | None = None
    sql_template: str | None = None               # defined only
    params: list = field(default_factory=list)    # defined only
    description: str | None = None


def _field_columns(fields: list[dict]) -> list[tuple[str, str]]:
    return [(slug(f["name"]), ch_type(f["type"]))
            for f in fields if slug(f["name"]) not in RESERVED]


def build_datasets(event_types: list[dict], defined: list[dict]) -> dict[str, "Dataset"]:
    out: dict[str, Dataset] = {}
    for et in event_types:
        s = slug(et["name"])
        cols = _field_columns(et.get("fields", []))
        raw_cols = [("event_id", "String"), ("timestamp", "DateTime64(3)"),
                    ("source", "String")] + cols + [("ingested_at", "DateTime")]
        out[f"{s}_raw"] = Dataset(name=f"{s}_raw", kind="raw", table=f"{s}_raw",
                                  columns=raw_cols, time_column="timestamp",
                                  description=f"Raw events for {et['name']}")
        if et.get("enable_current_table"):
            cur_cols = cols + [("version", "DateTime64(3)")]
            out[f"{s}_current"] = Dataset(
                name=f"{s}_current", kind="current", table=f"{s}_current",
                columns=cur_cols, time_column="version",
                description=f"Current-state rows for {et['name']}")
    for d in defined:
        if not d.get("enabled", True):
            continue
        out[d["name"]] = Dataset(name=d["name"], kind="defined",
                                 sql_template=d["sql_template"],
                                 params=d.get("params", []),
                                 description=d.get("description"))
    return out


class Catalog:
    def __init__(self, cfg):
        self._cfg = cfg
        self._datasets: dict[str, Dataset] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, Dataset]:
        base = self._cfg.ct_api_url.rstrip("/")
        event_types = requests.get(f"{base}/event-types", timeout=10)
        event_types.raise_for_status()
        defined = requests.get(f"{base}/api-datasets", timeout=10)
        defined.raise_for_status()
        return build_datasets(event_types.json(), defined.json())

    def refresh(self) -> None:
        try:
            ds = self.fetch()
            with self._lock:
                self._datasets = ds
            logger.info("Catalog loaded: %d datasets", len(ds))
        except Exception:
            logger.exception("Failed to refresh catalog; keeping last good set")

    def get(self, name: str) -> Dataset | None:
        with self._lock:
            return self._datasets.get(name)

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._datasets)

    def start(self) -> None:
        self.refresh()
        def loop():
            import time
            while True:
                time.sleep(self._cfg.catalog_refresh_interval_s)
                self.refresh()
        threading.Thread(target=loop, daemon=True, name="catalog").start()
```

Add to `create_app` in `main.py`:

```python
    from auth import allowed_datasets

    @app.get("/v1/datasets")
    def list_datasets(ctx=Depends(get_client)):
        names = allowed_datasets(ctx, catalog.names()) if catalog else []
        out = []
        for n in names:
            d = catalog.get(n)
            out.append({"name": d.name, "kind": d.kind, "description": d.description,
                        "columns": [{"name": c, "type": t} for c, t in d.columns],
                        "params": d.params})
        return out
```

- [ ] **Step 4: Add a route-level test to `test_catalog.py`, run, commit**

```python
def test_list_datasets_filtered_by_scope():
    import hashlib
    from fastapi.testclient import TestClient
    from config import Config
    from main import create_app
    from tests.test_auth import FakeRegistry  # reuse

    key = "ctq_k"
    reg = FakeRegistry({hashlib.sha256(key.encode()).hexdigest():
                        {"id": "c1", "name": "t", "scopes": ["dataset:adjustment_raw"],
                         "rate_limit_per_min": 120, "max_result_rows": 1000}})

    class FakeCatalog:
        def __init__(self, ds): self._ds = ds
        def names(self): return sorted(self._ds)
        def get(self, n): return self._ds.get(n)

    cat = FakeCatalog(build_datasets(EVENT_TYPES, []))
    c = TestClient(create_app(Config(), registry=reg, catalog=cat))
    r = c.get("/v1/datasets", headers={"X-API-Key": key})
    assert r.status_code == 200
    assert [d["name"] for d in r.json()] == ["adjustment_raw"]
```

Run: `cd ct_query && python -m pytest tests -v` → PASS

```bash
git add ct_query/catalog.py ct_query/main.py ct_query/tests/test_catalog.py
git commit -m "feat(ct-query): dataset catalog and GET /v1/datasets"
```

---

### Task 10: ct_query — `GET /v1/datasets/{name}` (tier-1 query builder + JSON)

**Files:**
- Create: `ct_query/queries.py`
- Modify: `ct_query/main.py`
- Test: `ct_query/tests/test_queries.py`

**Interfaces:**
- Consumes: `Dataset` (Task 9), `ClientContext` (Task 7), `ChClient.query` (Task 8).
- Produces: `build_dataset_sql(dataset, database: str, query_params: dict[str, str], max_rows: int) -> tuple[str, dict]` (pure; raises `QueryParamError(msg)` on bad input). Recognized params: `from`, `to`, `columns`, `order_by`, `limit`, `offset`, plus equality filters matching a column name. For defined datasets: validates declared params (required/default), formats `{db}` into the template, wraps in `SELECT * FROM (…) LIMIT n`. Route returns `{"meta": {"name", "row_count"}, "data": [ {col: val}, ... ]}`.

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_queries.py
import pytest

from catalog import Dataset
from queries import QueryParamError, build_dataset_sql

RAW = Dataset(name="task_completed_raw", kind="raw", table="task_completed_raw",
              columns=[("event_id", "String"), ("timestamp", "DateTime64(3)"),
                       ("employee_code", "String")],
              time_column="timestamp")

DEFINED = Dataset(name="alx_demand", kind="defined",
                  sql_template="SELECT site, count() c FROM {db}.task_completed_raw "
                               "WHERE timestamp >= %(from)s GROUP BY site",
                  params=[{"name": "from", "type": "date", "required": True,
                           "default": None}])


def test_basic_select_with_range_and_filter():
    sql, binds = build_dataset_sql(RAW, "ct_events",
                                   {"from": "2026-07-01", "to": "2026-07-16",
                                    "employee_code": "DJF", "limit": "10"},
                                   max_rows=1000)
    assert sql == ("SELECT event_id, timestamp, employee_code "
                   "FROM ct_events.task_completed_raw "
                   "WHERE timestamp >= %(p_from)s AND timestamp < %(p_to)s "
                   "AND employee_code = %(f_employee_code)s "
                   "ORDER BY timestamp LIMIT 10 OFFSET 0")
    assert binds == {"p_from": "2026-07-01", "p_to": "2026-07-16",
                     "f_employee_code": "DJF"}


def test_limit_capped_at_max_rows():
    sql, _ = build_dataset_sql(RAW, "ct_events", {"limit": "999999"}, max_rows=500)
    assert "LIMIT 500" in sql


def test_unknown_column_rejected():
    with pytest.raises(QueryParamError):
        build_dataset_sql(RAW, "ct_events", {"nonexistent_col": "x"}, max_rows=10)
    with pytest.raises(QueryParamError):
        build_dataset_sql(RAW, "ct_events", {"columns": "event_id,evil"}, max_rows=10)
    with pytest.raises(QueryParamError):
        build_dataset_sql(RAW, "ct_events", {"order_by": "evil"}, max_rows=10)


def test_defined_dataset_binds_declared_params():
    sql, binds = build_dataset_sql(DEFINED, "ct_events", {"from": "2026-07-01"},
                                   max_rows=100)
    assert sql == ("SELECT * FROM (SELECT site, count() c "
                   "FROM ct_events.task_completed_raw "
                   "WHERE timestamp >= %(from)s GROUP BY site) LIMIT 100")
    assert binds == {"from": "2026-07-01"}


def test_defined_dataset_missing_required_param():
    with pytest.raises(QueryParamError):
        build_dataset_sql(DEFINED, "ct_events", {}, max_rows=100)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_queries.py -v` → FAIL

- [ ] **Step 3: Implement**

```python
# ct_query/queries.py
"""Pure tier-1 SQL builder. Identifiers are validated against the dataset's
column allowlist; every value travels as a bind parameter — user input is
never interpolated into SQL text."""

RESERVED_PARAMS = {"from", "to", "columns", "order_by", "limit", "offset", "format"}


class QueryParamError(ValueError):
    pass


def _auto_sql(dataset, database: str, qp: dict[str, str], max_rows: int):
    col_names = [c for c, _ in dataset.columns]
    cols = col_names
    if "columns" in qp:
        cols = [c.strip() for c in qp["columns"].split(",") if c.strip()]
        bad = [c for c in cols if c not in col_names]
        if bad:
            raise QueryParamError(f"unknown columns: {', '.join(bad)}")
    where, binds = [], {}
    if "from" in qp:
        where.append(f"{dataset.time_column} >= %(p_from)s")
        binds["p_from"] = qp["from"]
    if "to" in qp:
        where.append(f"{dataset.time_column} < %(p_to)s")
        binds["p_to"] = qp["to"]
    for k, v in qp.items():
        if k in RESERVED_PARAMS:
            continue
        if k not in col_names:
            raise QueryParamError(f"unknown filter column: {k}")
        where.append(f"{k} = %(f_{k})s")
        binds[f"f_{k}"] = v
    order_by = qp.get("order_by", dataset.time_column or col_names[0])
    if order_by not in col_names:
        raise QueryParamError(f"unknown order_by column: {order_by}")
    try:
        limit = min(int(qp.get("limit", max_rows)), max_rows)
        offset = int(qp.get("offset", 0))
    except ValueError:
        raise QueryParamError("limit/offset must be integers")
    sql = f"SELECT {', '.join(cols)} FROM {database}.{dataset.table}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {order_by} LIMIT {limit} OFFSET {offset}"
    return sql, binds


def _defined_sql(dataset, database: str, qp: dict[str, str], max_rows: int):
    binds = {}
    for p in dataset.params:
        name = p["name"]
        if name in qp:
            binds[name] = qp[name]
        elif p.get("default") is not None:
            binds[name] = p["default"]
        elif p.get("required"):
            raise QueryParamError(f"missing required parameter: {name}")
    inner = dataset.sql_template.format(db=database)
    try:
        limit = min(int(qp.get("limit", max_rows)), max_rows)
    except ValueError:
        raise QueryParamError("limit must be an integer")
    return f"SELECT * FROM ({inner}) LIMIT {limit}", binds


def build_dataset_sql(dataset, database: str, query_params: dict[str, str],
                      max_rows: int) -> tuple[str, dict]:
    if dataset.kind == "defined":
        return _defined_sql(dataset, database, query_params, max_rows)
    return _auto_sql(dataset, database, query_params, max_rows)
```

Route in `main.py` `create_app`:

```python
    from fastapi import HTTPException, Request
    from auth import require_dataset
    from queries import QueryParamError, build_dataset_sql

    @app.get("/v1/datasets/{name}")
    def read_dataset(name: str, request: Request, ctx=Depends(get_client)):
        d = catalog.get(name) if catalog else None
        if d is None:
            raise HTTPException(404, f"unknown dataset {name!r}")
        require_dataset(ctx, name)
        qp = dict(request.query_params)
        fmt = qp.pop("format", "json")
        try:
            sql, binds = build_dataset_sql(d, ch.database, qp, ctx.max_result_rows)
        except QueryParamError as e:
            raise HTTPException(400, str(e))
        if fmt != "json":
            return _stream_response(sql, binds, fmt)   # Task 11
        try:
            res = ch.query(sql, binds)
        except Exception as e:
            raise HTTPException(504, f"query failed: {e.__class__.__name__}")
        rows = [dict(zip(res.column_names, r)) for r in res.result_rows]
        return {"meta": {"name": name, "row_count": len(rows)}, "data": rows}
```

For this task, make `_stream_response` raise `HTTPException(400, "format not yet supported")` — Task 11 replaces it. Add a route-level test with a fake `ch` object (`.database = "ct_events"`, `.query` returning a stub with `column_names`/`result_rows`) exercising 200 + 404 + 403 paths.

- [ ] **Step 4: Run tests, commit**

Run: `cd ct_query && python -m pytest tests -v` → PASS

```bash
git add ct_query/queries.py ct_query/main.py ct_query/tests/test_queries.py
git commit -m "feat(ct-query): tier-1 dataset endpoint with validated params"
```

---

### Task 11: ct_query — CSV/NDJSON streaming + gzip

**Files:**
- Modify: `ct_query/main.py`
- Test: `ct_query/tests/test_formats.py`

**Interfaces:**
- Consumes: `ChClient.raw_stream` (Task 8).
- Produces: `?format=csv` → `text/csv` streamed via ClickHouse `CSVWithNames`; `?format=ndjson` → `application/x-ndjson` via `JSONEachRow`; gzip through Starlette's `GZipMiddleware` (added to the app with `minimum_size=1024`).

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_formats.py
import hashlib

from fastapi.testclient import TestClient

from catalog import Dataset
from config import Config
from main import create_app
from tests.test_auth import FakeRegistry

KEY = "ctq_fmt"
REG = FakeRegistry({hashlib.sha256(KEY.encode()).hexdigest():
                    {"id": "c1", "name": "t", "scopes": ["dataset:*"],
                     "rate_limit_per_min": 1000, "max_result_rows": 1000}})


class FakeCh:
    database = "ct_events"
    def raw_stream(self, sql, params=None, fmt="CSVWithNames"):
        self.last_fmt = fmt
        yield b"event_id,employee_code\n"
        yield b"e1,DJF\n"
    def query(self, sql, params=None):
        raise AssertionError("json path should not be used")


class FakeCatalog:
    _d = Dataset(name="task_completed_raw", kind="raw", table="task_completed_raw",
                 columns=[("event_id", "String"), ("employee_code", "String")],
                 time_column=None)
    def get(self, n): return self._d if n == self._d.name else None
    def names(self): return [self._d.name]


def _client():
    ch = FakeCh()
    app = create_app(Config(), registry=REG, catalog=FakeCatalog(), ch=ch)
    return TestClient(app), ch


def test_csv_stream():
    c, ch = _client()
    r = c.get("/v1/datasets/task_completed_raw?format=csv",
              headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.text == "event_id,employee_code\ne1,DJF\n"
    assert ch.last_fmt == "CSVWithNames"


def test_ndjson_stream_uses_jsoneachrow():
    c, ch = _client()
    r = c.get("/v1/datasets/task_completed_raw?format=ndjson",
              headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert ch.last_fmt == "JSONEachRow"


def test_unknown_format_400():
    c, _ = _client()
    r = c.get("/v1/datasets/task_completed_raw?format=parquet",
              headers={"X-API-Key": KEY})
    assert r.status_code == 400
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_formats.py -v` → FAIL

- [ ] **Step 3: Implement in `main.py`**

Add near the top of `create_app`:

```python
    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024)
```

Replace the `_stream_response` stub:

```python
    from starlette.responses import StreamingResponse

    _FORMATS = {
        "csv": ("CSVWithNames", "text/csv; charset=utf-8"),
        "ndjson": ("JSONEachRow", "application/x-ndjson"),
    }

    def _stream_response(sql: str, binds: dict, fmt: str):
        if fmt not in _FORMATS:
            raise HTTPException(400, f"unknown format {fmt!r}; use json, csv, or ndjson")
        ch_fmt, media_type = _FORMATS[fmt]
        return StreamingResponse(ch.raw_stream(sql, binds, fmt=ch_fmt),
                                 media_type=media_type)
```

- [ ] **Step 4: Run tests, commit**

Run: `cd ct_query && python -m pytest tests -v` → PASS

```bash
git add ct_query/main.py ct_query/tests/test_formats.py
git commit -m "feat(ct-query): streamed CSV/NDJSON output and gzip"
```

---

### Task 12: ct_query — SQL guard + `POST /v1/sql`

**Files:**
- Create: `ct_query/sqlguard.py`
- Modify: `ct_query/main.py`
- Test: `ct_query/tests/test_sqlguard.py`

**Interfaces:**
- Consumes: `allowed_datasets`/`require_sql` (Task 7), catalog (allowed table set = allowed **auto-derived** dataset names; defined datasets are not directly queryable tables), `ChClient` (Task 8).
- Produces: `validate_sql(sql: str, allowed_tables: set[str], max_rows: int) -> str` (returns rewritten SQL with enforced LIMIT; raises `SqlValidationError(reason)`). Route `POST /v1/sql` body `{"query": "...", "format": "json|csv|ndjson"}`.

- [ ] **Step 1: Write the failing tests (the accept/reject corpus — the deepest test set in this plan)**

```python
# ct_query/tests/test_sqlguard.py
import pytest

from sqlguard import SqlValidationError, validate_sql

ALLOWED = {"task_completed_raw", "adjustment_raw"}


def ok(sql, max_rows=1000):
    return validate_sql(sql, ALLOWED, max_rows)


def rejected(sql):
    with pytest.raises(SqlValidationError):
        validate_sql(sql, ALLOWED, 1000)


def test_simple_select_allowed_and_limit_injected():
    out = ok("SELECT event_id FROM task_completed_raw")
    assert "LIMIT 1000" in out


def test_existing_limit_respected_when_under_cap():
    out = ok("SELECT event_id FROM task_completed_raw LIMIT 10")
    assert "LIMIT 10" in out


def test_oversized_limit_clamped():
    out = ok("SELECT event_id FROM task_completed_raw LIMIT 999999")
    assert "LIMIT 1000" in out


def test_join_between_allowed_tables():
    ok("SELECT a.event_id FROM task_completed_raw a "
       "JOIN adjustment_raw b ON a.event_id = b.event_id")


def test_qualified_allowed_table():
    ok("SELECT event_id FROM ct_events.task_completed_raw")


def test_aggregates_and_group_by():
    ok("SELECT employee_code, count() c FROM task_completed_raw GROUP BY employee_code")


# --- rejections ---

def test_unauthorized_table():
    rejected("SELECT * FROM secret_financials")


def test_unauthorized_table_in_join():
    rejected("SELECT * FROM task_completed_raw a JOIN hr_salaries b ON 1=1")


def test_unauthorized_table_in_subquery():
    rejected("SELECT * FROM (SELECT * FROM hr_salaries)")


def test_system_tables():
    rejected("SELECT * FROM system.tables")
    rejected("SELECT * FROM system.users")


def test_ddl_dml():
    rejected("DROP TABLE task_completed_raw")
    rejected("INSERT INTO task_completed_raw VALUES (1)")
    rejected("ALTER TABLE task_completed_raw DELETE WHERE 1=1")
    rejected("TRUNCATE TABLE task_completed_raw")
    rejected("CREATE TABLE x (a Int32) ENGINE=Memory")


def test_multi_statement():
    rejected("SELECT 1; SELECT 2")
    rejected("SELECT event_id FROM task_completed_raw; DROP TABLE task_completed_raw")


def test_table_functions():
    rejected("SELECT * FROM url('http://evil/x', CSV, 'a String')")
    rejected("SELECT * FROM remote('evil:9000', db.t)")
    rejected("SELECT * FROM file('/etc/passwd', CSV, 'a String')")


def test_settings_and_outfile():
    rejected("SELECT event_id FROM task_completed_raw SETTINGS max_memory_usage=1")
    rejected("SELECT event_id FROM task_completed_raw INTO OUTFILE '/tmp/x'")


def test_unparseable():
    rejected("SELEKT chaos FROM nowhere !!!")


def test_empty():
    rejected("")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_sqlguard.py -v` → FAIL

- [ ] **Step 3: Implement**

```python
# ct_query/sqlguard.py
"""Parse-level guard for the tier-2 SQL endpoint.

Defense in depth: this validator is the first layer; the read-only ClickHouse
user (readonly=1 + quotas) is the second. The validator must fail closed —
anything it cannot positively verify is rejected.
"""

import sqlglot
from sqlglot import exp


class SqlValidationError(ValueError):
    pass


BLOCKED_SCHEMAS = {"system", "information_schema"}
# ClickHouse table functions that reach outside the database
BLOCKED_TABLE_FUNCS = {
    "url", "file", "remote", "remotesecure", "s3", "s3cluster", "hdfs",
    "azureblobstorage", "mysql", "postgresql", "jdbc", "odbc", "mongodb",
    "executable", "input", "merge", "cluster", "clusterallreplicas",
    "generaterandom", "numbers", "zeros",
}


def validate_sql(sql: str, allowed_tables: set[str], max_rows: int) -> str:
    if not sql or not sql.strip():
        raise SqlValidationError("empty query")
    try:
        statements = sqlglot.parse(sql, dialect="clickhouse")
    except sqlglot.errors.ParseError as e:
        raise SqlValidationError(f"parse error: {e}")
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SqlValidationError("exactly one statement is allowed")
    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        raise SqlValidationError("only SELECT statements are allowed")
    if stmt.args.get("settings"):
        raise SqlValidationError("SETTINGS clause is not allowed")
    if stmt.args.get("into"):
        raise SqlValidationError("INTO OUTFILE is not allowed")

    for node in stmt.walk():
        if isinstance(node, exp.Table):
            schema = (node.db or "").lower()
            name = (node.name or "").lower()
            if schema in BLOCKED_SCHEMAS:
                raise SqlValidationError(f"access to {schema}.* is not allowed")
            if name not in allowed_tables:
                raise SqlValidationError(f"table {name!r} is not in your allowed datasets")
        if isinstance(node, (exp.Anonymous, exp.Func)):
            fname = (node.name or node.sql_name() or "").lower()
            if fname in BLOCKED_TABLE_FUNCS:
                raise SqlValidationError(f"function {fname!r} is not allowed")

    limit = stmt.args.get("limit")
    if limit is None:
        stmt = stmt.limit(max_rows)
    else:
        try:
            current = int(limit.expression.this)
        except (TypeError, ValueError, AttributeError):
            raise SqlValidationError("LIMIT must be a plain integer")
        if current > max_rows:
            stmt = stmt.limit(max_rows)
    return stmt.sql(dialect="clickhouse")
```

Note for the implementer: sqlglot's node APIs shift between versions — if `stmt.args.get("settings")` or `limit.expression.this` behaves differently under the pinned version, adjust using the corpus tests as the specification; the tests, not these exact attribute paths, are the contract. If `numbers`/`generateRandom` in the blocklist causes false rejections of legitimate column functions with the same name, restrict the function check to nodes whose parent is a `FROM`/`JOIN` clause.

Route in `main.py`:

```python
    from pydantic import BaseModel
    from auth import allowed_datasets, require_sql
    from sqlguard import SqlValidationError, validate_sql

    class SqlRequest(BaseModel):
        query: str
        format: str = "json"

    @app.post("/v1/sql")
    def run_sql(body: SqlRequest, ctx=Depends(get_client)):
        require_sql(ctx)
        auto_tables = {n for n in (catalog.names() if catalog else [])
                       if catalog.get(n).kind in ("raw", "current")}
        allowed = set(allowed_datasets(ctx, sorted(auto_tables)))
        try:
            safe_sql = validate_sql(body.query, allowed, ctx.max_result_rows)
        except SqlValidationError as e:
            raise HTTPException(400, str(e))
        if body.format != "json":
            return _stream_response(safe_sql, {}, body.format)
        try:
            res = ch.query(safe_sql, {})
        except Exception as e:
            raise HTTPException(504, f"query failed: {e.__class__.__name__}")
        rows = [dict(zip(res.column_names, r)) for r in res.result_rows]
        return {"meta": {"row_count": len(rows)}, "data": rows}
```

Add route tests (403 without `sql` scope; 400 on rejected SQL; 200 happy path with fake ch) to `test_sqlguard.py`.

- [ ] **Step 4: Run tests, commit**

Run: `cd ct_query && python -m pytest tests -v` → PASS

```bash
git add ct_query/sqlguard.py ct_query/main.py ct_query/tests/test_sqlguard.py
git commit -m "feat(ct-query): sqlglot-guarded read-only SQL endpoint"
```

---

### Task 13: ct_query — audit buffer, middleware, last-used reporting

**Files:**
- Create: `ct_query/audit.py`
- Modify: `ct_query/main.py` (middleware + healthz wiring)
- Test: `ct_query/tests/test_audit.py`

**Interfaces:**
- Consumes: `ChClient.command`/`.query` (Task 8) — the buffer inserts via `clickhouse_connect` `insert`; add `.insert(table, rows, column_names)` to `ChClient` delegating to `self._get().insert(...)`.
- Produces: `AuditBuffer(cfg, ch)` with `.record(entry: dict)`, `.flush()`, `.stats() -> {"pending": int, "dropped": int, "flushed": int}`, `.start()` (creates table, starts flush thread), `.report_last_used()` (POSTs `{client_id: iso_ts}` to ct-api `/api-clients/last-used`); `AUDIT_DDL` constant; HTTP middleware in `create_app` recording every `/v1/*` request.

- [ ] **Step 1: Write the failing tests**

```python
# ct_query/tests/test_audit.py
import hashlib

from fastapi.testclient import TestClient

from audit import AUDIT_DDL, AuditBuffer
from config import Config
from main import create_app
from tests.test_auth import FakeRegistry

KEY = "ctq_audit"
REG = FakeRegistry({hashlib.sha256(KEY.encode()).hexdigest():
                    {"id": "c1", "name": "t", "scopes": ["dataset:*"],
                     "rate_limit_per_min": 1000, "max_result_rows": 100}})


class FakeCh:
    database = "ct_events"
    def __init__(self):
        self.inserted, self.commands = [], []
    def command(self, sql):
        self.commands.append(sql)
    def insert(self, table, rows, column_names):
        self.inserted.append((table, rows, column_names))
    def query(self, sql, params=None):
        class R:
            column_names = ["event_id"]
            result_rows = [("e1",)]
        return R()


def test_ddl_names_and_engine():
    assert "api_audit_log" in AUDIT_DDL
    assert "MergeTree" in AUDIT_DDL


def test_record_and_flush():
    ch = FakeCh()
    buf = AuditBuffer(Config(), ch)
    buf.record({"client_id": "c1", "client_name": "t", "endpoint": "/v1/datasets/x",
                "dataset": "x", "query_text": "SELECT 1", "params": "{}",
                "rows_returned": 1, "bytes_sent": 10, "duration_ms": 5,
                "status": 200, "error_class": "", "source_ip": "1.2.3.4",
                "auth_method": "api_key"})
    assert buf.stats()["pending"] == 1
    buf.flush()
    assert buf.stats()["pending"] == 0
    assert len(ch.inserted) == 1
    table, rows, cols = ch.inserted[0]
    assert table == "api_audit_log"
    assert rows[0][cols.index("client_id")] == "c1"


def test_flush_failure_drops_and_counts(monkeypatch):
    ch = FakeCh()
    monkeypatch.setattr(ch, "insert",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    buf = AuditBuffer(Config(), ch)
    buf.record({"client_id": "c1", "status": 200})
    buf.flush()  # must not raise
    assert buf.stats()["dropped"] == 1


def test_middleware_records_authed_request():
    ch = FakeCh()
    buf = AuditBuffer(Config(), ch)

    class FakeCatalog:
        def names(self): return []
        def get(self, n): return None

    app = create_app(Config(), registry=REG, catalog=FakeCatalog(), ch=ch, audit=buf)
    c = TestClient(app)
    c.get("/v1/datasets", headers={"X-API-Key": KEY})
    assert buf.stats()["pending"] == 1
    c.get("/healthz")  # not audited
    assert buf.stats()["pending"] == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_query && python -m pytest tests/test_audit.py -v` → FAIL

- [ ] **Step 3: Implement**

```python
# ct_query/audit.py
"""Async audit batcher: requests append dicts; a daemon thread flushes to the
api_audit_log ClickHouse table. Audit failure never fails a request — rows are
dropped (and counted) if ClickHouse is unavailable."""

import logging
import threading
from datetime import datetime, timezone

import requests

logger = logging.getLogger(__name__)

COLUMNS = ["timestamp", "client_id", "client_name", "auth_method", "endpoint",
           "dataset", "query_text", "params", "rows_returned", "bytes_sent",
           "duration_ms", "status", "error_class", "source_ip"]

AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS {db}.api_audit_log (
    timestamp DateTime64(3),
    client_id String,
    client_name LowCardinality(String),
    auth_method LowCardinality(String),
    endpoint LowCardinality(String),
    dataset String,
    query_text String,
    params String,
    rows_returned UInt64,
    bytes_sent UInt64,
    duration_ms UInt32,
    status UInt16,
    error_class LowCardinality(String),
    source_ip String
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (timestamp)
"""


class AuditBuffer:
    def __init__(self, cfg, ch):
        self._cfg = cfg
        self._ch = ch
        self._lock = threading.Lock()
        self._pending: list[dict] = []
        self._dropped = 0
        self._flushed = 0
        self._last_used: dict[str, str] = {}

    def record(self, entry: dict) -> None:
        entry.setdefault("timestamp", datetime.now(timezone.utc))
        with self._lock:
            self._pending.append(entry)
            if entry.get("client_id"):
                self._last_used[entry["client_id"]] = (
                    entry["timestamp"].isoformat()
                    if hasattr(entry["timestamp"], "isoformat") else str(entry["timestamp"]))

    def flush(self) -> None:
        with self._lock:
            batch, self._pending = self._pending, []
        if not batch:
            return
        rows = [[e.get(c, "" if c not in
                       ("rows_returned", "bytes_sent", "duration_ms", "status") else 0)
                 for c in COLUMNS] for e in batch]
        try:
            self._ch.insert("api_audit_log", rows, column_names=COLUMNS)
            self._flushed += len(rows)
        except Exception:
            self._dropped += len(rows)
            logger.warning("Audit flush failed; dropped %d rows", len(rows), exc_info=True)

    def report_last_used(self) -> None:
        with self._lock:
            payload, self._last_used = self._last_used, {}
        if not payload:
            return
        url = f"{self._cfg.ct_api_url.rstrip('/')}/api-clients/last-used"
        try:
            requests.post(url, json=payload,
                          headers={"X-Internal-Token": self._cfg.internal_token}, timeout=10)
        except Exception:
            logger.warning("last-used report failed", exc_info=True)

    def stats(self) -> dict:
        with self._lock:
            return {"pending": len(self._pending), "dropped": self._dropped,
                    "flushed": self._flushed}

    def ensure_table(self) -> None:
        try:
            self._ch.command(AUDIT_DDL.format(db=self._ch.database))
        except Exception:
            logger.warning("Could not create api_audit_log table", exc_info=True)

    def start(self) -> None:
        self.ensure_table()
        def loop():
            import time
            while True:
                time.sleep(self._cfg.audit_flush_interval_s)
                self.flush()
                self.report_last_used()
        threading.Thread(target=loop, daemon=True, name="audit-buffer").start()
```

Middleware in `create_app` (before routes):

```python
    import json as _json
    import time as _time

    @app.middleware("http")
    async def audit_middleware(request, call_next):
        if audit is None or not request.url.path.startswith("/v1/"):
            return await call_next(request)
        start = _time.monotonic()
        status, error_class = 500, ""
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        except Exception as e:
            error_class = e.__class__.__name__
            raise
        finally:
            ctx = getattr(request.state, "client", None)
            audit.record({
                "client_id": ctx.client_id if ctx else "",
                "client_name": ctx.name if ctx else "",
                "auth_method": "api_key" if ctx else "",
                "endpoint": request.url.path,
                "dataset": request.path_params.get("name", ""),
                "query_text": "",  # tier-2 SQL text is attached below
                "params": _json.dumps(dict(request.query_params)),
                "rows_returned": 0, "bytes_sent": 0,
                "duration_ms": int((_time.monotonic() - start) * 1000),
                "status": status, "error_class": error_class,
                "source_ip": request.client.host if request.client else "",
            })
```

For tier-2 SQL text: in `run_sql`, after validation set `request.state.audit_query = body.query` (add `request: Request` param) and in the middleware read `getattr(request.state, "audit_query", "")` into `query_text`. (`rows_returned`/`bytes_sent` stay 0 for streamed responses in v1 — noted limitation, acceptable.)

Wire `audit.start()` already present in `run()` (Task 5). Confirm `/healthz` reports `audit.stats()`.

- [ ] **Step 4: Run tests, full ct_query suite, commit**

Run: `cd ct_query && python -m pytest tests -v` → PASS

```bash
git add ct_query/audit.py ct_query/main.py ct_query/tests/test_audit.py
git commit -m "feat(ct-query): audit batcher, request middleware, last-used reporting"
```

---

### Task 14: ct_config UI — "API Clients" page

**Files:**
- Create: `ct_config/src/types/apiClient.ts`, `ct_config/src/api/apiClients.ts`, `ct_config/src/hooks/useApiClients.ts`, `ct_config/src/pages/apiClients/ApiClientListPage.tsx`, `ct_config/src/pages/apiClients/ApiClientCreatePage.tsx`
- Modify: `ct_config/src/App.tsx` (routes), `ct_config/src/components/layout/Sidebar.tsx` (nav item "API Clients", icon `KeyRound` from lucide-react)

**Interfaces:**
- Consumes: ct-api `/api-clients` CRUD (Task 2), `/api-datasets` + `/event-types` (for the scope picker's dataset list).
- Produces: routes `/api-clients` (list) and `/api-clients/new` (create). No automated UI tests (none exist in ct_config); verification is manual via the running stack.

- [ ] **Step 1: Types + API + hooks**

```typescript
// ct_config/src/types/apiClient.ts
export interface ApiClient {
  id: string;
  name: string;
  description: string | null;
  enabled: boolean;
  key_prefix: string;
  scopes: string[];
  rate_limit_per_min: number;
  max_result_rows: number;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ApiClientCreate {
  name: string;
  description?: string;
  scopes: string[];
  rate_limit_per_min?: number;
  max_result_rows?: number;
}

export interface ApiClientCreated extends ApiClient {
  api_key: string;
}
```

```typescript
// ct_config/src/api/apiClients.ts
import { apiClient } from './client';
import type { ApiClient, ApiClientCreate, ApiClientCreated } from '../types/apiClient';

export const apiClientsApi = {
  list: () => apiClient.get<ApiClient[]>('/api-clients'),
  create: (data: ApiClientCreate) => apiClient.post<ApiClientCreated>('/api-clients', data),
  update: (id: string, data: Partial<ApiClientCreate> & { enabled?: boolean }) =>
    apiClient.patch<ApiClient>(`/api-clients/${id}`, data),
  revoke: (id: string) => apiClient.post<ApiClient>(`/api-clients/${id}/revoke`),
};
```

```typescript
// ct_config/src/hooks/useApiClients.ts
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClientsApi } from '../api/apiClients';
import type { ApiClientCreate } from '../types/apiClient';

const KEY = ['api-clients'];

export function useApiClients() {
  return useQuery({ queryKey: KEY, queryFn: apiClientsApi.list });
}

export function useCreateApiClient() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ApiClientCreate) => apiClientsApi.create(data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useUpdateApiClient() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: Parameters<typeof apiClientsApi.update>[1] }) =>
      apiClientsApi.update(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useRevokeApiClient() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiClientsApi.revoke(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
```

- [ ] **Step 2: List page**

Pattern on `ConnectionListPage.tsx` (read it first; reuse its table classes exactly). Columns: Name, Key prefix (monospace), Scopes (comma-joined, `dataset:*` shown as "all datasets"), Rate/min, Max rows, Last used, Status (Enabled / Disabled / Revoked). Row actions: Enable/Disable toggle (via `useUpdateApiClient`), Revoke button with `window.confirm("Revoke this key? Clients using it will get 401s within a minute.")`. "New API Client" button → `/api-clients/new`.

- [ ] **Step 3: Create page with key-shown-once**

`ApiClientCreatePage.tsx`: form fields Name, Description, Rate limit/min (default 120), Max result rows (default 100000); scope picker = checkbox list of dataset names fetched from `/event-types` (derive `<slug>_raw` / `<slug>_current` names client-side with the same slug rule: lowercase, non-alphanumerics → `_`) plus `/api-datasets` names, an "All datasets" checkbox (`dataset:*`, disables the individual boxes), and an "Allow raw SQL queries" checkbox (`sql` scope). On submit success, **replace the form** with a success panel: the full `api_key` in a monospace box, a copy-to-clipboard button, and the warning "This key is shown only once. Store it now." plus a "Done" link back to `/api-clients`. Do not navigate away automatically.

- [ ] **Step 4: Routes + nav**

In `App.tsx` add alongside the connections routes:

```tsx
<Route path="api-clients" element={<ApiClientListPage />} />
<Route path="api-clients/new" element={<ApiClientCreatePage />} />
```

In `Sidebar.tsx` add `{ name: 'API Clients', to: '/api-clients', icon: KeyRound }` after Connections.

- [ ] **Step 5: Build + manual verification**

Run: `cd ct_config && npm run build`
Expected: build succeeds, no TS errors.

Then `docker compose up -d --build ct-api ct-config` and manually: create a client with scopes, see the key once, list shows prefix + scopes, revoke works.

- [ ] **Step 6: Commit**

```bash
git add ct_config/src/types/apiClient.ts ct_config/src/api/apiClients.ts \
        ct_config/src/hooks/useApiClients.ts ct_config/src/pages/apiClients \
        ct_config/src/App.tsx ct_config/src/components/layout/Sidebar.tsx
git commit -m "feat(ct-config): API Clients management page with key-shown-once"
```

---

### Task 15: Read-only ClickHouse user, docs, end-to-end smoke test

**Files:**
- Create: `docs/ct-query-api.md`
- Modify: `CLAUDE.md` (service table + Important Notes)

**Interfaces:** none new — this is ops + verification.

- [ ] **Step 1: Create the read-only user on the cloud cluster**

Run against the cloud ClickHouse (`clickhouse-client` or the cloud SQL console), with a generated password:

```sql
CREATE USER IF NOT EXISTS ct_readonly IDENTIFIED BY '<generated-password>'
SETTINGS readonly = 1,
         max_execution_time = 120,
         max_result_rows = 5000000,
         max_result_bytes = 2000000000;
GRANT SELECT ON ct_events.* TO ct_readonly;
-- the audit writer uses the resolved connection too, so ct-query needs INSERT
-- on exactly one table:
GRANT INSERT ON ct_events.api_audit_log TO ct_readonly;
```

(Note: `readonly = 1` as a user setting blocks INSERT — so instead set `readonly = 0` and rely on the narrow GRANTs above: SELECT on ct_events.* plus INSERT on api_audit_log only. The GRANT list, not the readonly flag, is the enforcement. Verify with `SHOW GRANTS FOR ct_readonly`. Create the `api_audit_log` table first with an admin user if `CREATE TABLE` from ct-query fails.)

- [ ] **Step 2: Designate the connection**

In the Config UI: Connections → New → clickhouse, name `clickhouse-readonly`, host/port/database of the cloud cluster (per memory: cluster `gn4qtwz9yj`, db `ct_events`), user `ct_readonly` + password, secure=true. Then set it as the query connection:

```bash
curl -X PUT http://localhost:8001/api/v1/settings/query-clickhouse-connection \
  -H "Content-Type: application/json" -d '{"connection_id": "<id from UI>"}'
docker compose restart ct-query
```

- [ ] **Step 3: End-to-end smoke test**

```bash
docker compose up -d --build
# 1. create a client
curl -s -X POST http://localhost:8001/api/v1/api-clients \
  -H "Content-Type: application/json" \
  -d '{"name":"smoke","scopes":["dataset:*","sql"]}'
# capture .api_key from the response as $KEY
# 2. list datasets
curl -s http://localhost:8003/v1/datasets -H "X-API-Key: $KEY"
# 3. tier-1 JSON + CSV
curl -s "http://localhost:8003/v1/datasets/task_completed_raw?limit=5" -H "X-API-Key: $KEY"
curl -s "http://localhost:8003/v1/datasets/task_completed_raw?limit=5&format=csv" -H "X-API-Key: $KEY"
# 4. tier-2 SQL (allowed + rejected)
curl -s -X POST http://localhost:8003/v1/sql -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT count() FROM task_completed_raw"}'
curl -s -X POST http://localhost:8003/v1/sql -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT * FROM system.users"}'          # expect 400
# 5. auth failures
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8003/v1/datasets   # 401
# 6. audit rows landed
docker compose exec ct-api true  # (or query CH directly:)
# SELECT client_name, endpoint, status FROM ct_events.api_audit_log ORDER BY timestamp DESC LIMIT 10
# 7. health
curl -s http://localhost:8003/healthz
```

Expected: every step returns the documented status; the audit table shows one row per `/v1/*` call including the 400/401s.

- [ ] **Step 4: Write `docs/ct-query-api.md`**

Contents (write it fully, not as stubs): overview + architecture snippet; authentication (header, key format, how to get a key from the UI); the two tiers with example requests/responses (reuse the smoke-test curls); formats and the Power BI (`Web.Contents` with `Headers=[#"X-API-Key"="..."]`) and anyLogistix (CSV endpoint URL) consumption recipes; scopes reference; error code table (401/403/429/400/504); audit log schema and a sample usage query; ops runbook (read-only user creation SQL, designating the query connection, key rotation = create new client + revoke old).

- [ ] **Step 5: Update `CLAUDE.md`**

Add `ct-query` (port 8003) to the services list and directory table; add an Important Note: "ct-query resolves API clients and its ClickHouse target from ct-api at startup and on a refresh loop; without ct-api it serves 401s for unknown keys and falls back to env ClickHouse config."

- [ ] **Step 6: Final full test run + commit**

```bash
cd ct_api && python -m pytest tests -q && cd ../ct_query && python -m pytest tests -q
git add docs/ct-query-api.md CLAUDE.md
git commit -m "docs(ct-query): consumer + ops guide; CLAUDE.md service entry"
```

---

## Self-Review Notes (already applied)

- **Spec coverage:** auth chain → T7 (JWT link explicitly deferred per spec); client/scope model → T1/T2; tier 1 (auto + defined) → T3/T9/T10; tier 2 + read-only user → T12/T15; connection resolution + pointer → T4/T8; formats/streaming → T11; audit → T13; error semantics → T7/T10/T12 route code; UI page → T14; rate limiting → T7; healthz → T5/T13.
- **Port:** 8003 everywhere (spec amended; 8002 belongs to ct-batch).
- **Known simplifications vs spec, both spec-amended:** limit+offset instead of keyset cursors; streamed responses audit `rows_returned=0` (documented in T13).
- **Type consistency:** `ClientContext` field names match registry payload keys (`rate_limit_per_min`, `max_result_rows`); `Dataset` fields match between catalog/queries/routes; `generate_key` tuple order (key, prefix, hash) consistent between T2 code and tests.
