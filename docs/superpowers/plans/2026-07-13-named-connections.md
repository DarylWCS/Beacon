# Named Connections Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let operators define database connections (DB2/Postgres/Snowflake/ClickHouse) in the Config UI, store them with encrypted secrets in `ct_config`, and have batch-feed extracts and the CDC service reference a connection by name instead of a bare database type.

**Architecture:** ct-api owns the `connections` table and the Fernet encryption key. Worker services (ct-batch, cdc) fetch **decrypted** connection params from ct-api over the trusted internal docker network via a token-gated `/resolved` endpoint. All operations that actually open a DB2/Snowflake connection (extract, test, discover) run in ct-batch, which is the only service with those drivers. Existing feeds are auto-migrated by seeding `*-default` connections from current env values.

**Tech Stack:** FastAPI + async SQLAlchemy + asyncpg (ct-api), `cryptography.fernet` (encryption), ibm_db / clickhouse_connect / snowflake / pg8000 (ct-batch drivers), React 19 + TypeScript + TanStack Query + Zod + Tailwind (ct_config UI), Alembic (migrations), Docker Compose.

## Global Constraints

- Python 3.12+, modern type hints (`str | None`, not `Optional[str]`) — copied from CLAUDE.md.
- Pydantic v2 for API schemas; async SQLAlchemy with asyncpg for ct-api.
- The Fernet key `CT_SECRET_KEY` lives **only in ct-api**. Worker services never hold it.
- Secrets are NEVER returned by any public endpoint — only the token-gated `/resolved` endpoint emits plaintext secrets, only over the internal network.
- The bootstrap `ct_config` Postgres connection (ct-api's own DB, and ct-batch's run-history/`get_config_connection`) is intentionally NEVER a managed connection — it stays env-based.
- Connection types are exactly: `db2`, `postgres`, `snowflake`, `clickhouse`.
- Existing env vars (`DB2_DSN`, `CLICKHOUSE_*`, `DB_*`, `SNOWFLAKE_*`) remain for the one-time seed + fallback; changes are additive so first deploy is non-breaking.
- Follow existing code patterns: routers under `ct_api/app/api/routes/`, models under `ct_api/app/models/`, UI pages under `ct_config/src/pages/`, API clients under `ct_config/src/api/`.
- Work happens on branch `feat/named-connections`.

---

## File Structure

**ct-api (config plane)**
- Create `ct_api/app/crypto.py` — Fernet encrypt/decrypt of a secrets dict.
- Create `ct_api/app/connections_spec.py` — per-type param/secret field spec (shared source of truth).
- Create `ct_api/app/models/connection.py` — `Connection` ORM model.
- Create `ct_api/app/schemas/connection.py` — Pydantic create/update/response schemas.
- Create `ct_api/app/api/routes/connections.py` — CRUD + `/resolved`.
- Create `ct_api/app/seed_connections.py` — idempotent env→connection seed + feed repoint.
- Create `ct_api/alembic/versions/008_add_connections.py` — schema migration.
- Modify `ct_api/app/models/__init__.py`, `ct_api/app/models/batch_feed.py`, `ct_api/app/schemas/batch_feed.py`, `ct_api/app/api/routes/batch_feeds.py`, `ct_api/app/main.py`, `ct_api/app/config.py`, `ct_api/requirements.txt`.

**ct-batch (consumer + test/discover)**
- Create `ct_batch/conn_config.py` — `ConnConfig` adapter (resolved connection → sink/source attribute names).
- Create `ct_batch/connection_client.py` — fetch `/resolved` from ct-api.
- Modify `ct_batch/config.py`, `ct_batch/feed_loader.py`, `ct_batch/runner.py`, `ct_batch/api.py`.

**cdc-service**
- Modify `ct_csnx/config.py`, `ct_csnx/service.py`.

**UI (ct_config)**
- Create `ct_config/src/types/connection.ts`, `ct_config/src/api/connections.ts`, `ct_config/src/hooks/useConnections.ts`.
- Create `ct_config/src/lib/connectionSpec.ts` — per-type field spec mirroring the backend.
- Create pages: `pages/connections/ConnectionListPage.tsx`, `ConnectionCreatePage.tsx`, `ConnectionEditPage.tsx`, and `components/connections/ConnectionForm.tsx`.
- Modify `ct_config/src/App.tsx`, `components/layout/Sidebar.tsx`, `components/batchFeeds/BatchFeedForm.tsx`, `api/batchControl.ts`, `types/batchFeed.ts`.

**Ops**
- Modify `docker-compose.yml`, `.env.example` (repo root), and service `.env.example` files.

---

## Task 1: Fernet crypto helper (ct-api)

**Files:**
- Modify: `ct_api/requirements.txt`
- Modify: `ct_api/app/config.py`
- Create: `ct_api/app/crypto.py`
- Test: `ct_api/tests/test_crypto.py`

**Interfaces:**
- Produces: `encrypt_secrets(data: dict) -> str`, `decrypt_secrets(token: str) -> dict` in `app.crypto`; `settings.secret_key: str` in `app.config`.

- [ ] **Step 1: Add dependency**

Add to `ct_api/requirements.txt` (new line):

```
cryptography>=42.0
```

- [ ] **Step 2: Add secret_key to settings**

In `ct_api/app/config.py`, add a field to `Settings`:

```python
class Settings(BaseSettings):
    # ... existing fields ...
    secret_key: str = ""  # base64 32-byte Fernet key; env CT_SECRET_KEY
```

Note: `BaseSettings` maps `CT_SECRET_KEY` env → `secret_key` by default (case-insensitive). Confirm by env name `CT_SECRET_KEY`.

- [ ] **Step 3: Write the failing test**

Create `ct_api/tests/test_crypto.py`:

```python
import pytest
from cryptography.fernet import Fernet


def test_encrypt_decrypt_roundtrip(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("CT_SECRET_KEY", key)
    import importlib
    from app import config as config_mod
    importlib.reload(config_mod)
    from app import crypto
    importlib.reload(crypto)

    token = crypto.encrypt_secrets({"password": "s3cret"})
    assert token != "s3cret"
    assert crypto.decrypt_secrets(token) == {"password": "s3cret"}


def test_decrypt_with_wrong_key_fails(monkeypatch):
    from app import crypto
    importlib.import_module  # keep import
    good = Fernet.generate_key()
    token = Fernet(good).encrypt(b'{"password": "x"}').decode()
    monkeypatch.setattr(crypto, "_fernet", lambda: Fernet(Fernet.generate_key()))
    with pytest.raises(Exception):
        crypto.decrypt_secrets(token)


def test_empty_dict_roundtrips(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("CT_SECRET_KEY", key)
    import importlib
    from app import config as config_mod
    importlib.reload(config_mod)
    from app import crypto
    importlib.reload(crypto)
    token = crypto.encrypt_secrets({})
    assert crypto.decrypt_secrets(token) == {}
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_crypto.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.crypto'`.

- [ ] **Step 5: Write minimal implementation**

Create `ct_api/app/crypto.py`:

```python
"""Symmetric encryption for connection secrets, keyed by CT_SECRET_KEY."""
import json
from functools import lru_cache

from cryptography.fernet import Fernet

from app.config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    if not settings.secret_key:
        raise RuntimeError("CT_SECRET_KEY is not set; cannot encrypt/decrypt secrets")
    return Fernet(settings.secret_key.encode())


def encrypt_secrets(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_secrets(token: str) -> dict:
    if not token:
        return {}
    return json.loads(_fernet().decrypt(token.encode()).decode())
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_crypto.py -v`
Expected: PASS (3 tests).

- [ ] **Step 7: Commit**

```bash
git add ct_api/requirements.txt ct_api/app/config.py ct_api/app/crypto.py ct_api/tests/test_crypto.py
git commit -m "feat(ct-api): Fernet crypto helper for connection secrets"
```

---

## Task 2: Per-type connection spec (ct-api)

**Files:**
- Create: `ct_api/app/connections_spec.py`
- Test: `ct_api/tests/test_connections_spec.py`

**Interfaces:**
- Produces: `CONN_SPECS: dict[str, dict]` (keys `params`, `secrets`), `CONN_TYPES: tuple[str, ...]`, `split_fields(conn_type, values) -> tuple[dict, dict]` (returns `(params, secrets)`), `secret_field_names(conn_type) -> list[str]`.

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_connections_spec.py`:

```python
import pytest
from app.connections_spec import CONN_SPECS, CONN_TYPES, split_fields, secret_field_names


def test_known_types():
    assert set(CONN_TYPES) == {"db2", "postgres", "snowflake", "clickhouse"}


def test_split_fields_db2():
    values = {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}
    params, secrets = split_fields("db2", values)
    assert params == {"host": "h", "port": "50000", "database": "D", "user": "u"}
    assert secrets == {"password": "p"}


def test_split_fields_ignores_unknown_keys():
    params, secrets = split_fields("clickhouse", {"host": "h", "junk": 1, "password": "p"})
    assert "junk" not in params and "junk" not in secrets


def test_secret_field_names():
    assert secret_field_names("snowflake") == ["passphrase"]
    assert secret_field_names("db2") == ["password"]


def test_unknown_type_raises():
    with pytest.raises(ValueError):
        split_fields("oracle", {})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_connections_spec.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_api/app/connections_spec.py`:

```python
"""Single source of truth for which fields each connection type has, and which
of those are secret. The UI mirrors this in ct_config/src/lib/connectionSpec.ts."""

CONN_SPECS: dict[str, dict] = {
    "db2": {
        "params": ["host", "port", "database", "user"],
        "secrets": ["password"],
    },
    "postgres": {
        "params": ["instance", "db", "user"],
        "secrets": ["password"],
    },
    "clickhouse": {
        "params": ["host", "port", "user", "database", "secure"],
        "secrets": ["password"],
    },
    "snowflake": {
        # private key stays a mounted file path (not stored); only passphrase is secret
        "params": ["account", "user", "warehouse", "role", "database", "private_key_path"],
        "secrets": ["passphrase"],
    },
}

CONN_TYPES: tuple[str, ...] = tuple(CONN_SPECS.keys())


def _spec(conn_type: str) -> dict:
    spec = CONN_SPECS.get(conn_type)
    if spec is None:
        raise ValueError(f"Unknown conn_type {conn_type!r}. Known: {sorted(CONN_SPECS)}")
    return spec


def split_fields(conn_type: str, values: dict) -> tuple[dict, dict]:
    """Split a flat field dict into (params, secrets), dropping unknown keys."""
    spec = _spec(conn_type)
    params = {k: values[k] for k in spec["params"] if k in values}
    secrets = {k: values[k] for k in spec["secrets"] if k in values}
    return params, secrets


def secret_field_names(conn_type: str) -> list[str]:
    return list(_spec(conn_type)["secrets"])
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_connections_spec.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/connections_spec.py ct_api/tests/test_connections_spec.py
git commit -m "feat(ct-api): per-type connection field spec"
```

---

## Task 3: Connection model + schema migration (ct-api)

**Files:**
- Create: `ct_api/app/models/connection.py`
- Modify: `ct_api/app/models/__init__.py`
- Modify: `ct_api/app/models/batch_feed.py`
- Create: `ct_api/alembic/versions/008_add_connections.py`
- Modify: `ct_api/app/main.py` (idempotent dev ALTERs)
- Modify: `ct_api/tests/conftest.py` (test-harness compatibility — see Step 7)
- Test: `ct_api/tests/test_connection_model.py`

**Env note:** run ct_api tests with `./.venv/Scripts/python.exe -m pytest` (the system Python has an incompatible FastAPI). The shared `conftest.py` uses in-memory SQLite and creates only a hardcoded subset of tables; this task extends it so connection + feed DB tests in Tasks 5–8 can run.

**Interfaces:**
- Produces: `Connection` model with columns `id, name, description, conn_type, params (JSON), secrets_encrypted (Text), enabled, created_at, updated_at`; `BatchFeed.source_connection_id`, `BatchFeed.target_connection_id` (nullable String FKs); `batch_feeds` compiles on SQLite (for tests).

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_connection_model.py`:

```python
from app.models.connection import Connection
from app.models.batch_feed import BatchFeed


def test_connection_columns():
    cols = set(Connection.__table__.columns.keys())
    assert {"id", "name", "conn_type", "params", "secrets_encrypted", "enabled"} <= cols


def test_connection_name_unique():
    uniques = [c.name for c in Connection.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    assert "connections_name_key" in uniques


def test_batch_feed_has_connection_fks():
    cols = set(BatchFeed.__table__.columns.keys())
    assert "source_connection_id" in cols
    assert "target_connection_id" in cols
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_connection_model.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.models.connection'`.

- [ ] **Step 3: Create the model**

Create `ct_api/app/models/connection.py`:

```python
from sqlalchemy import String, Boolean, JSON, Text, CheckConstraint, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, gen_uuid


class Connection(Base, TimestampMixin):
    __tablename__ = "connections"
    __table_args__ = (
        UniqueConstraint("name", name="connections_name_key"),
        CheckConstraint(
            "conn_type in ('db2','postgres','snowflake','clickhouse')",
            name="connections_conn_type_check",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    conn_type: Mapped[str] = mapped_column(String(50), nullable=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    secrets_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
```

- [ ] **Step 4: Register the model and add feed FKs**

In `ct_api/app/models/__init__.py`, add the import and `__all__` entry:

```python
from app.models.connection import Connection
```
```python
    "Connection",
```

In `ct_api/app/models/batch_feed.py`, add two columns to `BatchFeed` (after `auto_create_target`):

```python
    source_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("connections.id", ondelete="RESTRICT"), nullable=True
    )
    target_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("connections.id", ondelete="RESTRICT"), nullable=True
    )
```

(`ForeignKey` is already imported in that file.)

Also make `batch_feeds` compilable on SQLite (so the client-based feed tests in Tasks 5, 7, 8 can create the table) by giving the `postgresql.ARRAY` column a SQLite variant. Change the `primary_key_columns` column to:

```python
    primary_key_columns: Mapped[list[str]] = mapped_column(
        ARRAY(Text).with_variant(JSON, "sqlite"), nullable=False, default=list
    )
```

Add `JSON` to the top-of-file `from sqlalchemy import (...)` list. This is behavior-preserving on Postgres (still `ARRAY(Text)`); only the SQLite DDL differs.

- [ ] **Step 5: Add idempotent dev ALTERs**

In `ct_api/app/main.py` `lifespan`, after the existing `atlas_cards` ALTER block, add:

```python
        try:
            await conn.exec_driver_sql(
                "ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS source_connection_id VARCHAR(50)")
            await conn.exec_driver_sql(
                "ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS target_connection_id VARCHAR(50)")
        except Exception:
            pass
```

- [ ] **Step 6: Write the Alembic migration**

Create `ct_api/alembic/versions/008_add_connections.py`:

```python
"""add connections table and batch_feeds connection FKs

Revision ID: 008_add_connections
Revises: 007_add_current_table_config
"""
from alembic import op
import sqlalchemy as sa

revision = "008_add_connections"
down_revision = "007_add_current_table_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connections",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("conn_type", sa.String(50), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("secrets_encrypted", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("name", name="connections_name_key"),
        sa.CheckConstraint(
            "conn_type in ('db2','postgres','snowflake','clickhouse')",
            name="connections_conn_type_check",
        ),
    )
    op.add_column("batch_feeds", sa.Column("source_connection_id", sa.String(50), nullable=True))
    op.add_column("batch_feeds", sa.Column("target_connection_id", sa.String(50), nullable=True))
    op.create_foreign_key(
        "batch_feeds_source_connection_fk", "batch_feeds", "connections",
        ["source_connection_id"], ["id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "batch_feeds_target_connection_fk", "batch_feeds", "connections",
        ["target_connection_id"], ["id"], ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("batch_feeds_target_connection_fk", "batch_feeds", type_="foreignkey")
    op.drop_constraint("batch_feeds_source_connection_fk", "batch_feeds", type_="foreignkey")
    op.drop_column("batch_feeds", "target_connection_id")
    op.drop_column("batch_feeds", "source_connection_id")
    op.drop_table("connections")
```

Verify `down_revision` matches the newest existing revision id: run `cd ct_api && python -c "import os; print([f for f in os.listdir('alembic/versions') if f.endswith('.py')])"` and open the latest file to confirm its `revision` string. Adjust `down_revision` if the real head differs from `007_add_current_table_config`.

- [ ] **Step 7: Extend the test harness (conftest)**

In `ct_api/tests/conftest.py`, extend the `db_session` fixture's `wanted` table list so connection and feed tests can create their tables on SQLite. Change the comprehension filter to also include `connections` and the `batch_feed*` tables:

```python
        wanted = [
            t for name, t in Base.metadata.tables.items()
            if name.startswith("atlas_")
            or name.startswith("batch_feed")
            or name == "connections"
            or name in ("event_types", "event_fields", "metrics", "accumulators")
        ]
```

This relies on the `primary_key_columns` SQLite variant from Step 3 so `batch_feeds` now compiles under SQLite.

- [ ] **Step 8: Run tests to verify they pass**

Run: `cd ct_api && ./.venv/Scripts/python.exe -m pytest tests/test_connection_model.py -v`
Expected: PASS (3 tests). Also run the full suite once to confirm the conftest change didn't break existing tests: `./.venv/Scripts/python.exe -m pytest -q` → all pass (127 baseline + 3 new).

- [ ] **Step 9: Commit**

```bash
git add ct_api/app/models/connection.py ct_api/app/models/__init__.py ct_api/app/models/batch_feed.py ct_api/app/main.py ct_api/alembic/versions/008_add_connections.py ct_api/tests/conftest.py ct_api/tests/test_connection_model.py
git commit -m "feat(ct-api): connections table + batch_feeds connection FKs"
```

---

## Task 4: Connection Pydantic schemas (ct-api)

**Files:**
- Create: `ct_api/app/schemas/connection.py`
- Test: `ct_api/tests/test_connection_schema.py`

**Interfaces:**
- Produces: `ConnectionCreate` (fields: `name, description, conn_type, enabled, fields: dict`), `ConnectionUpdate` (all optional), `ConnectionResponse` (fields: `id, name, description, conn_type, enabled, params, has_secret: dict[str, bool], created_at, updated_at`).

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_connection_schema.py`:

```python
import pytest
from pydantic import ValidationError
from app.schemas.connection import ConnectionCreate, ConnectionResponse


def test_create_valid():
    c = ConnectionCreate(
        name="db2-prod", conn_type="db2",
        fields={"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"},
    )
    assert c.conn_type == "db2"
    assert c.fields["password"] == "p"


def test_create_rejects_unknown_type():
    with pytest.raises(ValidationError):
        ConnectionCreate(name="x", conn_type="oracle", fields={})


def test_response_never_exposes_secret_values():
    fields = ConnectionResponse.model_fields
    assert "has_secret" in fields
    assert "secrets_encrypted" not in fields
    assert "fields" not in fields  # response uses params + has_secret, not raw fields
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_connection_schema.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_api/app/schemas/connection.py`:

```python
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ConnType = Literal["db2", "postgres", "snowflake", "clickhouse"]


class ConnectionCreate(BaseModel):
    name: str
    description: str | None = None
    conn_type: ConnType
    enabled: bool = True
    # flat dict of all params + secrets; server splits via connections_spec
    fields: dict = Field(default_factory=dict)


class ConnectionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    # only keys present are updated; blank secret value preserves the stored one
    fields: dict | None = None


class ConnectionResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    conn_type: ConnType
    enabled: bool
    params: dict = Field(default_factory=dict)
    has_secret: dict[str, bool] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_connection_schema.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/schemas/connection.py ct_api/tests/test_connection_schema.py
git commit -m "feat(ct-api): connection Pydantic schemas with masked responses"
```

---

## Task 5: Connection CRUD routes (ct-api)

**Files:**
- Create: `ct_api/app/api/routes/connections.py`
- Modify: `ct_api/app/main.py` (mount router)
- Test: `ct_api/tests/test_connections_api.py`

**Interfaces:**
- Consumes: `encrypt_secrets`/`decrypt_secrets` (Task 1), `split_fields`/`secret_field_names` (Task 2), `Connection` (Task 3), schemas (Task 4).
- Produces: router at `/api/v1/connections` with GET (list/one), POST, PATCH, DELETE. Helper `_to_response(conn) -> ConnectionResponse` (builds `has_secret` from decrypting `secrets_encrypted`).

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_connections_api.py` (mirrors `tests/conftest.py` client fixture used by other API tests):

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


async def test_create_then_get_masks_secret(client):
    body = {"name": "ch-cloud", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "d", "secure": True, "password": "pw"}}
    r = await client.post("/api/v1/connections", json=body)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["params"]["host"] == "h"
    assert "password" not in data["params"]
    assert data["has_secret"]["password"] is True
    assert "pw" not in r.text

    r2 = await client.get(f"/api/v1/connections/{data['id']}")
    assert "pw" not in r2.text


async def test_patch_blank_secret_preserves(client):
    body = {"name": "db2-a", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "orig"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    # patch without password -> preserved
    r = await client.patch(f"/api/v1/connections/{cid}", json={"fields": {"host": "h2"}})
    assert r.status_code == 200
    assert r.json()["params"]["host"] == "h2"
    assert r.json()["has_secret"]["password"] is True


async def test_delete_blocked_when_referenced(client):
    # create a connection, attach to a feed, expect 409 on delete
    body = {"name": "db2-ref", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    feed = {"name": "f1", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_type": "postgres", "target_schema": "s", "target_table": "t",
            "load_mode": "full_refresh", "schedule_cron": "0 * * * *",
            "source_connection_id": cid, "columns": [
                {"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    await client.post("/api/v1/batch-feeds", json=feed)
    r = await client.delete(f"/api/v1/connections/{cid}")
    assert r.status_code == 409
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_connections_api.py -v`
Expected: FAIL (router not mounted → 404).

- [ ] **Step 3: Write the router**

Create `ct_api/app/api/routes/connections.py`:

```python
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.crypto import encrypt_secrets, decrypt_secrets
from app.connections_spec import split_fields, secret_field_names, CONN_TYPES
from app.models.connection import Connection
from app.models.batch_feed import BatchFeed
from app.schemas.connection import ConnectionCreate, ConnectionUpdate, ConnectionResponse

router = APIRouter(prefix="/connections", tags=["connections"])


def _to_response(conn: Connection) -> ConnectionResponse:
    secrets = decrypt_secrets(conn.secrets_encrypted or "")
    has_secret = {name: bool(secrets.get(name)) for name in secret_field_names(conn.conn_type)}
    return ConnectionResponse(
        id=conn.id, name=conn.name, description=conn.description,
        conn_type=conn.conn_type, enabled=conn.enabled, params=conn.params,
        has_secret=has_secret, created_at=conn.created_at, updated_at=conn.updated_at,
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

    if data.name is not None:
        conn.name = data.name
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
        # merge secrets: a provided non-empty value replaces; blank/absent preserves
        stored = decrypt_secrets(conn.secrets_encrypted or "")
        for k, v in new_secrets.items():
            if v:
                stored[k] = v
        conn.secrets_encrypted = encrypt_secrets(stored)

    await db.commit()
    await db.refresh(conn)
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
    await db.delete(conn)
    await db.commit()
```

- [ ] **Step 4: Mount the router**

In `ct_api/app/main.py`, add `connections` to the routes import tuple and add:

```python
app.include_router(connections.router, prefix="/api/v1")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_connections_api.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/connections.py ct_api/app/main.py ct_api/tests/test_connections_api.py
git commit -m "feat(ct-api): connection CRUD routes with masking + delete guard"
```

---

## Task 6: Internal /resolved endpoints (ct-api)

**Files:**
- Modify: `ct_api/app/api/routes/connections.py`
- Modify: `ct_api/app/config.py`
- Test: `ct_api/tests/test_connections_resolved.py`

**Interfaces:**
- Consumes: `settings.internal_token` (env `CT_INTERNAL_TOKEN`).
- Produces: `GET /connections/{conn_id}/resolved` and `GET /connections/by-name/{name}/resolved`, both requiring header `X-Internal-Token`, returning `{"id", "name", "conn_type", "params", "secrets"}` (decrypted). `include_in_schema=False`.

- [ ] **Step 1: Add internal_token to settings**

In `ct_api/app/config.py` add to `Settings`:

```python
    internal_token: str = ""  # env CT_INTERNAL_TOKEN; gates /resolved
```

- [ ] **Step 2: Write the failing test**

Create `ct_api/tests/test_connections_resolved.py`:

```python
import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("CT_INTERNAL_TOKEN", "tok123")
    import importlib
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


async def test_resolved_requires_token(client):
    body = {"name": "db2-r", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    r = await client.get(f"/api/v1/connections/{cid}/resolved")
    assert r.status_code == 401
    r2 = await client.get(f"/api/v1/connections/{cid}/resolved", headers={"X-Internal-Token": "tok123"})
    assert r2.status_code == 200
    assert r2.json()["secrets"]["password"] == "p"


async def test_resolved_by_name(client):
    body = {"name": "db2-byname", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    await client.post("/api/v1/connections", json=body)
    r = await client.get("/api/v1/connections/by-name/db2-byname/resolved",
                         headers={"X-Internal-Token": "tok123"})
    assert r.status_code == 200
    assert r.json()["conn_type"] == "db2"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_connections_resolved.py -v`
Expected: FAIL (endpoints 404).

- [ ] **Step 4: Add the endpoints**

Append to `ct_api/app/api/routes/connections.py` (add `Header` to the fastapi import at top: `from fastapi import APIRouter, Depends, HTTPException, Query, Header` and `from app.config import settings`):

```python
def _resolved_payload(conn: Connection) -> dict:
    return {
        "id": conn.id, "name": conn.name, "conn_type": conn.conn_type,
        "params": conn.params, "secrets": decrypt_secrets(conn.secrets_encrypted or ""),
    }


def _check_internal(token: str | None) -> None:
    if not settings.internal_token or token != settings.internal_token:
        raise HTTPException(401, "invalid internal token")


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
```

Note: register `/by-name/{name}/resolved` — FastAPI matches the more specific literal path before `/{conn_id}/resolved` regardless of order, but to be safe these are distinct enough (`by-name` can't collide with a uuid id). No action needed.

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_connections_resolved.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/connections.py ct_api/app/config.py ct_api/tests/test_connections_resolved.py
git commit -m "feat(ct-api): token-gated /resolved endpoints for workers"
```

---

## Task 7: Feed schema/routes carry connection ids + derive type (ct-api)

**Files:**
- Modify: `ct_api/app/schemas/batch_feed.py`
- Modify: `ct_api/app/api/routes/batch_feeds.py`
- Test: `ct_api/tests/test_batch_feed_connection.py`

**Interfaces:**
- Consumes: `Connection` (Task 3).
- Produces: `BatchFeedBase.source_connection_id`, `.target_connection_id` (optional str); on create/update, when a connection id is given, `source_type`/`target_type` are overwritten with the referenced connection's `conn_type`.

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_batch_feed_connection.py`:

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


async def test_feed_derives_target_type_from_connection(client):
    conn = {"name": "ch-1", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "d", "secure": True, "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    feed = {"name": "f-derive", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_type": "postgres",  # deliberately wrong; should be overwritten to clickhouse
            "target_schema": "s", "target_table": "t", "load_mode": "full_refresh",
            "schedule_cron": "0 * * * *", "target_connection_id": cid,
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 201, r.text
    assert r.json()["target_type"] == "clickhouse"
    assert r.json()["target_connection_id"] == cid


async def test_feed_rejects_unknown_connection(client):
    feed = {"name": "f-bad", "source_type": "db2", "source_config": {},
            "target_type": "postgres", "target_schema": "s", "target_table": "t",
            "load_mode": "full_refresh", "schedule_cron": "0 * * * *",
            "source_connection_id": "does-not-exist",
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 400
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_batch_feed_connection.py -v`
Expected: FAIL (fields not accepted / type not derived).

- [ ] **Step 3: Add fields to schemas**

In `ct_api/app/schemas/batch_feed.py`, add to `BatchFeedBase` (and thus `BatchFeedResponse`), and to `BatchFeedUpdate`:

```python
    source_connection_id: str | None = None
    target_connection_id: str | None = None
```

- [ ] **Step 4: Derive type + validate in routes**

In `ct_api/app/api/routes/batch_feeds.py`, add a helper and call it in create + update. Add imports:

```python
from app.models.connection import Connection
```

Helper:

```python
async def _resolve_conn_type(db: AsyncSession, conn_id: str) -> str:
    conn = (await db.execute(select(Connection).where(Connection.id == conn_id))).scalar_one_or_none()
    if conn is None:
        raise HTTPException(400, f"Unknown connection_id {conn_id!r}")
    return conn.conn_type
```

In `create_batch_feed`, before constructing `BatchFeed(...)`:

```python
    source_type = data.source_type
    target_type = data.target_type
    if data.source_connection_id:
        source_type = await _resolve_conn_type(db, data.source_connection_id)
    if data.target_connection_id:
        target_type = await _resolve_conn_type(db, data.target_connection_id)
```

Then pass `source_type=source_type`, `target_type=target_type`, plus `source_connection_id=data.source_connection_id`, `target_connection_id=data.target_connection_id` into the `BatchFeed(...)` constructor.

In `update_batch_feed`, after `update_data = data.model_dump(exclude_unset=True)`, add:

```python
    if update_data.get("source_connection_id"):
        update_data["source_type"] = await _resolve_conn_type(db, update_data["source_connection_id"])
    if update_data.get("target_connection_id"):
        update_data["target_type"] = await _resolve_conn_type(db, update_data["target_connection_id"])
```

(The existing `for key, value in update_data.items(): setattr(feed, key, value)` loop then applies them.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_batch_feed_connection.py tests/test_batch_feed_schema.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/schemas/batch_feed.py ct_api/app/api/routes/batch_feeds.py ct_api/tests/test_batch_feed_connection.py
git commit -m "feat(ct-api): feeds reference connections; derive type from connection"
```

---

## Task 8: Seed default connections from env + repoint feeds (ct-api)

**Files:**
- Create: `ct_api/app/seed_connections.py`
- Modify: `ct_api/app/main.py` (invoke on startup)
- Test: `ct_api/tests/test_seed_connections.py`

**Interfaces:**
- Consumes: `encrypt_secrets` (Task 1), `Connection` + `BatchFeed` (Task 3).
- Produces: `async def seed_connections(session) -> None` — idempotent (no-op if any connection exists); parses env, creates `db2-default`, `postgres-default`, `clickhouse-default`, optionally `snowflake-default`; repoints feeds lacking connection ids. `parse_db2_dsn(dsn: str) -> dict`.

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_seed_connections.py`:

```python
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("DB2_DSN", "DATABASE=CSNXCQA;HOSTNAME=1.2.3.4;PORT=50000;PROTOCOL=TCPIP;UID=db2inst1;PWD=secret")
    monkeypatch.setenv("CLICKHOUSE_HOST", "clickhouse")
    monkeypatch.setenv("CLICKHOUSE_PORT", "8123")
    monkeypatch.setenv("CLICKHOUSE_USER", "ct")
    monkeypatch.setenv("CLICKHOUSE_PASSWORD", "ct_local_pw")
    monkeypatch.setenv("CLICKHOUSE_DATABASE", "ct_events")
    monkeypatch.setenv("CLICKHOUSE_SECURE", "false")
    monkeypatch.setenv("CLOUD_SQL_INSTANCE", "proj:reg:inst")
    monkeypatch.setenv("DB_USER", "csnx")
    monkeypatch.setenv("DB_PASSWORD", "pgpw")
    monkeypatch.setenv("DB_DATA_NAME", "ct_data")
    monkeypatch.delenv("SNOWFLAKE_ACCOUNT", raising=False)


def test_parse_db2_dsn():
    from app.seed_connections import parse_db2_dsn
    p = parse_db2_dsn("DATABASE=D;HOSTNAME=h;PORT=50000;PROTOCOL=TCPIP;UID=u;PWD=pw")
    assert p == {"database": "D", "host": "h", "port": "50000", "user": "u", "password": "pw"}


async def test_seed_creates_defaults_and_repoints(db_session):
    from app.seed_connections import seed_connections
    from app.models.connection import Connection
    from app.models.batch_feed import BatchFeed

    feed = BatchFeed(name="f", source_type="db2", source_config={}, target_type="clickhouse",
                     target_schema="s", target_table="t", load_mode="full_refresh",
                     schedule_cron="0 * * * *", primary_key_columns=[])
    db_session.add(feed)
    await db_session.commit()

    await seed_connections(db_session)

    names = {c.name for c in (await db_session.execute(select(Connection))).scalars()}
    assert {"db2-default", "postgres-default", "clickhouse-default"} <= names
    assert "snowflake-default" not in names  # SNOWFLAKE_ACCOUNT unset

    await db_session.refresh(feed)
    assert feed.source_connection_id is not None
    assert feed.target_connection_id is not None


async def test_seed_is_idempotent(db_session):
    from app.seed_connections import seed_connections
    from app.models.connection import Connection
    from sqlalchemy import func
    await seed_connections(db_session)
    n1 = (await db_session.execute(select(func.count(Connection.id)))).scalar()
    await seed_connections(db_session)
    n2 = (await db_session.execute(select(func.count(Connection.id)))).scalar()
    assert n1 == n2
```

Note: `db_session` fixture — if `tests/conftest.py` lacks it, add an async fixture yielding a session bound to the same test DB the `client` fixture uses (follow the existing conftest pattern; reuse its engine/session factory).

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_seed_connections.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write the seed module**

Create `ct_api/app/seed_connections.py`:

```python
"""Idempotent one-time seed: create *-default connections from current env
values and repoint existing feeds that have no connection id yet."""
import os
import logging

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import encrypt_secrets
from app.models.connection import Connection
from app.models.batch_feed import BatchFeed

logger = logging.getLogger(__name__)


def parse_db2_dsn(dsn: str) -> dict:
    kv = {}
    for part in dsn.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            kv[k.strip().upper()] = v.strip()
    return {
        "database": kv.get("DATABASE", ""),
        "host": kv.get("HOSTNAME", ""),
        "port": kv.get("PORT", ""),
        "user": kv.get("UID", ""),
        "password": kv.get("PWD", ""),
    }


def _defaults_from_env() -> list[dict]:
    out: list[dict] = []

    dsn = os.getenv("DB2_DSN", "")
    if dsn:
        p = parse_db2_dsn(dsn)
        pw = p.pop("password", "")
        out.append({"name": "db2-default", "conn_type": "db2", "params": p, "secrets": {"password": pw}})

    if os.getenv("CLOUD_SQL_INSTANCE"):
        out.append({"name": "postgres-default", "conn_type": "postgres",
                    "params": {"instance": os.getenv("CLOUD_SQL_INSTANCE", ""),
                               "db": os.getenv("DB_DATA_NAME", "ct_data"),
                               "user": os.getenv("DB_USER", "csnx")},
                    "secrets": {"password": os.getenv("DB_PASSWORD", "")}})

    if os.getenv("CLICKHOUSE_HOST"):
        out.append({"name": "clickhouse-default", "conn_type": "clickhouse",
                    "params": {"host": os.getenv("CLICKHOUSE_HOST", ""),
                               "port": os.getenv("CLICKHOUSE_PORT", "8123"),
                               "user": os.getenv("CLICKHOUSE_USER", ""),
                               "database": os.getenv("CLICKHOUSE_DATABASE", "default"),
                               "secure": os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true"},
                    "secrets": {"password": os.getenv("CLICKHOUSE_PASSWORD", "")}})

    if os.getenv("SNOWFLAKE_ACCOUNT"):
        out.append({"name": "snowflake-default", "conn_type": "snowflake",
                    "params": {"account": os.getenv("SNOWFLAKE_ACCOUNT", ""),
                               "user": os.getenv("SNOWFLAKE_USER", ""),
                               "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE", "CT_INGEST_WH"),
                               "role": os.getenv("SNOWFLAKE_ROLE", "CT_INGEST_ROLE"),
                               "database": os.getenv("SNOWFLAKE_SNAPSHOT_DATABASE", "ct_snapshots"),
                               "private_key_path": os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH", "")},
                    "secrets": {"passphrase": os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", "")}})
    return out


async def seed_connections(session: AsyncSession) -> None:
    existing = (await session.execute(select(func.count(Connection.id)))).scalar()
    if existing:
        return  # already seeded / operator-managed

    by_type: dict[str, str] = {}
    for d in _defaults_from_env():
        conn = Connection(name=d["name"], conn_type=d["conn_type"], params=d["params"],
                          secrets_encrypted=encrypt_secrets(d["secrets"]), enabled=True)
        session.add(conn)
        await session.flush()
        by_type[d["conn_type"]] = conn.id
        logger.info("Seeded connection %s (%s)", d["name"], d["conn_type"])

    feeds = (await session.execute(select(BatchFeed))).scalars().all()
    for feed in feeds:
        if not feed.source_connection_id and feed.source_type in by_type:
            feed.source_connection_id = by_type[feed.source_type]
        if not feed.target_connection_id and feed.target_type in by_type:
            feed.target_connection_id = by_type[feed.target_type]
    await session.commit()
```

- [ ] **Step 4: Invoke on startup**

In `ct_api/app/main.py` `lifespan`, after the ALTER blocks and before `yield`, add:

```python
    from app.seed_connections import seed_connections
    from app.db import async_session
    try:
        async with async_session() as session:
            await seed_connections(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("connection seed failed (non-fatal)")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_seed_connections.py -v`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/seed_connections.py ct_api/app/main.py ct_api/tests/test_seed_connections.py
git commit -m "feat(ct-api): seed default connections from env and repoint feeds"
```

---

## Task 9: ConnConfig adapter (ct-batch)

**Files:**
- Create: `ct_batch/conn_config.py`
- Test: `ct_batch/tests/test_conn_config.py`

**Interfaces:**
- Produces: `ConnConfig(resolved: dict)` exposing attributes the existing sinks/source read: `db2_dsn`; `cloud_sql_instance, db_user, db_password, db_data_name, db_config_name`; `clickhouse_host, clickhouse_port, clickhouse_user, clickhouse_password, clickhouse_database, clickhouse_secure`; `snowflake_account, snowflake_user, snowflake_warehouse, snowflake_role, snowflake_snapshot_database, snowflake_private_key_path, snowflake_private_key_passphrase`. `resolved` shape: `{"conn_type", "params", "secrets"}`.

- [ ] **Step 1: Write the failing test**

Create `ct_batch/tests/test_conn_config.py`:

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from conn_config import ConnConfig


def test_db2_builds_dsn():
    c = ConnConfig({"conn_type": "db2",
                    "params": {"host": "h", "port": "50000", "database": "D", "user": "u"},
                    "secrets": {"password": "pw"}})
    assert "HOSTNAME=h" in c.db2_dsn and "PWD=pw" in c.db2_dsn and "DATABASE=D" in c.db2_dsn


def test_clickhouse_attributes():
    c = ConnConfig({"conn_type": "clickhouse",
                    "params": {"host": "ch", "port": "8123", "user": "ct", "database": "ct_events", "secure": False},
                    "secrets": {"password": "pw"}})
    assert c.clickhouse_host == "ch"
    assert c.clickhouse_port == 8123
    assert c.clickhouse_secure is False
    assert c.clickhouse_password == "pw"


def test_postgres_attributes():
    c = ConnConfig({"conn_type": "postgres",
                    "params": {"instance": "p:r:i", "db": "ct_data", "user": "csnx"},
                    "secrets": {"password": "pgpw"}})
    assert c.cloud_sql_instance == "p:r:i"
    assert c.db_data_name == "ct_data"
    assert c.db_password == "pgpw"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_batch && python -m pytest tests/test_conn_config.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'conn_config'`).

- [ ] **Step 3: Write minimal implementation**

Create `ct_batch/conn_config.py`:

```python
"""Adapter mapping a resolved connection (from ct-api /resolved) onto the
attribute names the existing sinks/source read off the global Config."""


class ConnConfig:
    def __init__(self, resolved: dict) -> None:
        self.conn_type = resolved["conn_type"]
        p = resolved.get("params", {}) or {}
        s = resolved.get("secrets", {}) or {}

        if self.conn_type == "db2":
            self.db2_dsn = (
                f"DATABASE={p.get('database','')};HOSTNAME={p.get('host','')};"
                f"PORT={p.get('port','')};PROTOCOL=TCPIP;"
                f"UID={p.get('user','')};PWD={s.get('password','')}"
            )
        elif self.conn_type == "postgres":
            self.cloud_sql_instance = p.get("instance", "")
            self.db_user = p.get("user", "")
            self.db_password = s.get("password", "")
            self.db_data_name = p.get("db", "")
            self.db_config_name = p.get("db", "")
        elif self.conn_type == "clickhouse":
            self.clickhouse_host = p.get("host", "")
            self.clickhouse_port = int(p.get("port", 8123))
            self.clickhouse_user = p.get("user", "")
            self.clickhouse_password = s.get("password", "")
            self.clickhouse_database = p.get("database", "default")
            self.clickhouse_secure = bool(p.get("secure", True))
        elif self.conn_type == "snowflake":
            self.snowflake_account = p.get("account", "")
            self.snowflake_user = p.get("user", "")
            self.snowflake_warehouse = p.get("warehouse", "CT_INGEST_WH")
            self.snowflake_role = p.get("role", "CT_INGEST_ROLE")
            self.snowflake_snapshot_database = p.get("database", "ct_snapshots")
            self.snowflake_private_key_path = p.get("private_key_path", "")
            self.snowflake_private_key_passphrase = s.get("passphrase", "")
        else:
            raise ValueError(f"Unknown conn_type {self.conn_type!r}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_batch && python -m pytest tests/test_conn_config.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_batch/conn_config.py ct_batch/tests/test_conn_config.py
git commit -m "feat(ct-batch): ConnConfig adapter for resolved connections"
```

---

## Task 10: Connection client + cache (ct-batch)

**Files:**
- Modify: `ct_batch/config.py`
- Create: `ct_batch/connection_client.py`
- Test: `ct_batch/tests/test_connection_client.py`

**Interfaces:**
- Consumes: `config.ct_api_url`, `config.internal_token` (env `CT_INTERNAL_TOKEN`).
- Produces: `ConnectionClient(api_url, internal_token, refresh_interval_s=30)` with `.resolve(conn_id: str) -> dict | None` (cached, refreshes on TTL) and `.resolve_by_name(name) -> dict | None`.

- [ ] **Step 1: Add internal_token to config**

In `ct_batch/config.py`, add field:

```python
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
```

- [ ] **Step 2: Write the failing test**

Create `ct_batch/tests/test_connection_client.py`:

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from connection_client import ConnectionClient


class _FakeResp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status
    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"status {self.status_code}")
    def json(self):
        return self._p


def test_resolve_caches(monkeypatch):
    calls = {"n": 0}
    payload = {"id": "c1", "name": "db2-default", "conn_type": "db2", "params": {}, "secrets": {}}

    def fake_get(url, headers=None, timeout=None):
        calls["n"] += 1
        return _FakeResp(payload)

    client = ConnectionClient("http://api/api/v1", "tok", refresh_interval_s=1000)
    monkeypatch.setattr("connection_client.requests.get", fake_get)
    assert client.resolve("c1")["conn_type"] == "db2"
    assert client.resolve("c1")["conn_type"] == "db2"
    assert calls["n"] == 1  # second call served from cache


def test_resolve_sends_token(monkeypatch):
    seen = {}
    def fake_get(url, headers=None, timeout=None):
        seen["headers"] = headers
        return _FakeResp({"id": "c1", "conn_type": "db2", "params": {}, "secrets": {}})
    client = ConnectionClient("http://api/api/v1", "tok", refresh_interval_s=1000)
    monkeypatch.setattr("connection_client.requests.get", fake_get)
    client.resolve("c1")
    assert seen["headers"]["X-Internal-Token"] == "tok"
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd ct_batch && python -m pytest tests/test_connection_client.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 4: Write minimal implementation**

Create `ct_batch/connection_client.py`:

```python
"""Fetches decrypted connections from ct-api's internal /resolved endpoint,
with a short TTL cache so per-run resolution doesn't hammer the API."""
import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)


class ConnectionClient:
    def __init__(self, api_url: str, internal_token: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._token = internal_token
        self._ttl = refresh_interval_s
        self._cache: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def _headers(self) -> dict:
        return {"X-Internal-Token": self._token}

    def _fetch(self, path: str) -> dict | None:
        try:
            resp = requests.get(f"{self._api_url}{path}", headers=self._headers(), timeout=10)
            resp.raise_for_status()
            return resp.json()
        except Exception:
            logger.exception("Failed to resolve connection at %s", path)
            return None

    def resolve(self, conn_id: str) -> dict | None:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(conn_id)
            if hit and now - hit[0] < self._ttl:
                return hit[1]
        data = self._fetch(f"/connections/{conn_id}/resolved")
        if data is not None:
            with self._lock:
                self._cache[conn_id] = (now, data)
        elif hit:
            return hit[1]  # serve stale on failure
        return data

    def resolve_by_name(self, name: str) -> dict | None:
        return self._fetch(f"/connections/by-name/{name}/resolved")
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd ct_batch && python -m pytest tests/test_connection_client.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_batch/config.py ct_batch/connection_client.py ct_batch/tests/test_connection_client.py
git commit -m "feat(ct-batch): connection client with TTL cache"
```

---

## Task 11: Runner uses resolved connection for source/sink (ct-batch)

**Files:**
- Modify: `ct_batch/feed_loader.py`
- Modify: `ct_batch/runner.py`
- Modify: `ct_batch/service.py`
- Test: `ct_batch/tests/test_runner_connection.py`

**Interfaces:**
- Consumes: `ConnConfig` (Task 9), `ConnectionClient` (Task 10), `BatchFeed.source_connection_id`/`.target_connection_id`.
- Produces: `FeedRunner(config, connection_client)`; when a feed has a connection id, the runner builds `ConnConfig` from the resolved connection and passes it to `SOURCE_REGISTRY.create` / `SINK_REGISTRY.create`; falls back to `self._config` (env) when no id.

- [ ] **Step 1: Add connection ids to the loader dataclass**

In `ct_batch/feed_loader.py`, add to `BatchFeed` dataclass (after `updated_at`):

```python
    source_connection_id: str | None = None
    target_connection_id: str | None = None
```

And in `_parse_feed(...)` `return BatchFeed(...)`, add:

```python
        source_connection_id=item.get("source_connection_id"),
        target_connection_id=item.get("target_connection_id"),
```

- [ ] **Step 2: Write the failing test**

Create `ct_batch/tests/test_runner_connection.py`:

```python
import sys, os, types
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
# ibm_db has no host DLLs; stub it so importing `runner` -> `sources` -> `db2` works.
sys.modules.setdefault("ibm_db", types.ModuleType("ibm_db"))
sys.modules.setdefault("ibm_db_dbi", types.ModuleType("ibm_db_dbi"))

from runner import _config_for_connection


class _FakeClient:
    def __init__(self, resolved):
        self._r = resolved
    def resolve(self, cid):
        return self._r


def test_config_for_connection_returns_connconfig():
    client = _FakeClient({"conn_type": "clickhouse",
                          "params": {"host": "ch", "port": "8123", "user": "ct", "database": "d", "secure": False},
                          "secrets": {"password": "pw"}})
    cfg = _config_for_connection(client, "c1", fallback="FALLBACK")
    assert cfg.clickhouse_host == "ch"


def test_config_for_connection_falls_back_when_no_id():
    cfg = _config_for_connection(_FakeClient(None), None, fallback="FALLBACK")
    assert cfg == "FALLBACK"


def test_config_for_connection_raises_when_unresolvable():
    import pytest
    with pytest.raises(RuntimeError):
        _config_for_connection(_FakeClient(None), "c1", fallback="FALLBACK")
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd ct_batch && python -m pytest tests/test_runner_connection.py -v`
Expected: FAIL (`ImportError: cannot import name '_config_for_connection'`).

- [ ] **Step 4: Implement in runner**

In `ct_batch/runner.py`, add import at top:

```python
from conn_config import ConnConfig
```

Add a module-level helper:

```python
def _config_for_connection(connection_client, conn_id, fallback):
    """Return a ConnConfig for the referenced connection, or `fallback` (the
    global env Config) when no connection id is set. Raise if an id is set but
    cannot be resolved."""
    if not conn_id:
        return fallback
    if connection_client is None:
        raise RuntimeError("connection id set but no connection client configured")
    resolved = connection_client.resolve(conn_id)
    if resolved is None:
        raise RuntimeError(f"could not resolve connection {conn_id!r}")
    return ConnConfig(resolved)
```

Change `FeedRunner.__init__` to accept and store `connection_client` (default `None`), then change lines ~158-159:

```python
        source_cfg = _config_for_connection(self._connection_client, feed.source_connection_id, self._config)
        target_cfg = _config_for_connection(self._connection_client, feed.target_connection_id, self._config)
        source = SOURCE_REGISTRY.create(feed.source_type, source_cfg)
        sink = SINK_REGISTRY.create(feed.target_type, target_cfg)
```

- [ ] **Step 5: Wire the client in service.py**

In `ct_batch/service.py`, construct the client and pass it:

```python
from connection_client import ConnectionClient
```
```python
    connection_client = ConnectionClient(config.ct_api_url, config.internal_token, config.feed_refresh_interval_s)
    runner = FeedRunner(config, connection_client)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd ct_batch && python -m pytest tests/test_runner_connection.py tests/test_runner_watermark.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add ct_batch/feed_loader.py ct_batch/runner.py ct_batch/service.py ct_batch/tests/test_runner_connection.py
git commit -m "feat(ct-batch): resolve source/sink connection per feed at run time"
```

---

## Task 12: ct-batch test/discover control endpoints

**Files:**
- Modify: `ct_batch/api.py`
- Test: `ct_batch/tests/test_api_connection_test.py`

**Interfaces:**
- Consumes: `ConnConfig` (Task 9), `ConnectionClient` (Task 10), `SOURCE_REGISTRY`/`SINK_REGISTRY`.
- Produces: `POST /connections/test` and `POST /connections/discover`, each accepting `{connection_id?, conn_type?, params?, secrets?, source_config?}`. `test` returns `{ok: bool, detail: str}`; `discover` returns `{columns: [...]}`. `build_app(scheduler, config, connection_client)`.

- [ ] **Step 1: Write the failing test**

Create `ct_batch/tests/test_api_connection_test.py`:

```python
import sys, os, types
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
# ibm_db has no host DLLs; stub it so importing `api` -> `sources` -> `db2` works.
sys.modules.setdefault("ibm_db", types.ModuleType("ibm_db"))
sys.modules.setdefault("ibm_db_dbi", types.ModuleType("ibm_db_dbi"))

from fastapi.testclient import TestClient
import api as api_mod
from sinks import REGISTRY as SINK_REGISTRY


class _FakeScheduler:
    def scheduled_feed_ids(self): return []


class _FakeSink:
    def __init__(self, config): self.config = config
    def open(self): pass
    def close(self): pass


def _client(monkeypatch, connection_client=None):
    app = api_mod.build_app(_FakeScheduler(), config=object(), connection_client=connection_client)
    return TestClient(app)


def test_test_inline_clickhouse_ok(monkeypatch):
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _FakeSink)
    c = _client(monkeypatch)
    r = c.post("/connections/test", json={"conn_type": "clickhouse",
              "params": {"host": "h", "port": "8123", "user": "ct", "database": "d", "secure": False},
              "secrets": {"password": "pw"}})
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_test_reports_failure(monkeypatch):
    class _BadSink(_FakeSink):
        def open(self): raise RuntimeError("bad creds")
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _BadSink)
    c = _client(monkeypatch)
    r = c.post("/connections/test", json={"conn_type": "clickhouse", "params": {}, "secrets": {}})
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert "bad creds" in r.json()["detail"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_batch && python -m pytest tests/test_api_connection_test.py -v`
Expected: FAIL (`build_app() got unexpected keyword` / endpoint missing).

- [ ] **Step 3: Implement the endpoints**

In `ct_batch/api.py`: update the signature to `def build_app(scheduler, config, connection_client=None):`, add imports at top:

```python
from conn_config import ConnConfig
from sinks import REGISTRY as SINK_REGISTRY
```

Add request model and endpoints inside `build_app` (before `return app`):

```python
    class ConnTestRequest(BaseModel):
        connection_id: str | None = None
        conn_type: str | None = None
        params: dict = Field(default_factory=dict)
        secrets: dict = Field(default_factory=dict)
        source_config: dict = Field(default_factory=dict)

    def _resolve(body: ConnTestRequest) -> ConnConfig:
        if body.connection_id:
            if connection_client is None:
                raise HTTPException(500, "connection client not configured")
            resolved = connection_client.resolve(body.connection_id)
            if resolved is None:
                raise HTTPException(404, "connection not found")
            return ConnConfig(resolved)
        if not body.conn_type:
            raise HTTPException(400, "connection_id or conn_type required")
        return ConnConfig({"conn_type": body.conn_type, "params": body.params, "secrets": body.secrets})

    @app.post("/connections/test")
    def test_connection(body: ConnTestRequest):
        try:
            cfg = _resolve(body)
        except HTTPException:
            raise
        source_types = set(REGISTRY.known_types())
        try:
            if cfg.conn_type in source_types:
                handler = REGISTRY.create(cfg.conn_type, cfg)
            else:
                handler = SINK_REGISTRY.create(cfg.conn_type, cfg)
            handler.open()
            detail = "connected"
            try:
                handler.close()
            except Exception:
                pass
            return {"ok": True, "detail": detail}
        except Exception as e:
            return {"ok": False, "detail": str(e)}

    @app.post("/connections/discover")
    def discover_by_connection(body: ConnTestRequest):
        cfg = _resolve(body)
        try:
            source = REGISTRY.create(cfg.conn_type, cfg)
        except ValueError as e:
            raise HTTPException(400, str(e))
        try:
            source.open()
            columns = source.discover_columns(body.source_config)
        except Exception as e:
            logger.exception("discover failed for connection")
            raise HTTPException(502, f"source error: {e}")
        finally:
            try:
                source.close()
            except Exception:
                pass
        return {"columns": columns}
```

- [ ] **Step 4: Update service.py call site**

In `ct_batch/service.py`, change the `build_app` call:

```python
    app = build_app(scheduler, config, connection_client)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_batch && python -m pytest tests/test_api_connection_test.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_batch/api.py ct_batch/service.py ct_batch/tests/test_api_connection_test.py
git commit -m "feat(ct-batch): connection test + discover endpoints"
```

---

## Task 13: CDC service resolves DB2 connection by name (cdc)

**Files:**
- Modify: `ct_csnx/config.py`
- Modify: `ct_csnx/service.py`
- Test: `ct_csnx/tests/test_dsn_resolution.py`

**Interfaces:**
- Consumes: ct-api `/connections/by-name/{name}/resolved`.
- Produces: `config.source_connection` (env `CDC_SOURCE_CONNECTION`), `config.internal_token` (env `CT_INTERNAL_TOKEN`); `resolve_db2_dsn(config) -> str` — returns the DSN from the named connection, or `config.db2_dsn` (env) on absence/failure.

- [ ] **Step 1: Add config fields**

In `ct_csnx/config.py`, add:

```python
    source_connection: str = field(default_factory=lambda: os.getenv("CDC_SOURCE_CONNECTION", ""))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
```

- [ ] **Step 2: Write the failing test**

Create `ct_csnx/tests/test_dsn_resolution.py`:

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import dsn_resolver


class _Cfg:
    ct_api_url = "http://api/api/v1"
    source_connection = ""
    internal_token = "tok"
    db2_dsn = "DATABASE=ENV;HOSTNAME=env;PORT=50000;PROTOCOL=TCPIP;UID=u;PWD=p"


def test_uses_env_when_no_connection_name():
    assert dsn_resolver.resolve_db2_dsn(_Cfg()) == _Cfg.db2_dsn


def test_builds_dsn_from_connection(monkeypatch):
    cfg = _Cfg()
    cfg.source_connection = "db2-default"

    class _Resp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return {"conn_type": "db2",
                    "params": {"host": "h", "port": "50000", "database": "D", "user": "u"},
                    "secrets": {"password": "pw"}}

    monkeypatch.setattr(dsn_resolver.requests, "get", lambda *a, **k: _Resp())
    dsn = dsn_resolver.resolve_db2_dsn(cfg)
    assert "HOSTNAME=h" in dsn and "PWD=pw" in dsn


def test_falls_back_to_env_on_error(monkeypatch):
    cfg = _Cfg()
    cfg.source_connection = "db2-default"
    def boom(*a, **k): raise Exception("down")
    monkeypatch.setattr(dsn_resolver.requests, "get", boom)
    assert dsn_resolver.resolve_db2_dsn(cfg) == _Cfg.db2_dsn
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd ct_csnx && python -m pytest tests/test_dsn_resolution.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'dsn_resolver'`).

- [ ] **Step 4: Write the resolver**

Create `ct_csnx/dsn_resolver.py`:

```python
"""Resolve the DB2 DSN from a named connection in ct-api, with env fallback."""
import logging

import requests

logger = logging.getLogger(__name__)


def _build_dsn(params: dict, secrets: dict) -> str:
    return (
        f"DATABASE={params.get('database','')};HOSTNAME={params.get('host','')};"
        f"PORT={params.get('port','')};PROTOCOL=TCPIP;"
        f"UID={params.get('user','')};PWD={secrets.get('password','')}"
    )


def resolve_db2_dsn(config) -> str:
    if not getattr(config, "source_connection", ""):
        return config.db2_dsn
    url = f"{config.ct_api_url.rstrip('/')}/connections/by-name/{config.source_connection}/resolved"
    try:
        resp = requests.get(url, headers={"X-Internal-Token": config.internal_token}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("conn_type") != "db2":
            logger.warning("Connection %s is not db2; using env DB2_DSN", config.source_connection)
            return config.db2_dsn
        return _build_dsn(data.get("params", {}), data.get("secrets", {}))
    except Exception:
        logger.warning("Could not resolve connection %s; using env DB2_DSN", config.source_connection, exc_info=True)
        return config.db2_dsn
```

- [ ] **Step 5: Use it in the service**

In `ct_csnx/service.py`, in `_connect_db2` replace `self._config.db2_dsn` usage so the DSN is resolved fresh:

```python
    def _connect_db2(self):
        from dsn_resolver import resolve_db2_dsn
        dsn = resolve_db2_dsn(self._config)
        logger.info("Connecting to DB2...")
        self._db2_conn = ibm_db.connect(dsn, "", "")
        ibm_db.exec_immediate(self._db2_conn, "SET CURRENT ISOLATION = UR")
        logger.info("DB2 connected (isolation=UR)")
```

And in `main()`, relax the hard requirement so a named connection is also accepted:

```python
    if not config.db2_dsn and not config.source_connection:
        logger.error("Either DB2_DSN or CDC_SOURCE_CONNECTION is required")
        sys.exit(1)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd ct_csnx && python -m pytest tests/test_dsn_resolution.py -v`
Expected: PASS (3 tests). If `ct_csnx/tests/` doesn't exist, create it with an empty `__init__.py`.

- [ ] **Step 7: Commit**

```bash
git add ct_csnx/config.py ct_csnx/dsn_resolver.py ct_csnx/service.py ct_csnx/tests/
git commit -m "feat(cdc): resolve DB2 DSN from named connection with env fallback"
```

---

## Task 14: UI connection types, spec, API client, hooks (ct_config)

**Files:**
- Create: `ct_config/src/types/connection.ts`
- Create: `ct_config/src/lib/connectionSpec.ts`
- Create: `ct_config/src/api/connections.ts`
- Create: `ct_config/src/hooks/useConnections.ts`

**Interfaces:**
- Produces: TS types `Connection`, `ConnectionCreate`, `ConnectionUpdate`; `CONNECTION_SPEC` (per-type field lists mirroring backend); `connectionsApi` (list/getById/create/update/delete); hooks `useConnections`, `useConnection`, `useCreateConnection`, `useUpdateConnection`, `useDeleteConnection`.

- [ ] **Step 1: Create the types**

Create `ct_config/src/types/connection.ts`:

```typescript
export type ConnType = 'db2' | 'postgres' | 'snowflake' | 'clickhouse';

export interface Connection {
  id: string;
  name: string;
  description?: string | null;
  conn_type: ConnType;
  enabled: boolean;
  params: Record<string, unknown>;
  has_secret: Record<string, boolean>;
  created_at: string;
  updated_at?: string | null;
}

export interface ConnectionCreate {
  name: string;
  description?: string | null;
  conn_type: ConnType;
  enabled?: boolean;
  fields: Record<string, unknown>;
}

export interface ConnectionUpdate {
  name?: string;
  description?: string | null;
  enabled?: boolean;
  fields?: Record<string, unknown>;
}
```

- [ ] **Step 2: Create the field spec**

Create `ct_config/src/lib/connectionSpec.ts`:

```typescript
import type { ConnType } from '../types/connection';

export interface FieldDef {
  name: string;
  label: string;
  secret?: boolean;
  type?: 'text' | 'number' | 'checkbox';
}

// Mirrors ct_api/app/connections_spec.py — keep in sync.
export const CONNECTION_SPEC: Record<ConnType, FieldDef[]> = {
  db2: [
    { name: 'host', label: 'Host' },
    { name: 'port', label: 'Port', type: 'number' },
    { name: 'database', label: 'Database' },
    { name: 'user', label: 'User' },
    { name: 'password', label: 'Password', secret: true },
  ],
  postgres: [
    { name: 'instance', label: 'Cloud SQL Instance' },
    { name: 'db', label: 'Database' },
    { name: 'user', label: 'User' },
    { name: 'password', label: 'Password', secret: true },
  ],
  clickhouse: [
    { name: 'host', label: 'Host' },
    { name: 'port', label: 'Port', type: 'number' },
    { name: 'user', label: 'User' },
    { name: 'database', label: 'Database' },
    { name: 'secure', label: 'Secure (TLS)', type: 'checkbox' },
    { name: 'password', label: 'Password', secret: true },
  ],
  snowflake: [
    { name: 'account', label: 'Account' },
    { name: 'user', label: 'User' },
    { name: 'warehouse', label: 'Warehouse' },
    { name: 'role', label: 'Role' },
    { name: 'database', label: 'Database' },
    { name: 'private_key_path', label: 'Private Key Path (mounted file)' },
    { name: 'passphrase', label: 'Key Passphrase', secret: true },
  ],
};
```

- [ ] **Step 3: Create the API client**

Create `ct_config/src/api/connections.ts`:

```typescript
import { apiClient } from './client';
import type { Connection, ConnectionCreate, ConnectionUpdate } from '../types/connection';

export const connectionsApi = {
  list: () => apiClient.get<Connection[]>('/connections'),
  getById: (id: string) => apiClient.get<Connection>(`/connections/${id}`),
  create: (data: ConnectionCreate) => apiClient.post<Connection>('/connections', data),
  update: (id: string, data: ConnectionUpdate) =>
    apiClient.request
      ? apiClient.post<Connection>(`/connections/${id}`, data) // placeholder guard; real call below
      : apiClient.post<Connection>(`/connections/${id}`, data),
  delete: (id: string) => apiClient.delete(`/connections/${id}`),
};
```

Note: the shared `apiClient` (see `src/api/client.ts`) has no `patch`. Add a `patch` method to it:

In `ct_config/src/api/client.ts`, add to the `apiClient` object:

```typescript
  patch<T>(path: string, body?: unknown): Promise<T> {
    return request<T>('PATCH', path, body);
  },
```

Then simplify `connections.ts` `update` to:

```typescript
  update: (id: string, data: ConnectionUpdate) => apiClient.patch<Connection>(`/connections/${id}`, data),
```

- [ ] **Step 4: Create the hooks**

Create `ct_config/src/hooks/useConnections.ts` (follow `src/hooks/useBatchFeeds.ts` patterns for query keys + invalidation):

```typescript
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { connectionsApi } from '../api/connections';
import type { ConnectionCreate, ConnectionUpdate } from '../types/connection';

const KEY = ['connections'];

export function useConnections() {
  return useQuery({ queryKey: KEY, queryFn: connectionsApi.list });
}
export function useConnection(id: string) {
  return useQuery({ queryKey: [...KEY, id], queryFn: () => connectionsApi.getById(id), enabled: !!id });
}
export function useCreateConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ConnectionCreate) => connectionsApi.create(data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
export function useUpdateConnection(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ConnectionUpdate) => connectionsApi.update(id, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
export function useDeleteConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => connectionsApi.delete(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
```

- [ ] **Step 5: Verify build**

Run: `cd ct_config && npm run build`
Expected: type-check + build succeed (no unused/incorrect types).

- [ ] **Step 6: Commit**

```bash
git add ct_config/src/types/connection.ts ct_config/src/lib/connectionSpec.ts ct_config/src/api/connections.ts ct_config/src/api/client.ts ct_config/src/hooks/useConnections.ts
git commit -m "feat(ct-config): connection types, spec, API client, hooks"
```

---

## Task 15: Connections list page + routing + sidebar (ct_config)

**Files:**
- Create: `ct_config/src/pages/connections/ConnectionListPage.tsx`
- Modify: `ct_config/src/App.tsx`
- Modify: `ct_config/src/components/layout/Sidebar.tsx`

**Interfaces:**
- Consumes: `useConnections`, `useDeleteConnection` (Task 14).
- Produces: route `/connections` (list), and nav entry. List rows link to `/connections/:id`.

- [ ] **Step 1: Create the list page**

Create `ct_config/src/pages/connections/ConnectionListPage.tsx` (follow `pages/batchFeeds/BatchFeedListPage.tsx` for table/layout classes and the "New" button):

```tsx
import { Link } from 'react-router-dom';
import { useConnections, useDeleteConnection } from '../../hooks/useConnections';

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

- [ ] **Step 2: Add routes**

In `ct_config/src/App.tsx`, add imports and routes (Create/Edit pages come in Task 16, but wire all three now):

```tsx
import { ConnectionListPage } from './pages/connections/ConnectionListPage';
import { ConnectionCreatePage } from './pages/connections/ConnectionCreatePage';
import { ConnectionEditPage } from './pages/connections/ConnectionEditPage';
```
```tsx
          <Route path="connections" element={<ConnectionListPage />} />
          <Route path="connections/new" element={<ConnectionCreatePage />} />
          <Route path="connections/:id" element={<ConnectionEditPage />} />
```

- [ ] **Step 3: Add sidebar entry**

In `ct_config/src/components/layout/Sidebar.tsx`, add a nav link to `/connections` labeled "Connections" (match the existing nav item markup, placed near "Batch Feeds").

- [ ] **Step 4: Verify build (expect Task 16 pages missing)**

Because Task 16 creates the Create/Edit pages, defer the build check to Task 16. Commit the list page + routing now.

- [ ] **Step 5: Commit**

```bash
git add ct_config/src/pages/connections/ConnectionListPage.tsx ct_config/src/App.tsx ct_config/src/components/layout/Sidebar.tsx
git commit -m "feat(ct-config): connections list page + routing + nav"
```

---

## Task 16: Connection form (create/edit) with Test button (ct_config)

**Files:**
- Create: `ct_config/src/components/connections/ConnectionForm.tsx`
- Create: `ct_config/src/pages/connections/ConnectionCreatePage.tsx`
- Create: `ct_config/src/pages/connections/ConnectionEditPage.tsx`
- Modify: `ct_config/src/api/batchControl.ts` (add `testConnection`)

**Interfaces:**
- Consumes: `CONNECTION_SPEC` (Task 14), `useCreateConnection`/`useUpdateConnection`/`useConnection` (Task 14).
- Produces: `ConnectionForm` (renders per-type fields, secret masking, Test button); `batchControlApi.testConnection(payload)`.

- [ ] **Step 1: Add the batch-control test call**

In `ct_config/src/api/batchControl.ts`, add to `batchControlApi`:

```typescript
  testConnection: (payload: {
    connection_id?: string;
    conn_type?: string;
    params?: Record<string, unknown>;
    secrets?: Record<string, unknown>;
  }) => request<{ ok: boolean; detail: string }>('POST', '/connections/test', payload),
```

- [ ] **Step 2: Create the form component**

Create `ct_config/src/components/connections/ConnectionForm.tsx`:

```tsx
import { useState } from 'react';
import { CONNECTION_SPEC } from '../../lib/connectionSpec';
import type { Connection, ConnType } from '../../types/connection';
import { batchControlApi } from '../../api/batchControl';

interface Props {
  initial?: Connection;
  onSubmit: (payload: { name: string; description?: string; conn_type: ConnType; enabled: boolean; fields: Record<string, unknown> }) => void;
  submitting?: boolean;
}

const TYPES: ConnType[] = ['db2', 'postgres', 'clickhouse', 'snowflake'];

export function ConnectionForm({ initial, onSubmit, submitting }: Props) {
  const [name, setName] = useState(initial?.name ?? '');
  const [connType, setConnType] = useState<ConnType>(initial?.conn_type ?? 'db2');
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [fields, setFields] = useState<Record<string, unknown>>(() => ({ ...(initial?.params ?? {}) }));
  const [testResult, setTestResult] = useState<{ ok: boolean; detail: string } | null>(null);

  const spec = CONNECTION_SPEC[connType];

  function setField(k: string, v: unknown) {
    setFields((f) => ({ ...f, [k]: v }));
  }

  async function handleTest() {
    setTestResult(null);
    const params: Record<string, unknown> = {};
    const secrets: Record<string, unknown> = {};
    for (const fd of spec) {
      const val = fields[fd.name];
      if (val === undefined || val === '') continue;
      (fd.secret ? secrets : params)[fd.name] = val;
    }
    try {
      const payload = initial ? { connection_id: initial.id } : { conn_type: connType, params, secrets };
      setTestResult(await batchControlApi.testConnection(payload));
    } catch (e) {
      setTestResult({ ok: false, detail: String(e) });
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // strip untouched masked secrets (empty string) so PATCH preserves them
    const out: Record<string, unknown> = {};
    for (const fd of spec) {
      const v = fields[fd.name];
      if (fd.secret && (v === undefined || v === '')) continue;
      if (v !== undefined) out[fd.name] = v;
    }
    onSubmit({ name, conn_type: connType, enabled, fields: out });
  }

  return (
    <form onSubmit={handleSubmit} className="p-6 max-w-xl space-y-4">
      <div>
        <label className="block text-sm font-medium">Name</label>
        <input className="border rounded px-2 py-1 w-full" value={name} onChange={(e) => setName(e.target.value)} required />
      </div>
      <div>
        <label className="block text-sm font-medium">Type</label>
        <select
          className="border rounded px-2 py-1 w-full"
          value={connType}
          disabled={!!initial}
          onChange={(e) => { setConnType(e.target.value as ConnType); setFields({}); }}
        >
          {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
      </div>
      {spec.map((fd) => (
        <div key={fd.name}>
          <label className="block text-sm font-medium">{fd.label}</label>
          {fd.type === 'checkbox' ? (
            <input type="checkbox" checked={!!fields[fd.name]} onChange={(e) => setField(fd.name, e.target.checked)} />
          ) : (
            <input
              className="border rounded px-2 py-1 w-full"
              type={fd.secret ? 'password' : (fd.type === 'number' ? 'number' : 'text')}
              placeholder={fd.secret && initial?.has_secret?.[fd.name] ? '•••• (set — leave blank to keep)' : ''}
              value={(fields[fd.name] as string) ?? ''}
              onChange={(e) => setField(fd.name, e.target.value)}
            />
          )}
        </div>
      ))}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Enabled
      </label>
      <div className="flex items-center gap-3">
        <button type="submit" disabled={submitting} className="px-3 py-2 rounded bg-blue-600 text-white text-sm">Save</button>
        <button type="button" onClick={handleTest} className="px-3 py-2 rounded border text-sm">Test connection</button>
        {testResult && (
          <span className={testResult.ok ? 'text-green-600 text-sm' : 'text-red-600 text-sm'}>
            {testResult.ok ? '✓ ' : '✗ '}{testResult.detail}
          </span>
        )}
      </div>
    </form>
  );
}
```

- [ ] **Step 3: Create the Create page**

Create `ct_config/src/pages/connections/ConnectionCreatePage.tsx`:

```tsx
import { useNavigate } from 'react-router-dom';
import { ConnectionForm } from '../../components/connections/ConnectionForm';
import { useCreateConnection } from '../../hooks/useConnections';

export function ConnectionCreatePage() {
  const navigate = useNavigate();
  const create = useCreateConnection();
  return (
    <ConnectionForm
      submitting={create.isPending}
      onSubmit={(payload) =>
        create.mutate(payload, {
          onSuccess: () => navigate('/connections'),
          onError: (e) => alert(String(e)),
        })
      }
    />
  );
}
```

- [ ] **Step 4: Create the Edit page**

Create `ct_config/src/pages/connections/ConnectionEditPage.tsx`:

```tsx
import { useParams, useNavigate } from 'react-router-dom';
import { ConnectionForm } from '../../components/connections/ConnectionForm';
import { useConnection, useUpdateConnection } from '../../hooks/useConnections';

export function ConnectionEditPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { data: conn, isLoading } = useConnection(id);
  const update = useUpdateConnection(id);
  if (isLoading || !conn) return <div className="p-6">Loading…</div>;
  return (
    <ConnectionForm
      initial={conn}
      submitting={update.isPending}
      onSubmit={(payload) =>
        update.mutate(
          { name: payload.name, enabled: payload.enabled, fields: payload.fields },
          { onSuccess: () => navigate('/connections'), onError: (e) => alert(String(e)) },
        )
      }
    />
  );
}
```

- [ ] **Step 5: Verify build**

Run: `cd ct_config && npm run build`
Expected: succeeds (all routes/pages resolve).

- [ ] **Step 6: Commit**

```bash
git add ct_config/src/components/connections/ConnectionForm.tsx ct_config/src/pages/connections/ConnectionCreatePage.tsx ct_config/src/pages/connections/ConnectionEditPage.tsx ct_config/src/api/batchControl.ts
git commit -m "feat(ct-config): connection create/edit form with Test button"
```

---

## Task 17: Batch feed form uses connection pickers (ct_config)

**Files:**
- Modify: `ct_config/src/components/batchFeeds/BatchFeedForm.tsx`
- Modify: `ct_config/src/types/batchFeed.ts`
- Modify: `ct_config/src/pages/batchFeeds/toPayload.ts`
- Modify: `ct_config/src/api/batchControl.ts` (discover by connection)

**Interfaces:**
- Consumes: `useConnections` (Task 14).
- Produces: feed form source/target selectors replaced by connection dropdowns; payload carries `source_connection_id`/`target_connection_id`; discover uses `discoverColumnsByConnection`.

- [ ] **Step 1: Add fields to the feed type + payload**

In `ct_config/src/types/batchFeed.ts`, add `source_connection_id?: string | null;` and `target_connection_id?: string | null;` to the `BatchFeed`, `BatchFeedCreate`, and `BatchFeedUpdate` interfaces.

In `ct_config/src/pages/batchFeeds/toPayload.ts`, include `source_connection_id` and `target_connection_id` in the produced payload (read from form state).

- [ ] **Step 2: Add discover-by-connection to batchControl**

In `ct_config/src/api/batchControl.ts`, add:

```typescript
  discoverColumnsByConnection: (connectionId: string, sourceConfig: Record<string, unknown>) =>
    request<{ columns: DiscoveredColumn[] }>('POST', '/connections/discover', {
      connection_id: connectionId,
      source_config: sourceConfig,
    }),
```

- [ ] **Step 3: Replace type selectors with connection pickers**

In `ct_config/src/components/batchFeeds/BatchFeedForm.tsx`:
- Import `useConnections`.
- Replace the source-type `<select>` with a connection `<select>` populated from `useConnections()` (any type is a valid source today = db2; show all, since the source registry only knows db2 — filter to `conn_type === 'db2'`).
- Replace the target-type `<select>` with a connection `<select>` filtered to `['postgres','snowflake','clickhouse'].includes(c.conn_type)`.
- Bind selected ids to `source_connection_id` / `target_connection_id` form state.
- Show the chosen connection's `conn_type` as a read-only badge next to each picker.
- Change the introspect/discover button to call `batchControlApi.discoverColumnsByConnection(sourceConnectionId, sourceConfig)` instead of `discoverColumns(sourceType, ...)`.

Concrete picker markup to add (source; mirror for target):

```tsx
const { data: connections = [] } = useConnections();
const sourceConns = connections.filter((c) => c.conn_type === 'db2');
const targetConns = connections.filter((c) => ['postgres', 'snowflake', 'clickhouse'].includes(c.conn_type));
```
```tsx
<label className="block text-sm font-medium">Source connection</label>
<select
  className="border rounded px-2 py-1 w-full"
  value={sourceConnectionId ?? ''}
  onChange={(e) => setSourceConnectionId(e.target.value)}
  required
>
  <option value="" disabled>Select a connection…</option>
  {sourceConns.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
</select>
```

- [ ] **Step 4: Verify build + manual smoke of the form**

Run: `cd ct_config && npm run build`
Expected: build succeeds.

- [ ] **Step 5: Commit**

```bash
git add ct_config/src/components/batchFeeds/BatchFeedForm.tsx ct_config/src/types/batchFeed.ts ct_config/src/pages/batchFeeds/toPayload.ts ct_config/src/api/batchControl.ts
git commit -m "feat(ct-config): batch feed form uses connection pickers"
```

---

## Task 18: Compose, env, and requirements wiring (ops)

**Files:**
- Modify: `docker-compose.yml`
- Modify: `.env.example` (repo root; create if absent)
- Modify: `ct_api/.env.example`, `ct_batch` env docs, `ct_csnx/.env.example`

**Interfaces:**
- Produces: `CT_SECRET_KEY` + `CT_INTERNAL_TOKEN` available to ct-api, ct-batch, cdc-service; `CDC_SOURCE_CONNECTION` optionally set for cdc.

- [ ] **Step 1: Add env to ct-api service**

In `docker-compose.yml` under `ct-api.environment`, add:

```yaml
      CT_SECRET_KEY: ${CT_SECRET_KEY}
      CT_INTERNAL_TOKEN: ${CT_INTERNAL_TOKEN}
```

- [ ] **Step 2: Add env to ct-batch service**

Under `ct-batch.environment`, add:

```yaml
      CT_INTERNAL_TOKEN: ${CT_INTERNAL_TOKEN}
```

- [ ] **Step 3: Add env to cdc-service**

Under `cdc-service.environment`, add:

```yaml
      CT_INTERNAL_TOKEN: ${CT_INTERNAL_TOKEN}
      CDC_SOURCE_CONNECTION: ${CDC_SOURCE_CONNECTION:-}
```

- [ ] **Step 4: Document env vars**

In the repo-root `.env.example` (create if it doesn't exist), add with explanation:

```
# Fernet key for encrypting connection secrets (ct-api only). Generate with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# WARNING: losing this makes stored connection secrets unrecoverable.
CT_SECRET_KEY=
# Shared token gating ct-api's internal /connections/{id}/resolved endpoint.
CT_INTERNAL_TOKEN=
# Optional: name of the DB2 connection the CDC service should use (else DB2_DSN env).
CDC_SOURCE_CONNECTION=
```

- [ ] **Step 5: Verify compose parses**

Run: `docker compose config >/dev/null && echo OK`
Expected: `OK` (no interpolation errors). Set placeholder values in `.env` first if compose complains about unset vars.

- [ ] **Step 6: Commit**

```bash
git add docker-compose.yml .env.example ct_api/.env.example ct_csnx/.env.example
git commit -m "chore: wire CT_SECRET_KEY / CT_INTERNAL_TOKEN / CDC_SOURCE_CONNECTION"
```

---

## Task 19: Full-stack verification

**Files:** none (verification only)

- [ ] **Step 1: Run all backend tests**

Run: `cd ct_api && python -m pytest -q` then `cd ct_batch && python -m pytest -q` then `cd ct_csnx && python -m pytest -q`
Expected: all pass.

- [ ] **Step 2: Generate a key and bring up the stack**

```bash
python -c "from cryptography.fernet import Fernet; print('CT_SECRET_KEY='+Fernet.generate_key().decode())" >> .env
echo "CT_INTERNAL_TOKEN=$(python -c 'import secrets; print(secrets.token_urlsafe(24))')" >> .env
docker compose up -d --build ct-api ct-batch cdc-service ct-config
```

- [ ] **Step 3: Confirm seed ran**

Run: `curl -s http://localhost:8001/api/v1/connections | python -m json.tool`
Expected: `db2-default`, `postgres-default`, `clickhouse-default` present; no `password` values in the JSON; `has_secret.password == true`.

- [ ] **Step 4: Confirm existing feeds were repointed**

Run: `curl -s http://localhost:8001/api/v1/batch-feeds | python -m json.tool`
Expected: each feed has non-null `source_connection_id` and `target_connection_id`.

- [ ] **Step 5: Test a connection through the UI**

Open http://localhost:5173/connections → edit `clickhouse-default` → click **Test connection**.
Expected: green "✓ connected".

- [ ] **Step 6: Run a feed end-to-end**

Trigger a feed run (UI "Run now" or `curl -X POST http://localhost:8001/... ` per the batch control proxy) and confirm rows land in the target and the run row shows `success`.
Expected: feed reads via the DB2 connection and writes via the target connection — no reliance on the old env creds for source/sink.

- [ ] **Step 7: Commit any fixes discovered during verification**

```bash
git add -A && git commit -m "fix: address issues found during named-connections verification"
```

---

## Self-Review

**Spec coverage:**
- Data model (connections table, params/secrets split, feed FKs, derived type mirrors) → Tasks 2, 3, 7. ✓
- Secret handling (Fernet, masking, has_secret) → Tasks 1, 4, 5. ✓
- API surface (CRUD, delete-guard, /resolved token-gated, by-name) → Tasks 5, 6. ✓
- ct-batch consumption (ConnConfig, client, runner) → Tasks 9, 10, 11. ✓
- Test/discover in ct-batch (inline + by id) → Task 12. ✓
- CDC by-name resolution with env fallback → Task 13. ✓
- UI (list, form, Test button, feed pickers) → Tasks 14–17. ✓
- Migration/seed (schema in Alembic, seed on startup, repoint) → Tasks 3, 8. ✓
- compose/env/CT_SECRET_KEY risk → Task 18; verification → Task 19. ✓

**Placeholder scan:** the `connections.ts` `update` in Task 14 Step 3 intentionally shows a wrong-then-corrected form; the step text corrects it to `apiClient.patch(...)` and adds `patch` to the client — resolved inline, no placeholder remains.

**Type consistency:** resolved-connection shape `{conn_type, params, secrets}` is consistent across ct-api `/resolved` (Task 6), `ConnConfig` (Task 9), `ConnectionClient` (Task 10), ct-batch test (Task 12), and cdc resolver (Task 13). `fields` (flat) is the create/update input; `params` + `has_secret` is the response — consistent between schema (Task 4), routes (Task 5), and UI types (Task 14).

**Out-of-scope confirmed not built:** key rotation, RBAC, simulator connections, bootstrap config-DB externalization, Approach B local-decrypt.
