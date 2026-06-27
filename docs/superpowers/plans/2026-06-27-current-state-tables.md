# Current-state Tables + Materialized Views Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** For event types configured as mutable entities, maintain a latest-row-per-entity ClickHouse `<slug>_current` table (ReplacingMergeTree) kept up to date by a Materialized View off `<slug>_raw`, driven by new per-type config managed in the API + UI.

**Architecture:** Add three config columns to `event_types` (API + UI). The existing `ct-writer` orchestrator, when a type has `enable_current_table`, additionally ensures a `_current` table + a Materialized View + a one-time backfill — the per-type write path still only inserts into `_raw`; ClickHouse propagates to `_current`. Additive and backward-compatible with Slice 1.

**Tech Stack:** Python 3.12 (FastAPI/SQLAlchemy async for ct_api, plain services for ct_writer), ClickHouse (`clickhouse-connect`), React 19 + TypeScript + react-hook-form + zod (ct_config), pytest, Docker Compose.

## Global Constraints

- Python 3.12+ modern type hints (`str | None`, `list[dict]`).
- New `event_types` columns: `enable_current_table` (bool, default false), `current_entity_key` (JSON list of field names, default `[]`), `current_version_field` (nullable string).
- Per-service isolation (ct_writer): files at service root, top-level imports, no root `__init__.py`, tests use `sys.path.insert`. Reuse the existing `slug()` in `ct_writer/schema.py`.
- `_current` table: `ENGINE = ReplacingMergeTree(version)`, `ORDER BY (<slug(entity_key_1)>, …)`, columns = the type's non-reserved field columns (same `Nullable(<ch_type>)`) plus `version DateTime64(3)`.
- MV: `CREATE MATERIALIZED VIEW IF NOT EXISTS <db>.<slug>_current_mv TO <db>.<slug>_current AS SELECT <field cols>, <version_expr> AS version FROM <db>.<slug>_raw`. `version_expr` = `slug(version_field)` when set, else `now()`.
- Backfill (one-time, on first `_current` creation): `INSERT INTO <db>.<slug>_current SELECT <field cols>, <version_expr> AS version FROM <db>.<slug>_raw`, where `version_expr` = `slug(version_field)` when set, else `ingested_at`.
- All ClickHouse DDL idempotent (`IF NOT EXISTS`); backfill gated on first creation only.
- No auto-migration when entity key/version changes after creation — log a warning, leave objects in place.
- ClickHouse local target (compose): host `clickhouse`, port `8123`, db `ct_events`, user `ct`/`ct_local_pw`, plain HTTP.
- Alembic is NOT applied to the live Cloud SQL `ct_config`; the `007` migration file is for record, and the columns are applied to the live DB by idempotent direct `ALTER TABLE` (Task 7).

---

## File Structure

**ct_api (config API):**
- `ct_api/alembic/versions/007_add_current_table_config.py` — Create (record-only migration).
- `ct_api/app/models/event_type.py` — Modify (add 3 columns to `EventType`).
- `ct_api/app/schemas/event_type.py` — Modify (add 3 fields to base/update/response).
- `ct_api/app/api/routes/event_types.py` — Modify (`_to_response`, create/update plumbing + validation helper).
- `ct_api/tests/conftest.py` — Modify (create `event_types`/`event_fields` tables in the SQLite fixture).
- `ct_api/tests/test_event_types.py` — Create (API + validation tests).

**ct_writer (consumer):**
- `ct_writer/schema.py` — Modify (current-table/MV/backfill SQL builders + helpers).
- `ct_writer/clickhouse_writer.py` — Modify (`ensure_current`, `_table_exists`).
- `ct_writer/loader.py` — Modify (return full per-type config, not just fields).
- `ct_writer/service.py` — Modify (orchestrator consumes new config + calls `ensure_current`).
- `ct_writer/tests/test_schema.py`, `test_clickhouse_writer.py`, `test_loader.py`, `test_service.py` — Modify (new tests).

**ct_config (UI):**
- `ct_config/src/types/event.ts` — Modify (add 3 fields).
- `ct_config/src/lib/schemas/event.ts` — Modify (zod + cross-field rule).
- `ct_config/src/components/events/EventForm.tsx` — Modify (current-state card).

**Deployment/verification:**
- live `ct_config` DB — direct `ALTER TABLE` (Task 7).
- `docker-compose.yml` — no change (services already wired in Slice 1).

---

## Task 1: ct_api — current-table config columns, schema, validation

**Files:**
- Create: `ct_api/alembic/versions/007_add_current_table_config.py`
- Modify: `ct_api/app/models/event_type.py`
- Modify: `ct_api/app/schemas/event_type.py`
- Modify: `ct_api/app/api/routes/event_types.py`
- Modify: `ct_api/tests/conftest.py:23-25`
- Test: `ct_api/tests/test_event_types.py`

**Interfaces:**
- Produces: `EventType` model with `enable_current_table: bool`, `current_entity_key: list[str]`, `current_version_field: str | None`.
- Produces: `GET/POST/PUT /api/v1/event-types` accept and return those three fields; invalid current-table config → HTTP 422.

- [ ] **Step 1: Write the failing tests**

Create `ct_api/tests/test_event_types.py`:

```python
import pytest


@pytest.mark.asyncio
async def test_create_event_type_defaults_current_disabled(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Shipment Line",
        "description": "",
        "fields": [{"name": "Shipment", "type": "string"}, {"name": "Maint Timestamp", "type": "date"}],
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["enable_current_table"] is False
    assert body["current_entity_key"] == []
    assert body["current_version_field"] is None


@pytest.mark.asyncio
async def test_create_with_current_table_enabled_roundtrips(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Perform a Pick",
        "fields": [{"name": "Assignment", "type": "string"}, {"name": "Pick Qty", "type": "number"}],
        "enable_current_table": True,
        "current_entity_key": ["Assignment"],
        "current_version_field": "Pick Qty",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["enable_current_table"] is True
    assert body["current_entity_key"] == ["Assignment"]
    assert body["current_version_field"] == "Pick Qty"


@pytest.mark.asyncio
async def test_enable_without_entity_key_is_422(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Bad One",
        "fields": [{"name": "A", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": [],
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_entity_key_field_must_exist_is_422(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Bad Two",
        "fields": [{"name": "A", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": ["Nonexistent"],
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_version_field_must_exist_is_422(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Bad Three",
        "fields": [{"name": "A", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": ["A"],
        "current_version_field": "Nope",
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_update_can_enable_current_table(client):
    create = await client.post("/api/v1/event-types", json={
        "name": "Updatable",
        "fields": [{"name": "K", "type": "string"}],
    })
    et_id = create.json()["id"]
    resp = await client.put(f"/api/v1/event-types/{et_id}", json={
        "enable_current_table": True,
        "current_entity_key": ["K"],
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["enable_current_table"] is True
    assert resp.json()["current_entity_key"] == ["K"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_event_types.py -q`
Expected: FAIL — the SQLite fixture has no `event_types` table / fields not present (errors or 422/500), i.e. not green.

- [ ] **Step 3: Add columns to the model**

In `ct_api/app/models/event_type.py`, update the imports and the `EventType` class. Change the first import line and add the three columns after `description`:

```python
from sqlalchemy import String, ForeignKey, Boolean, JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, gen_uuid


class EventType(Base, TimestampMixin):
    __tablename__ = "event_types"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")

    enable_current_table: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # JSON on SQLite (tests), JSONB on Postgres (prod). Python default keeps ORM
    # inserts valid without a server_default (the live column default is set by the
    # direct ALTER in deployment).
    current_entity_key: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )
    current_version_field: Mapped[str | None] = mapped_column(String(100), nullable=True)

    fields: Mapped[list["EventField"]] = relationship(
        back_populates="event_type",
        cascade="all, delete-orphan",
        order_by="EventField.id",
    )
```

(Leave the `EventField` class unchanged.)

- [ ] **Step 4: Add fields to the Pydantic schemas**

In `ct_api/app/schemas/event_type.py`, add the three fields to `EventTypeBase` and `EventTypeUpdate`:

```python
class EventTypeBase(BaseModel):
    name: str
    description: str = ""
    fields: list[EventFieldSchema]
    enable_current_table: bool = False
    current_entity_key: list[str] = []
    current_version_field: str | None = None


class EventTypeUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    fields: list[EventFieldSchema] | None = None
    enable_current_table: bool | None = None
    current_entity_key: list[str] | None = None
    current_version_field: str | None = None
```

(`EventTypeCreate` already inherits `EventTypeBase`; `EventTypeResponse` already inherits it too, so the new fields flow into the response.)

- [ ] **Step 5: Plumb fields + validation through the route**

In `ct_api/app/api/routes/event_types.py`:

Update `_to_response` to include the new fields:

```python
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
```

Add a validation helper near the top (after the `router = ...` line):

```python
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
```

In `create_event_type`, validate then construct with the new attributes:

```python
@router.post("", response_model=EventTypeResponse, status_code=201)
async def create_event_type(data: EventTypeCreate, db: AsyncSession = Depends(get_db)):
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
    return _to_response(et)
```

In `update_event_type`, after loading `et` and applying name/description/fields, compute the effective config and validate, then apply:

```python
    if data.name is not None:
        et.name = data.name
    if data.description is not None:
        et.description = data.description
    if data.fields is not None:
        et.fields.clear()
        et.fields = [EventField(name=f.name, type=f.type) for f in data.fields]

    enable = data.enable_current_table if data.enable_current_table is not None else et.enable_current_table
    entity_key = data.current_entity_key if data.current_entity_key is not None else et.current_entity_key
    version_field = (
        data.current_version_field if data.current_version_field is not None else et.current_version_field
    )
    field_names = {f.name for f in et.fields}
    _validate_current_config(enable, entity_key, version_field, field_names)
    et.enable_current_table = enable
    et.current_entity_key = entity_key
    et.current_version_field = version_field

    await db.commit()
    await db.refresh(et, ["fields"])
    return _to_response(et)
```

- [ ] **Step 6: Make the test fixture create the event_types tables**

In `ct_api/tests/conftest.py`, change the table selection (lines ~23-25) so the SQLite fixture also creates `event_types` and `event_fields`:

```python
    async with engine.begin() as conn:
        wanted = [
            t for name, t in Base.metadata.tables.items()
            if name.startswith("atlas_") or name in ("event_types", "event_fields")
        ]
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=wanted))
```

- [ ] **Step 7: Create the record-only migration**

Create `ct_api/alembic/versions/007_add_current_table_config.py`:

```python
"""Add current-state table config to event_types.

Revision ID: 007
Revises: 006_add_atlas_tables
Create Date: 2026-06-27

NOTE: Alembic is not run against the live Cloud SQL ct_config; this file is for
record/parity. The columns are applied to the live DB by idempotent direct
ALTER TABLE (see the Slice 2 plan, Task 7).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "007"
down_revision = "006_add_atlas_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "event_types",
        sa.Column("enable_current_table", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "event_types",
        sa.Column("current_entity_key", postgresql.JSONB(astext_type=sa.Text()),
                  nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column(
        "event_types",
        sa.Column("current_version_field", sa.String(100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("event_types", "current_version_field")
    op.drop_column("event_types", "current_entity_key")
    op.drop_column("event_types", "enable_current_table")
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_event_types.py -q`
Expected: PASS (6 tests). Also run `python -m pytest tests/ -q` to confirm no regression in the atlas tests.

- [ ] **Step 9: Commit**

```bash
git add ct_api/app/models/event_type.py ct_api/app/schemas/event_type.py ct_api/app/api/routes/event_types.py ct_api/tests/conftest.py ct_api/tests/test_event_types.py ct_api/alembic/versions/007_add_current_table_config.py
git commit -m "feat(ct_api): current-state table config on event types (enable/entity_key/version + validation)"
```

---

## Task 2: ct_writer — current-table / MV / backfill SQL builders

**Files:**
- Modify: `ct_writer/schema.py`
- Test: `ct_writer/tests/test_schema.py`

**Interfaces:**
- Consumes: existing `slug`, `ch_type`, `RESERVED`, `raw_table_name` in `schema.py`.
- Produces:
  - `current_table_name(event_type: str) -> str` → `"<slug>_current"`
  - `current_mv_name(event_type: str) -> str` → `"<slug>_current_mv"`
  - `field_columns(fields: list[dict]) -> list[tuple[str, str]]` → `[(slug_name, ch_type), …]` excluding RESERVED slugs
  - `build_create_current_table_sql(database, event_type, fields, entity_key: list[str]) -> str`
  - `build_current_mv_sql(database, event_type, fields, version_field: str | None) -> str`
  - `build_current_backfill_sql(database, event_type, fields, version_field: str | None) -> str`

- [ ] **Step 1: Write the failing tests**

Append to `ct_writer/tests/test_schema.py` (add the new names to the existing `from schema import (...)` line):

```python
from schema import (
    current_table_name, current_mv_name, field_columns,
    build_create_current_table_sql, build_current_mv_sql, build_current_backfill_sql,
)

CUR_FIELDS = [
    {"name": "Company", "type": "string"},
    {"name": "Pick Qty", "type": "number"},
    {"name": "Maint Timestamp", "type": "date"},
]


def test_current_table_and_mv_names():
    assert current_table_name("Perform a Pick") == "perform_a_pick_current"
    assert current_mv_name("Perform a Pick") == "perform_a_pick_current_mv"


def test_field_columns_slugs_and_excludes_reserved():
    cols = field_columns([{"name": "Company", "type": "string"}, {"name": "Timestamp", "type": "date"}])
    # "Timestamp" slugs to reserved 'timestamp' -> excluded
    assert cols == [("company", "String")]


def test_build_create_current_table_sql():
    sql = build_create_current_table_sql("ct_events", "Perform a Pick", CUR_FIELDS, ["Company", "Pick Qty"])
    assert "CREATE TABLE IF NOT EXISTS ct_events.perform_a_pick_current" in sql
    assert "company Nullable(String)" in sql
    assert "pick_qty Nullable(Float64)" in sql
    assert "maint_timestamp Nullable(DateTime64(3))" in sql
    assert "version DateTime64(3)" in sql
    assert "ENGINE = ReplacingMergeTree(version)" in sql
    assert "ORDER BY (company, pick_qty)" in sql


def test_build_current_mv_sql_with_version_field():
    sql = build_current_mv_sql("ct_events", "Perform a Pick", CUR_FIELDS, "Maint Timestamp")
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_events.perform_a_pick_current_mv" in sql
    assert "TO ct_events.perform_a_pick_current" in sql
    assert "FROM ct_events.perform_a_pick_raw" in sql
    assert "maint_timestamp AS version" in sql
    assert "company, pick_qty, maint_timestamp" in sql


def test_build_current_mv_sql_without_version_field_uses_now():
    sql = build_current_mv_sql("ct_events", "Perform a Pick", CUR_FIELDS, None)
    assert "now() AS version" in sql


def test_build_current_backfill_sql():
    with_field = build_current_backfill_sql("ct_events", "Perform a Pick", CUR_FIELDS, "Maint Timestamp")
    assert with_field.startswith("INSERT INTO ct_events.perform_a_pick_current")
    assert "maint_timestamp AS version" in with_field
    assert "FROM ct_events.perform_a_pick_raw" in with_field
    no_field = build_current_backfill_sql("ct_events", "Perform a Pick", CUR_FIELDS, None)
    assert "ingested_at AS version" in no_field
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_writer && python -m pytest tests/test_schema.py -q`
Expected: FAIL — `ImportError: cannot import name 'current_table_name'`.

- [ ] **Step 3: Implement the builders**

Append to `ct_writer/schema.py`:

```python
def field_columns(fields: list[dict]) -> list[tuple[str, str]]:
    """(slugged_name, ch_type) for each non-reserved field, in order."""
    out: list[tuple[str, str]] = []
    for f in fields:
        s = slug(f["name"])
        if s in RESERVED:
            continue
        out.append((s, ch_type(f["type"])))
    return out


def current_table_name(event_type: str) -> str:
    return f"{slug(event_type)}_current"


def current_mv_name(event_type: str) -> str:
    return f"{slug(event_type)}_current_mv"


def _version_expr(version_field: str | None, default_expr: str) -> str:
    return slug(version_field) if version_field else default_expr


def build_create_current_table_sql(database: str, event_type: str, fields: list[dict],
                                   entity_key: list[str]) -> str:
    table = current_table_name(event_type)
    cols = [f"{name} Nullable({typ})" for name, typ in field_columns(fields)]
    cols.append("version DateTime64(3)")
    cols_sql = ",\n    ".join(cols)
    order = ", ".join(slug(k) for k in entity_key)
    return (
        f"CREATE TABLE IF NOT EXISTS {database}.{table} (\n    {cols_sql}\n)\n"
        f"ENGINE = ReplacingMergeTree(version)\n"
        f"ORDER BY ({order})"
    )


def build_current_mv_sql(database: str, event_type: str, fields: list[dict],
                         version_field: str | None) -> str:
    mv = current_mv_name(event_type)
    target = current_table_name(event_type)
    raw = raw_table_name(event_type)
    names = ", ".join(name for name, _ in field_columns(fields))
    version = _version_expr(version_field, "now()")
    return (
        f"CREATE MATERIALIZED VIEW IF NOT EXISTS {database}.{mv}\n"
        f"TO {database}.{target} AS\n"
        f"SELECT {names}, {version} AS version\n"
        f"FROM {database}.{raw}"
    )


def build_current_backfill_sql(database: str, event_type: str, fields: list[dict],
                               version_field: str | None) -> str:
    target = current_table_name(event_type)
    raw = raw_table_name(event_type)
    names = ", ".join(name for name, _ in field_columns(fields))
    version = _version_expr(version_field, "ingested_at")
    return (
        f"INSERT INTO {database}.{target}\n"
        f"SELECT {names}, {version} AS version\n"
        f"FROM {database}.{raw}"
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_writer && python -m pytest tests/test_schema.py -q`
Expected: PASS (existing schema tests + 6 new).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/schema.py ct_writer/tests/test_schema.py
git commit -m "feat(ct_writer): SQL builders for current-state table, MV, and backfill"
```

---

## Task 3: ct_writer — ClickHouseWriter.ensure_current

**Files:**
- Modify: `ct_writer/clickhouse_writer.py`
- Test: `ct_writer/tests/test_clickhouse_writer.py`

**Interfaces:**
- Consumes: Task 2 builders + `current_table_name`.
- Produces: `ClickHouseWriter.ensure_current(event_type, fields, entity_key: list[str], version_field: str | None) -> None` — creates `_current` + MV (idempotent); runs backfill only when `_current` did not already exist; skips entirely (with a warning) when `entity_key` is empty. Adds `_table_exists(table) -> bool`.

- [ ] **Step 1: Write the failing tests**

Append to `ct_writer/tests/test_clickhouse_writer.py`. Extend the existing `_FakeClient` so `query` can answer the table-existence probe (it already keys on `parameters["t"]`); add a `_FakeClientCur` that tracks whether a `_current` table "exists":

```python
CUR_FIELDS = [{"name": "Company", "type": "string"}, {"name": "Pick Qty", "type": "number"}]


def test_ensure_current_creates_table_and_mv_and_backfills_when_new():
    # _current does not exist yet -> backfill should run
    client = _FakeClient(existing_columns={})  # query() returns [] for any table
    w = _make_writer(client)
    w.ensure_current("Perform a Pick", CUR_FIELDS, ["Company"], "Pick Qty")
    joined = "\n".join(client.commands)
    assert "CREATE TABLE IF NOT EXISTS ct_events.perform_a_pick_current" in joined
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_events.perform_a_pick_current_mv" in joined
    assert "INSERT INTO ct_events.perform_a_pick_current" in joined  # backfill ran


def test_ensure_current_skips_backfill_when_table_exists():
    # report perform_a_pick_current as already present
    client = _FakeClient(existing_columns={"perform_a_pick_current": ["company"]})
    w = _make_writer(client)
    w.ensure_current("Perform a Pick", CUR_FIELDS, ["Company"], None)
    joined = "\n".join(client.commands)
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS" in joined
    assert "INSERT INTO ct_events.perform_a_pick_current" not in joined  # no backfill


def test_ensure_current_empty_entity_key_is_noop():
    client = _FakeClient(existing_columns={})
    w = _make_writer(client)
    w.ensure_current("Perform a Pick", CUR_FIELDS, [], None)
    assert client.commands == []
```

> Note: the existing `_FakeClient.query` returns rows of `[name]` from `existing_columns[table]`. For `_table_exists` to work against the same fake, implement `_table_exists` by querying `system.tables` filtered on the table name and checking for any returned row — the fake returns a non-empty list exactly when `existing_columns` has that table key. Confirm the existing `_FakeClient.query` uses `parameters["t"]` as the table key (it does); `_table_exists` must pass `parameters={"db":..., "t": <current_table_name>}`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_writer && python -m pytest tests/test_clickhouse_writer.py -q`
Expected: FAIL — `AttributeError: 'ClickHouseWriter' object has no attribute 'ensure_current'`.

- [ ] **Step 3: Implement ensure_current**

In `ct_writer/clickhouse_writer.py`, extend the imports from `schema` and add the methods. Update the import block:

```python
from schema import (
    build_alter_add_column_sql,
    build_create_current_table_sql,
    build_create_table_sql,
    build_current_backfill_sql,
    build_current_mv_sql,
    current_table_name,
    event_to_row,
    raw_table_name,
    slug,
)
```

Add these methods to `ClickHouseWriter` (after `ensure_table`):

```python
    def _table_exists(self, table: str) -> bool:
        result = self._client.query(
            "SELECT name FROM system.tables WHERE database = %(db)s AND name = %(t)s",
            parameters={"db": self._database, "t": table},
        )
        return len(result.result_rows) > 0

    def ensure_current(self, event_type: str, fields: list[dict],
                       entity_key: list[str], version_field: str | None) -> None:
        if not entity_key:
            logger.warning("Skipping current table for '%s': empty entity key", event_type)
            return
        table = current_table_name(event_type)
        newly = not self._table_exists(table)
        self._client.command(
            build_create_current_table_sql(self._database, event_type, fields, entity_key)
        )
        self._client.command(
            build_current_mv_sql(self._database, event_type, fields, version_field)
        )
        if newly:
            self._client.command(
                build_current_backfill_sql(self._database, event_type, fields, version_field)
            )
            logger.info("Backfilled current table for '%s'", event_type)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_writer && python -m pytest tests/test_clickhouse_writer.py -q`
Expected: PASS (existing writer tests + 3 new).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/clickhouse_writer.py ct_writer/tests/test_clickhouse_writer.py
git commit -m "feat(ct_writer): ensure_current creates current table + MV + one-time backfill"
```

---

## Task 4: ct_writer — loader returns full per-type config

**Files:**
- Modify: `ct_writer/loader.py`
- Test: `ct_writer/tests/test_loader.py`

**Interfaces:**
- Produces: `parse_event_types(data) -> dict[str, dict]` where each value is
  `{"fields": list[dict], "enable_current_table": bool, "current_entity_key": list[str], "current_version_field": str | None}`.
- `EventTypeLoader.fetch()`/`snapshot()` return that same shape.

- [ ] **Step 1: Update the tests**

In `ct_writer/tests/test_loader.py`, update `SAMPLE` to include the new fields on one type, and update assertions to the new shape:

```python
SAMPLE = [
    {"id": "1", "name": "task_completed", "description": "",
     "fields": [{"name": "task_id", "type": "number"}],
     "enable_current_table": True, "current_entity_key": ["task_id"], "current_version_field": None},
    {"id": "2", "name": "item_movement", "description": "", "fields": []},
]


def test_parse_event_types_indexes_by_name():
    out = parse_event_types(SAMPLE)
    assert set(out.keys()) == {"task_completed", "item_movement"}
    assert out["task_completed"]["fields"] == [{"name": "task_id", "type": "number"}]
    assert out["task_completed"]["enable_current_table"] is True
    assert out["task_completed"]["current_entity_key"] == ["task_id"]
    assert out["task_completed"]["current_version_field"] is None
    # defaults applied when absent
    assert out["item_movement"]["fields"] == []
    assert out["item_movement"]["enable_current_table"] is False
    assert out["item_movement"]["current_entity_key"] == []
    assert out["item_movement"]["current_version_field"] is None
```

In the two tests that assert snapshot keys after refresh (`test_refresh_then_snapshot_returns_loaded_types`, `test_refresh_swallows_errors_and_keeps_last_snapshot`), the `set(...snapshot().keys())` assertions stay valid (keys unchanged) — leave them. The `test_fetch_calls_event_types_endpoint_and_parses` assertion `"task_completed" in out` stays valid.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_writer && python -m pytest tests/test_loader.py -q`
Expected: FAIL — `parse_event_types` returns `{name: fields_list}`, so `out["task_completed"]["fields"]` raises `TypeError`/`KeyError`.

- [ ] **Step 3: Update parse_event_types**

In `ct_writer/loader.py`, replace `parse_event_types` and the type hints:

```python
def parse_event_types(data: list[dict]) -> dict[str, dict]:
    """Index the /event-types response by name -> per-type config."""
    out: dict[str, dict] = {}
    for et in data:
        out[et["name"]] = {
            "fields": et.get("fields", []),
            "enable_current_table": et.get("enable_current_table", False),
            "current_entity_key": et.get("current_entity_key", []),
            "current_version_field": et.get("current_version_field"),
        }
    return out
```

Update the `_types` annotations from `dict[str, list[dict]]` to `dict[str, dict]` in `__init__`, `fetch`, and `snapshot` signatures.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_writer && python -m pytest tests/test_loader.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add ct_writer/loader.py ct_writer/tests/test_loader.py
git commit -m "feat(ct_writer): loader returns full per-type config (fields + current-table settings)"
```

---

## Task 5: ct_writer — orchestrator wires ensure_current

**Files:**
- Modify: `ct_writer/service.py`
- Test: `ct_writer/tests/test_service.py`

**Interfaces:**
- Consumes: loader snapshot of shape `{name: {"fields", "enable_current_table", "current_entity_key", "current_version_field"}}` (Task 4); `ClickHouseWriter.ensure_table` + `ensure_current` (Task 3).
- `Orchestrator.reconcile()` reads `cfg["fields"]`, calls `ensure_table`, and when `cfg["enable_current_table"]` calls `ensure_current(event_type, fields, cfg["current_entity_key"], cfg["current_version_field"])`, then ensures the group and starts the worker.

- [ ] **Step 1: Update the tests**

In `ct_writer/tests/test_service.py`: the `_FakeWriter` must gain an `ensure_current` recorder, the `_FakeLoader` snapshots must use the new config-dict shape, and add tests that `ensure_current` is called only when enabled. Update `_FakeWriter` and the snapshot helpers:

```python
class _FakeWriter:
    def __init__(self):
        self.ensured = []
        self.ensured_current = []

    def ensure_table(self, event_type, fields):
        self.ensured.append((event_type, list(fields)))

    def ensure_current(self, event_type, fields, entity_key, version_field):
        self.ensured_current.append((event_type, list(entity_key), version_field))
```

Replace the snapshot dicts used by `_orch(...)` so values are config dicts. Add a helper to build a config value:

```python
def _cfg(fields, enable=False, key=None, version=None):
    return {"fields": fields, "enable_current_table": enable,
            "current_entity_key": key or [], "current_version_field": version}
```

Update existing reconcile tests to wrap field lists with `_cfg(...)` (e.g. `{"task_completed": _cfg([{"name": "task_id", "type": "number"}]), "item_movement": _cfg([])}`), and add:

```python
def test_reconcile_calls_ensure_current_only_when_enabled():
    snap = {
        "Perform a Pick": _cfg([{"name": "Assignment", "type": "string"}], enable=True, key=["Assignment"], version=None),
        "item_movement": _cfg([], enable=False),
    }
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    assert [e[0] for e in writer.ensured_current] == ["Perform a Pick"]
    assert writer.ensured_current[0] == ("Perform a Pick", ["Assignment"], None)
    # disabled type: ensure_table yes, ensure_current no
    assert ("item_movement" in [e[0] for e in writer.ensured])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_writer && python -m pytest tests/test_service.py -q`
Expected: FAIL — `reconcile` iterates `cfg` as if it were a fields list / does not call `ensure_current`.

- [ ] **Step 3: Update reconcile**

In `ct_writer/service.py`, replace the body of `Orchestrator.reconcile`:

```python
    def reconcile(self) -> list[str]:
        self._loader.refresh()
        snapshot = self._loader.snapshot()
        newly: list[str] = []
        for event_type, cfg in snapshot.items():
            if event_type in self._started:
                continue
            fields = cfg["fields"]
            stream = f"{self._config.routed_stream_prefix}{slug(event_type)}"
            try:
                self._writer.ensure_table(event_type, fields)
                if cfg.get("enable_current_table"):
                    self._writer.ensure_current(
                        event_type, fields,
                        cfg.get("current_entity_key", []),
                        cfg.get("current_version_field"),
                    )
                ensure_group(self._redis, stream, self._config.consumer_group)
                self._start_worker(event_type, fields)
                self._started.add(event_type)
                newly.append(event_type)
                logger.info("Started worker for event type '%s'", event_type)
            except Exception:
                logger.exception("Failed to start worker for '%s'; will retry", event_type)
        return newly
```

(The worker still receives `fields` only; `run_worker` is unchanged.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_writer && python -m pytest tests/ -q`
Expected: PASS (entire ct_writer suite — schema, buffer, clickhouse_writer, loader, service).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/service.py ct_writer/tests/test_service.py
git commit -m "feat(ct_writer): orchestrator ensures current table+MV for enabled types"
```

---

## Task 6: ct_config — EventForm current-state controls

**Files:**
- Modify: `ct_config/src/types/event.ts`
- Modify: `ct_config/src/lib/schemas/event.ts`
- Modify: `ct_config/src/components/events/EventForm.tsx`

**Interfaces:** the form submits `EventTypeFormValues` (snake_case, matching the API) including `enable_current_table`, `current_entity_key`, `current_version_field`. No automated test framework exists for `ct_config` — verification is manual (Step 4) plus the typecheck/build.

- [ ] **Step 1: Add the fields to the TypeScript types**

In `ct_config/src/types/event.ts`, add the three fields to `EventType`, `EventTypeCreate`, and `EventTypeUpdate`:

```typescript
export interface EventType {
  id: string;
  name: string;
  description: string;
  fields: EventField[];
  enable_current_table: boolean;
  current_entity_key: string[];
  current_version_field: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface EventTypeCreate {
  name: string;
  description?: string;
  fields: EventField[];
  enable_current_table?: boolean;
  current_entity_key?: string[];
  current_version_field?: string | null;
}

export interface EventTypeUpdate {
  name?: string;
  description?: string;
  fields?: EventField[];
  enable_current_table?: boolean;
  current_entity_key?: string[];
  current_version_field?: string | null;
}
```

- [ ] **Step 2: Extend the zod schema with the cross-field rule**

Replace `ct_config/src/lib/schemas/event.ts` with:

```typescript
import { z } from 'zod';

export const eventFieldSchema = z.object({
  name: z.string().min(1, 'Field name is required'),
  type: z.enum(['string', 'number', 'boolean', 'date']),
});

export const eventTypeSchema = z
  .object({
    name: z.string().min(1, 'Name is required').max(100),
    description: z.string().max(500).optional().default(''),
    fields: z.array(eventFieldSchema).min(1, 'At least one field is required'),
    enable_current_table: z.boolean().optional().default(false),
    current_entity_key: z.array(z.string()).optional().default([]),
    current_version_field: z.string().nullable().optional().default(null),
  })
  .superRefine((val, ctx) => {
    if (!val.enable_current_table) return;
    const fieldNames = new Set(val.fields.map((f) => f.name));
    if (val.current_entity_key.length === 0) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['current_entity_key'],
        message: 'Select at least one entity-key field when the current-state table is enabled' });
    }
    for (const k of val.current_entity_key) {
      if (!fieldNames.has(k)) {
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['current_entity_key'],
          message: `Entity-key field "${k}" is not a field of this event type` });
      }
    }
    if (val.current_version_field && !fieldNames.has(val.current_version_field)) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['current_version_field'],
        message: `Version field "${val.current_version_field}" is not a field of this event type` });
    }
  });

export type EventTypeFormValues = z.infer<typeof eventTypeSchema>;
```

- [ ] **Step 3: Add the "Current-state table" card to EventForm**

In `ct_config/src/components/events/EventForm.tsx`:

(a) Pull `watch` and `setValue` from `useForm` and seed defaults from `defaultValues`. Change the `useForm` call:

```typescript
  const { register, control, handleSubmit, watch, setValue, formState: { errors } } = useForm<EventTypeFormValues>({
    resolver: zodResolver(eventTypeSchema),
    defaultValues: defaultValues
      ? {
          name: defaultValues.name,
          description: defaultValues.description,
          fields: defaultValues.fields,
          enable_current_table: defaultValues.enable_current_table ?? false,
          current_entity_key: defaultValues.current_entity_key ?? [],
          current_version_field: defaultValues.current_version_field ?? null,
        }
      : {
          name: '', description: '', fields: [{ name: '', type: 'string' }],
          enable_current_table: false, current_entity_key: [], current_version_field: null,
        },
  });

  const watchedFields = watch('fields');
  const enableCurrent = watch('enable_current_table');
  const entityKey = watch('current_entity_key') ?? [];
  const fieldNameOptions = (watchedFields ?? [])
    .map((f) => f?.name)
    .filter((n): n is string => !!n && n.trim().length > 0);
```

(b) Insert this card between the Fields card and the Submit block (i.e. right before the `{/* Submit */}` comment):

```tsx
      {/* Current-state table */}
      <div
        style={{
          background: 'var(--c-bg-card)', borderRadius: 12, border: '1px solid var(--c-border)',
          padding: 24, marginTop: 16,
        }}
      >
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 16, fontWeight: 600, color: 'var(--c-text)' }}>
          <input type="checkbox" {...register('enable_current_table')} />
          Maintain a current-state table
        </label>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', marginTop: 8 }}>
          When enabled, a latest-row-per-entity ClickHouse table is kept up to date from this event's raw log.
        </p>

        {enableCurrent && (
          <div style={{ marginTop: 16, display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--c-text-label)', marginBottom: 8 }}>
                Entity key (one or more fields)
              </div>
              {fieldNameOptions.length === 0 && (
                <p style={{ fontSize: 12, color: 'var(--c-text-muted)' }}>Add named fields above first.</p>
              )}
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                {fieldNameOptions.map((name) => (
                  <label key={name} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
                    <input
                      type="checkbox"
                      checked={entityKey.includes(name)}
                      onChange={(e) => {
                        const next = e.target.checked
                          ? [...entityKey, name]
                          : entityKey.filter((k) => k !== name);
                        setValue('current_entity_key', next, { shouldValidate: true });
                      }}
                    />
                    {name}
                  </label>
                ))}
              </div>
              {errors.current_entity_key && (
                <p style={{ marginTop: 6, fontSize: 12, color: '#ef4444' }}>{errors.current_entity_key.message}</p>
              )}
            </div>

            <div style={{ maxWidth: 280 }}>
              <Select
                label="Version field (optional)"
                error={errors.current_version_field?.message}
                {...register('current_version_field')}
                options={[
                  { value: '', label: 'Ingestion time (default)' },
                  ...fieldNameOptions.map((n) => ({ value: n, label: n })),
                ]}
              />
            </div>
          </div>
        )}
      </div>
```

(c) The `Select` for the version field yields `''` for the default; the API treats empty string as "no version field". To keep the payload clean, normalize in the submit handler — wrap `onSubmit` so an empty `current_version_field` becomes `null`:

In the `<form onSubmit={handleSubmit(onSubmit)}>` line, change to a normalizing wrapper:

```tsx
      onSubmit={handleSubmit((data) =>
        onSubmit({
          ...data,
          current_version_field: data.current_version_field ? data.current_version_field : null,
          current_entity_key: data.enable_current_table ? data.current_entity_key : [],
        })
      )}
```

- [ ] **Step 4: Typecheck/build and verify manually**

Run: `cd ct_config && npm run build`
Expected: build succeeds (TypeScript compiles).

Manual check (after Task 7 brings the stack up, or against a running ct-api): open the Config UI event-type create/edit page, toggle "Maintain a current-state table", confirm the entity-key checkboxes list the type's fields, selecting none and saving shows the validation error, and a valid selection saves and reloads with the choices intact.

- [ ] **Step 5: Commit**

```bash
git add ct_config/src/types/event.ts ct_config/src/lib/schemas/event.ts ct_config/src/components/events/EventForm.tsx
git commit -m "feat(ct_config): EventForm controls for current-state table (enable/entity-key/version)"
```

---

## Task 7: Apply DB columns + end-to-end verification

**Files:**
- Live `ct_config` database (direct DDL).
- No source changes (verification + deployment).

**Interfaces:** none.

- [ ] **Step 1: Apply the columns to the live ct_config via the Cloud SQL proxy**

Start the proxy if not already running, then apply idempotent DDL. Use the credentials/instance from `CLAUDE.md` (`csnx-test:us-central1:prodbox`, db `ct_config`, user `csnx`):

```bash
# Terminal A (leave running):
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555

# Terminal B:
psql "host=127.0.0.1 port=5555 dbname=ct_config user=csnx" -c "
ALTER TABLE event_types ADD COLUMN IF NOT EXISTS enable_current_table boolean NOT NULL DEFAULT false;
ALTER TABLE event_types ADD COLUMN IF NOT EXISTS current_entity_key jsonb NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE event_types ADD COLUMN IF NOT EXISTS current_version_field varchar;
"
```
Expected: three `ALTER TABLE` results (or no-ops if already present). Verify:
```bash
psql "host=127.0.0.1 port=5555 dbname=ct_config user=csnx" -c "\d event_types" | grep -E "enable_current_table|current_entity_key|current_version_field"
```
Expected: the three columns listed.

- [ ] **Step 2: Rebuild ct-api and ct-writer**

```bash
docker compose up -d --build ct-api ct-writer
docker compose ps ct-api ct-writer
```
Expected: both `Up` (ct-api healthy). Confirm ct-api serves the new fields:
```bash
curl -s http://127.0.0.1:8001/api/v1/event-types | python -c "import sys,json; d=json.load(sys.stdin); print(d[0].get('enable_current_table'), d[0].get('current_entity_key'))"
```
Expected: prints `False []` (defaults) without error.

- [ ] **Step 3: Enable a current-state table on one real type**

Pick `Perform a Pick` (composite-ish; use `Assignment` as the entity key, no version field). Fetch its id and PUT the config:

```bash
ETID=$(curl -s http://127.0.0.1:8001/api/v1/event-types | python -c "import sys,json;print(next(e['id'] for e in json.load(sys.stdin) if e['name']=='Perform a Pick'))")
curl -s -X PUT "http://127.0.0.1:8001/api/v1/event-types/$ETID" -H 'Content-Type: application/json' \
  -d '{"enable_current_table": true, "current_entity_key": ["Assignment"], "current_version_field": null}' \
  -o /dev/null -w "%{http_code}\n"
```
Expected: `200`.

- [ ] **Step 4: Trigger a reconcile and verify the current table + MV exist**

The writer reconciles every `REFRESH_INTERVAL_S` (30s) — wait, or restart it to reconcile now:
```bash
docker compose restart ct-writer
sleep 8
docker compose logs --tail=20 ct-writer | grep -iE "Backfilled|error|exception" || echo "(no backfill/error lines)"
B="http://127.0.0.1:8123/?user=ct&password=ct_local_pw"
curl -s "$B" --data-binary "SELECT name FROM system.tables WHERE database='ct_events' AND name IN ('perform_a_pick_current','perform_a_pick_current_mv') ORDER BY name FORMAT TSV"
```
Expected: both `perform_a_pick_current` and `perform_a_pick_current_mv` listed.

- [ ] **Step 5: Verify live MV propagation + latest-wins**

Publish two events for the same entity (same `Assignment`) with different payloads; the current table should hold exactly one row (the latest) under `FINAL`:

```bash
docker compose exec -T redis redis-cli XADD ct.events '*' data '{"event_id":"cur-1","event_type":"Perform a Pick","timestamp":"2026-06-27 12:00:00","source":"s","data":{"Assignment":"A1","Pick Qty":1}}'
docker compose exec -T redis redis-cli XADD ct.events '*' data '{"event_id":"cur-2","event_type":"Perform a Pick","timestamp":"2026-06-27 12:05:00","source":"s","data":{"Assignment":"A1","Pick Qty":7}}'
sleep 12
B="http://127.0.0.1:8123/?user=ct&password=ct_local_pw"
curl -s "$B" --data-binary "SELECT assignment, pick_qty FROM ct_events.perform_a_pick_current FINAL WHERE assignment='A1' FORMAT TSV"
```
Expected: exactly one row `A1   7` (latest by version; `now()` at MV time for cur-2 > cur-1). Both rows remain in `perform_a_pick_raw`:
```bash
curl -s "$B" --data-binary "SELECT count() FROM ct_events.perform_a_pick_raw WHERE assignment='A1'"
```
Expected: `2`.

- [ ] **Step 6: Commit (no code; verification only)**

No commit needed for this task unless the verification surfaced a fix. If a fix was required, commit it with a descriptive message and re-run the affected unit suite.

---

## Self-Review

**Spec coverage** (spec §-by-§ → task):
- §3a config columns + migration-vs-direct-ALTER reality → Task 1 (columns/model/schema, `007` file) + Task 7 (live ALTER).
- §3b API + validation → Task 1 (`_to_response`, create/update, `_validate_current_config`, tests).
- §3c UI controls + zod rule → Task 6.
- §4 `_current` table + MV + backfill SQL, version semantics → Task 2 (builders) + Task 3 (ensure_current + first-creation backfill).
- §5 ct-writer ensure step wiring, worker write path unchanged, config-change-no-auto-migrate → Task 5 (reconcile calls ensure_current; run_worker untouched). The "no auto-migration" behavior is satisfied implicitly because `ensure_current` uses `CREATE … IF NOT EXISTS` and only backfills on first creation — it never drops/recreates; documented in the spec.
- §6 error handling (ensure failures logged + retried; empty-key defensive skip; idempotent DDL) → Task 3 (empty-key warning, IF NOT EXISTS) + Task 5 (per-type try/except already wraps ensure calls).
- §7 testing → Tasks 1–5 unit tests; Task 6 build + manual; Task 7 e2e.

**Placeholder scan:** No TBD/TODO; every code step has complete code; every test step has full assertions.

**Type consistency:** `ensure_current(event_type, fields, entity_key, version_field)` is defined in Task 3 and called with the same argument order in Task 5. Loader's config-dict keys (`fields`, `enable_current_table`, `current_entity_key`, `current_version_field`) defined in Task 4 match exactly what Task 5's reconcile reads. The builder names (`build_create_current_table_sql`, `build_current_mv_sql`, `build_current_backfill_sql`, `current_table_name`, `field_columns`) defined in Task 2 match their imports/calls in Task 3. API field names (`enable_current_table`, `current_entity_key`, `current_version_field`) are identical across Task 1 (model/schema/route), Task 4 (loader reads them from the API JSON), and Task 6 (UI form keys + payload).

**Note on `run_worker`:** unchanged — the current table is maintained entirely by the ClickHouse MV, so the per-type worker still only inserts into `_raw`. This is intentional and verified end-to-end in Task 7.
