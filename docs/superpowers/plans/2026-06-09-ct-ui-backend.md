# ct_ui Backend API Implementation Plan (Plan 1 of 6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the Atlas Ops backend to the existing `ct_api` FastAPI service — boards/cards CRUD with persisted layout, alerts with per-user read-state, user prefs, a card library, and a stub AI-assistant endpoint that honors the production UX contract — all backed by seeded data ported from the design prototype.

**Architecture:** New SQLAlchemy models + Pydantic schemas + routers inside the existing `ct_api/app`, registered under the existing `/api/v1` prefix and persisted to the `ct_config` Cloud SQL database. A single server-side seed module (`app/atlas/seed.py`) is the source of truth for card payloads, the library, alerts, and the initial boards — shared by both `POST /boards/{id}/cards` and `/assistant/message`. The assistant endpoint resolves intent deterministically for now and returns the exact envelope a future LLM layer will return.

**Tech Stack:** Python 3.12, FastAPI, async SQLAlchemy 2.0 + asyncpg (Cloud SQL connector), Pydantic v2, Alembic. Tests: pytest + pytest-asyncio + httpx (ASGITransport) against in-memory SQLite (aiosqlite).

**Spec:** `docs/superpowers/specs/2026-06-09-ct-ui-atlas-ops-design.md` (§4 backend data model & API).

> **Pre-existing Alembic caveat (not introduced by this work):** the repo's two `004_*` migrations both declare `revision = "004"`, so `alembic upgrade head` already errors (`RevisionError`) independent of this feature. This project does not drive schema via Alembic in practice — `app/main.py`'s lifespan runs `Base.metadata.create_all` on startup, which auto-creates the new `atlas_*` tables (they're registered on `Base.metadata`). The `006_add_atlas_tables` migration is included for parity/documentation and correctly chains off `005`; it becomes usable once someone resolves the legacy duplicate-`004` collision (renumber one `004` and repoint `005.down_revision`). Tracked as a separate cleanup, out of scope for this plan.

---

## File Structure

**Create:**
- `ct_api/app/atlas/__init__.py` — package marker
- `ct_api/app/atlas/seed.py` — `series_from`, `CARD_BUILDERS`, `FORM_TEMPLATES`, `LIBRARY`, `ALERTS`, `INITIAL_BOARD_SPECS`, `instantiate()`
- `ct_api/app/atlas/intent.py` — `resolve_intent(text)` deterministic resolver
- `ct_api/app/models/atlas.py` — `Board`, `Card`, `Alert`, `AlertRead`, `UserPref`
- `ct_api/app/schemas/atlas.py` — Pydantic request/response schemas
- `ct_api/app/api/routes/atlas_boards.py` — boards + cards endpoints + `/library`
- `ct_api/app/api/routes/atlas_alerts.py` — alerts endpoints
- `ct_api/app/api/routes/atlas_prefs.py` — prefs endpoints
- `ct_api/app/api/routes/atlas_assistant.py` — assistant stub endpoint
- `ct_api/app/atlas/deps.py` — `current_user()` dependency (hardcoded for first slice)
- `ct_api/app/seed_atlas.py` — runnable seed script (`python -m app.seed_atlas`)
- `ct_api/alembic/versions/006_add_atlas_tables.py` — migration
- `ct_api/tests/__init__.py`, `ct_api/tests/conftest.py`
- `ct_api/tests/test_atlas_seed.py`, `test_atlas_boards.py`, `test_atlas_cards.py`, `test_atlas_alerts.py`, `test_atlas_prefs.py`, `test_atlas_assistant.py`
- `ct_api/pytest.ini`, `ct_api/requirements-dev.txt`

**Modify:**
- `ct_api/app/models/__init__.py` — export the new models so `Base.metadata` includes them
- `ct_api/app/schemas/__init__.py` — export new schemas (follow existing pattern)
- `ct_api/app/main.py` — register the four new routers

---

## Conventions to match (from reading the codebase)

- Models: `class X(Base, TimestampMixin)`, PK `Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)`, JSON columns `mapped_column(JSON, default=dict)` (use generic `JSON`, **not** `JSONB`/`ARRAY`, so tests run on SQLite).
- Routers: `APIRouter(prefix="/<name>", tags=["<name>"])`, `db: AsyncSession = Depends(get_db)`, `select(...)` + `selectinload` for relationships, `HTTPException(404, "...")`, `status_code=201` on create / `204` on delete.
- Schemas: Pydantic v2, response models use `model_config = ConfigDict(from_attributes=True)`.
- All routers registered with `prefix="/api/v1"` in `main.py`.

---

## Task 1: Test harness

**Files:**
- Create: `ct_api/requirements-dev.txt`, `ct_api/pytest.ini`, `ct_api/tests/__init__.py`, `ct_api/tests/conftest.py`

- [ ] **Step 1: Add dev dependencies**

Create `ct_api/requirements-dev.txt`:

```
pytest>=8.0.0
pytest-asyncio>=0.24.0
httpx>=0.27.0
aiosqlite>=0.20.0
```

Install:

Run: `cd ct_api && pip install -r requirements-dev.txt`
Expected: installs without error.

- [ ] **Step 2: Add pytest config**

Create `ct_api/pytest.ini`:

```ini
[pytest]
asyncio_mode = auto
testpaths = tests
```

- [ ] **Step 3: Create the test package + fixtures**

Create `ct_api/tests/__init__.py` (empty).

Create `ct_api/tests/conftest.py`:

```python
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db import get_db
from app.models import Base


@pytest_asyncio.fixture
async def db_session():
    # Shared in-memory SQLite: StaticPool keeps one connection so every
    # session sees the same database for the life of the test.
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # batch_feeds (a pre-existing table) uses postgresql.ARRAY, which cannot
    # compile on SQLite. The atlas tests only need the atlas_* tables, so we
    # create exactly those rather than the whole metadata.
    async with engine.begin() as conn:
        atlas_tables = [t for name, t in Base.metadata.tables.items() if name.startswith("atlas_")]
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=atlas_tables))
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
```

- [ ] **Step 4: Verify the harness imports**

Run: `cd ct_api && python -c "import tests.conftest"`
Expected: no output, exit 0 (importing `app.main` lazily builds the Cloud SQL engine but opens no connection; ASGITransport does not run lifespan).

- [ ] **Step 5: Commit**

```bash
git add ct_api/requirements-dev.txt ct_api/pytest.ini ct_api/tests/__init__.py ct_api/tests/conftest.py
git commit -m "test(ct_api): add pytest+httpx+sqlite harness for atlas backend"
```

---

## Task 2: Seed module — `series_from` + format tokens

The prototype fabricates sparklines/series with a deterministic PRNG. Port it exactly (JS `Math.round` = `floor(x + 0.5)`, **not** Python banker's rounding) so seeded values are stable and match the design.

**Files:**
- Create: `ct_api/app/atlas/__init__.py` (empty), `ct_api/app/atlas/seed.py`
- Test: `ct_api/tests/test_atlas_seed.py`

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_atlas_seed.py`:

```python
from app.atlas.seed import series_from


def test_series_from_is_deterministic_and_matches_prototype():
    # Ported from data.jsx seriesFrom(7, 16, 90, 8, 0.25) — first three points.
    out = series_from(7, 16, 90, 8, 0.25)
    assert len(out) == 16
    assert out[:3] == [90, 91, 87]
    assert all(v >= 0 for v in out)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && pytest tests/test_atlas_seed.py::test_series_from_is_deterministic_and_matches_prototype -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.atlas'`.

- [ ] **Step 3: Create the package + implement `series_from`**

Create `ct_api/app/atlas/__init__.py` (empty file).

Create `ct_api/app/atlas/seed.py` with this header (builders added in Task 3):

```python
"""Source of truth for Atlas Ops seed data, ported from the design prototype's
data.jsx. Card payloads, the library, alerts, and initial boards live here so
both the library-add path and the assistant produce identical cards."""
from __future__ import annotations

import copy
import math

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def series_from(seed: int, n: int, base: float, amp: float, trend: float) -> list[int]:
    """Deterministic pseudo-random series. JS Math.round == floor(x + 0.5)."""
    s = seed
    out: list[int] = []
    for i in range(n):
        s = (s * 9301 + 49297) % 233280
        r = s / 233280
        out.append(max(0, math.floor(base + trend * i + (r - 0.5) * amp + 0.5)))
    return out


# yfmt format tokens (the frontend maps these to formatter fns):
#   "usdK"   -> f"${v}K"
#   "divK1"  -> f"{v/1000:.1f}K"
#   "plainK" -> f"{v}K"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_api && pytest tests/test_atlas_seed.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/atlas/__init__.py ct_api/app/atlas/seed.py ct_api/tests/test_atlas_seed.py
git commit -m "feat(ct_api): port deterministic series_from for atlas seed data"
```

---

## Task 3: Seed module — card builders, library, forms, alerts, boards, `instantiate`

**Files:**
- Modify: `ct_api/app/atlas/seed.py`
- Test: `ct_api/tests/test_atlas_seed.py`

- [ ] **Step 1: Write the failing tests**

Append to `ct_api/tests/test_atlas_seed.py`:

```python
from app.atlas.seed import (
    instantiate, LIBRARY, ALERTS, INITIAL_BOARD_SPECS, CARD_BUILDERS, FORM_TEMPLATES,
)


def test_instantiate_kpi_card():
    card = instantiate("otd")
    assert card["key"] == "otd"
    assert card["type"] == "kpi"
    assert card["title"] == "On-time delivery"
    assert card["span"] == 1
    assert card["data"]["value"] == "94.2"
    assert len(card["data"]["spark"]) == 16


def test_instantiate_form_card():
    card = instantiate("form-maintenance")
    assert card["key"] == "form-maintenance"
    assert card["type"] == "form"
    assert card["data"]["submitLabel"] == "Submit request"
    assert card["data"]["fields"][0]["k"] == "asset"


def test_instantiate_form_returns_independent_copies():
    a = instantiate("form-supplier")
    b = instantiate("form-supplier")
    a["data"]["fields"][0]["label"] = "MUTATED"
    assert b["data"]["fields"][0]["label"] == "Supplier name"


def test_instantiate_unknown_key_raises_keyerror():
    import pytest
    with pytest.raises(KeyError):
        instantiate("does-not-exist")


def test_library_and_alerts_shapes():
    keys = {item["key"] for group in LIBRARY for item in group["items"]}
    assert "otd" in keys and "form-maintenance" in keys
    assert len(ALERTS) == 5
    assert ALERTS[0]["sev"] == "high"
    assert len(ALERTS[0]["detail"]["stats"]) == 4
    assert len(INITIAL_BOARD_SPECS) == 3
    assert INITIAL_BOARD_SPECS[0]["name"] == "Daily operations"
    assert set(CARD_BUILDERS) and set(FORM_TEMPLATES) == {"supplier", "maintenance", "inventory"}
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_api && pytest tests/test_atlas_seed.py -v`
Expected: FAIL — `ImportError: cannot import name 'instantiate'`.

- [ ] **Step 3: Implement builders + data + `instantiate`**

Append to `ct_api/app/atlas/seed.py`:

```python
CARD_BUILDERS = {
    "otd": lambda: {
        "type": "kpi", "span": 1, "title": "On-time delivery", "icon": "truck",
        "data": {"value": "94.2", "unit": "%", "delta": 1.8, "deltaLabel": "vs last wk",
                 "spark": series_from(7, 16, 90, 8, 0.25), "good": "up", "foot": "12,840 shipments"}},
    "fillrate": lambda: {
        "type": "kpi", "span": 1, "title": "Order fill rate", "icon": "box",
        "data": {"value": "97.6", "unit": "%", "delta": -0.4, "deltaLabel": "vs last wk",
                 "spark": series_from(13, 16, 97, 4, 0), "good": "up", "foot": "target 98.0%"}},
    "revenue": lambda: {
        "type": "kpi", "span": 1, "title": "Revenue (MTD)", "icon": "kpi",
        "data": {"value": "$4.82", "unit": "M", "delta": 6.1, "deltaLabel": "vs last mo",
                 "spark": series_from(21, 16, 120, 50, 4), "good": "up", "foot": "68% to target"}},
    "backorders": lambda: {
        "type": "kpi", "span": 1, "title": "Open backorders", "icon": "alert",
        "data": {"value": "312", "unit": "", "delta": 14, "deltaLabel": "vs yesterday",
                 "spark": series_from(31, 16, 240, 90, 5), "good": "down", "foot": "$1.2M value"}},
    "cycletime": lambda: {
        "type": "kpi", "span": 1, "title": "Avg cycle time", "icon": "clock",
        "data": {"value": "2.4", "unit": "d", "delta": -0.3, "deltaLabel": "vs last wk",
                 "spark": series_from(44, 16, 70, 20, -0.4), "good": "down", "foot": "dock-to-stock"}},
    "revtrend": lambda: {
        "type": "line", "span": 2, "title": "Revenue trend", "subtitle": "Last 12 months · USD",
        "data": {"labels": MONTHS, "series": [
            {"name": "Actual", "values": series_from(3, 12, 280, 60, 11), "accent": True},
            {"name": "Plan", "values": series_from(3, 12, 300, 10, 12), "dashed": True}],
            "yfmt": "usdK"}},
    "throughput": lambda: {
        "type": "line", "span": 2, "title": "Warehouse throughput", "subtitle": "Units/day · last 30 days",
        "data": {"labels": list(range(1, 31)), "series": [
            {"name": "Outbound", "values": series_from(9, 30, 4200, 1400, 22), "accent": True}],
            "yfmt": "divK1", "sparse": True}},
    "invregion": lambda: {
        "type": "bar", "span": 2, "title": "Inventory by region", "subtitle": "On-hand units · thousands",
        "data": {"labels": ["West", "Midwest", "South", "NE", "Intl"],
                 "values": [428, 386, 512, 274, 198], "accent": 2, "yfmt": "plainK"}},
    "fulfilchan": lambda: {
        "type": "bar", "span": 2, "title": "Fulfillment by channel", "subtitle": "Orders this week",
        "data": {"labels": ["Retail", "Wholesale", "D2C", "Marketplace", "B2B"],
                 "values": [3200, 5400, 8800, 6100, 2400], "accent": 2, "yfmt": "divK1"}},
    "carriermix": lambda: {
        "type": "donut", "span": 1, "title": "Carrier mix", "subtitle": "Outbound volume",
        "data": {"segments": [
            {"name": "Regional", "value": 42}, {"name": "National", "value": 31},
            {"name": "LTL freight", "value": 18}, {"name": "Parcel", "value": 9}]}},
    "topskus": lambda: {
        "type": "table", "span": 2, "title": "Top SKUs by velocity", "subtitle": "Last 7 days",
        "data": {
            "cols": [
                {"k": "sku", "label": "SKU", "mono": True},
                {"k": "name", "label": "Product"},
                {"k": "units", "label": "Units", "align": "right", "mono": True},
                {"k": "trend", "label": "7d", "align": "right", "type": "spark"},
                {"k": "status", "label": "Stock", "type": "pill"}],
            "rows": [
                {"sku": "SKU-4821", "name": "Cordless Drill 18V", "units": "4,120", "trend": series_from(2, 8, 40, 20, 2), "status": ["ok", "In stock"]},
                {"sku": "SKU-1190", "name": "Work Gloves L", "units": "3,880", "trend": series_from(5, 8, 40, 16, 1), "status": ["low", "Low"]},
                {"sku": "SKU-7733", "name": "LED Shop Light", "units": "3,240", "trend": series_from(8, 8, 40, 24, -1), "status": ["ok", "In stock"]},
                {"sku": "SKU-2056", "name": "Safety Goggles", "units": "2,910", "trend": series_from(11, 8, 40, 12, 0), "status": ["ok", "In stock"]},
                {"sku": "SKU-9402", "name": "Tarp 12x16", "units": "2,440", "trend": series_from(14, 8, 40, 30, -2), "status": ["out", "Backorder"]},
                {"sku": "SKU-3318", "name": "Ratchet Set 40pc", "units": "2,180", "trend": series_from(17, 8, 40, 18, 1), "status": ["ok", "In stock"]}]}},
    "latelanes": lambda: {
        "type": "table", "span": 2, "title": "Lanes at risk", "subtitle": "Predicted late · next 48h",
        "data": {
            "cols": [
                {"k": "lane", "label": "Lane"},
                {"k": "carrier", "label": "Carrier"},
                {"k": "eta", "label": "ETA slip", "align": "right", "mono": True},
                {"k": "status", "label": "Risk", "type": "pill"}],
            "rows": [
                {"lane": "DAL → PHX", "carrier": "Regional", "eta": "+6h", "status": ["out", "High"]},
                {"lane": "ATL → MIA", "carrier": "National", "eta": "+3h", "status": ["low", "Med"]},
                {"lane": "CHI → DEN", "carrier": "LTL freight", "eta": "+9h", "status": ["out", "High"]},
                {"lane": "SEA → SLC", "carrier": "Parcel", "eta": "+1h", "status": ["ok", "Low"]},
                {"lane": "NWK → BOS", "carrier": "Regional", "eta": "+2h", "status": ["low", "Med"]}]}},
}

FORM_TEMPLATES = {
    "supplier": {
        "type": "form", "span": 2, "title": "New supplier record", "subtitle": "Auto-generated form",
        "data": {"submitLabel": "Create supplier", "fields": [
            {"k": "name", "label": "Supplier name", "type": "text", "placeholder": "e.g. Northwind Components", "req": True},
            {"k": "category", "label": "Category", "type": "select", "options": ["Raw materials", "Packaging", "Components", "Logistics", "Services"]},
            {"k": "lead", "label": "Lead time (days)", "type": "number", "placeholder": "14"},
            {"k": "terms", "label": "Payment terms", "type": "select", "options": ["Net 15", "Net 30", "Net 45", "Net 60"]},
            {"k": "contact", "label": "Primary contact", "type": "text", "placeholder": "name@supplier.com"},
            {"k": "notes", "label": "Notes", "type": "textarea", "placeholder": "Optional context…"}]}},
    "maintenance": {
        "type": "form", "span": 2, "title": "Log maintenance request", "subtitle": "Auto-generated form",
        "data": {"submitLabel": "Submit request", "fields": [
            {"k": "asset", "label": "Asset / equipment", "type": "select", "options": ["Forklift #4", "Conveyor B", "Dock leveler 3", "Wrapper #2", "HVAC — Zone 1"], "req": True},
            {"k": "issue", "label": "Issue summary", "type": "text", "placeholder": "Describe the problem", "req": True},
            {"k": "priority", "label": "Priority", "type": "segment", "options": ["Low", "Medium", "High", "Critical"]},
            {"k": "due", "label": "Needed by", "type": "date"},
            {"k": "notes", "label": "Details", "type": "textarea", "placeholder": "Optional details…"}]}},
    "inventory": {
        "type": "form", "span": 2, "title": "Inventory adjustment", "subtitle": "Auto-generated form",
        "data": {"submitLabel": "Post adjustment", "fields": [
            {"k": "sku", "label": "SKU", "type": "text", "placeholder": "SKU-0000", "req": True},
            {"k": "location", "label": "Location", "type": "select", "options": ["DC-West", "DC-Central", "DC-South", "DC-NE"]},
            {"k": "type", "label": "Adjustment", "type": "segment", "options": ["Count", "Damage", "Return", "Transfer"]},
            {"k": "qty", "label": "Quantity", "type": "number", "placeholder": "0", "req": True},
            {"k": "reason", "label": "Reason", "type": "textarea", "placeholder": "Why is this adjustment needed?"}]}},
}

LIBRARY = [
    {"group": "Summary stats", "items": [
        {"key": "otd", "label": "On-time delivery", "icon": "truck", "desc": "KPI · delivery performance"},
        {"key": "fillrate", "label": "Order fill rate", "icon": "box", "desc": "KPI · fulfillment"},
        {"key": "revenue", "label": "Revenue (MTD)", "icon": "kpi", "desc": "KPI · sales"},
        {"key": "backorders", "label": "Open backorders", "icon": "alert", "desc": "KPI · exceptions"},
        {"key": "cycletime", "label": "Avg cycle time", "icon": "clock", "desc": "KPI · throughput"}]},
    {"group": "Charts", "items": [
        {"key": "revtrend", "label": "Revenue trend", "icon": "line", "desc": "Line · 12 months"},
        {"key": "throughput", "label": "Warehouse throughput", "icon": "line", "desc": "Area · 30 days"},
        {"key": "invregion", "label": "Inventory by region", "icon": "bar", "desc": "Bar · on-hand"},
        {"key": "fulfilchan", "label": "Fulfillment by channel", "icon": "bar", "desc": "Bar · orders"},
        {"key": "carriermix", "label": "Carrier mix", "icon": "donut", "desc": "Donut · share"}]},
    {"group": "Query results", "items": [
        {"key": "topskus", "label": "Top SKUs by velocity", "icon": "table", "desc": "Table · 7 days"},
        {"key": "latelanes", "label": "Lanes at risk", "icon": "table", "desc": "Table · predictive"}]},
    {"group": "Data entry", "items": [
        {"key": "form-supplier", "label": "New supplier", "icon": "form", "desc": "Form · create record"},
        {"key": "form-maintenance", "label": "Maintenance request", "icon": "form", "desc": "Form · log issue"},
        {"key": "form-inventory", "label": "Inventory adjustment", "icon": "form", "desc": "Form · post change"}]},
]

ALERTS = [
    {"id": "al-1", "sev": "high", "icon": "alert", "title": "Stockout risk — SKU-9402 (Tarp 12x16)",
     "meta": "Inventory · DC-South", "time": "8m ago", "unread": True,
     "detail": {"summary": "Projected to stock out in 1.4 days at current velocity. 3 open orders (1,240 units) will miss SLA.",
                "stats": [["Days of cover", "1.4 d"], ["Open demand", "1,240 u"], ["On hand", "420 u"], ["Next inbound", "4 days"]],
                "series": series_from(9, 14, 900, 200, -55), "seriesLabel": "On-hand units · 14-day projection",
                "actions": ["Expedite PO #44120", "Reallocate from DC-Central", "Notify planner"]}},
    {"id": "al-2", "sev": "high", "icon": "truck", "title": "Lane delay — CHI → DEN running +9h",
     "meta": "Transportation · LTL freight", "time": "22m ago", "unread": True,
     "detail": {"summary": "Carrier reported weather delay. 6 shipments affected, 2 are priority. Predicted SLA breach on 4 orders.",
                "stats": [["Shipments", "6"], ["Priority", "2"], ["ETA slip", "+9h"], ["SLA risk", "High"]],
                "series": series_from(15, 12, 40, 30, 3), "seriesLabel": "Cumulative delay (hrs)",
                "actions": ["Re-route via National", "Notify customers", "Escalate to carrier"]}},
    {"id": "al-3", "sev": "med", "icon": "kpi", "title": "Fill rate dipped below 98% target",
     "meta": "Performance · West region", "time": "1h ago", "unread": True,
     "detail": {"summary": "Order fill rate fell to 97.6% (target 98.0%) driven by short-picks in DC-West aisle 12.",
                "stats": [["Current", "97.6%"], ["Target", "98.0%"], ["Gap", "-0.4pp"], ["Root cause", "Short-pick"]],
                "series": series_from(19, 14, 98, 3, -0.1), "seriesLabel": "Fill rate % · 14 days",
                "actions": ["View short-pick report", "Assign cycle count", "Acknowledge"]}},
    {"id": "al-4", "sev": "low", "icon": "box", "title": "Cycle count variance flagged — Aisle 12",
     "meta": "Inventory · DC-West", "time": "3h ago", "unread": False,
     "detail": {"summary": "Counted vs system variance of 2.1% in aisle 12. Above 1.5% review threshold.",
                "stats": [["Variance", "2.1%"], ["Threshold", "1.5%"], ["SKUs", "18"], ["Value", "$8.4K"]],
                "series": series_from(23, 14, 15, 10, 0), "seriesLabel": "Daily variance flags",
                "actions": ["Open count task", "Assign auditor", "Dismiss"]}},
    {"id": "al-5", "sev": "low", "icon": "info", "title": "Weekly ops digest is ready",
     "meta": "Reports · Scheduled", "time": "5h ago", "unread": False,
     "detail": {"summary": "Your Monday operations digest compiled 8 metrics across 3 boards. 2 metrics need attention.",
                "stats": [["Metrics", "8"], ["On track", "6"], ["At risk", "2"], ["Period", "Last week"]],
                "series": series_from(27, 12, 50, 20, 1), "seriesLabel": "Composite ops score",
                "actions": ["Open digest", "Pin to board", "Schedule settings"]}},
]

INITIAL_BOARD_SPECS = [
    {"name": "Daily operations", "icon": "home", "keys": ["otd", "fillrate", "backorders", "revtrend", "topskus", "invregion"]},
    {"name": "Fulfillment", "icon": "truck", "keys": ["cycletime", "fillrate", "throughput", "latelanes", "fulfilchan"]},
    {"name": "Sales & revenue", "icon": "kpi", "keys": ["revenue", "revtrend", "fulfilchan", "carriermix"]},
]


def instantiate(key: str) -> dict:
    """Return a card spec (no id/position) for a library key. Raises KeyError if unknown."""
    if key.startswith("form-"):
        tpl = FORM_TEMPLATES[key[5:]]            # KeyError on unknown form
        spec = copy.deepcopy(tpl)
        return {"key": key, **spec}
    spec = CARD_BUILDERS[key]()                  # KeyError on unknown card
    return {"key": key, **spec}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_api && pytest tests/test_atlas_seed.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/atlas/seed.py ct_api/tests/test_atlas_seed.py
git commit -m "feat(ct_api): atlas seed library, forms, alerts, boards, instantiate"
```

---

## Task 4: ORM models

**Files:**
- Create: `ct_api/app/models/atlas.py`
- Modify: `ct_api/app/models/__init__.py`
- Test: `ct_api/tests/test_atlas_boards.py`

- [ ] **Step 1: Write the failing test**

Create `ct_api/tests/test_atlas_boards.py`:

```python
from app.models.atlas import Board, Card, Alert, AlertRead, UserPref


def test_models_have_expected_tables():
    assert Board.__tablename__ == "atlas_boards"
    assert Card.__tablename__ == "atlas_cards"
    assert Alert.__tablename__ == "atlas_alerts"
    assert AlertRead.__tablename__ == "atlas_alert_reads"
    assert UserPref.__tablename__ == "atlas_user_prefs"
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_api && pytest tests/test_atlas_boards.py::test_models_have_expected_tables -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.models.atlas'`.

- [ ] **Step 3: Implement the models**

Create `ct_api/app/models/atlas.py`:

```python
from datetime import datetime
from sqlalchemy import String, Integer, JSON, ForeignKey, DateTime, CheckConstraint, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, gen_uuid


class Board(Base, TimestampMixin):
    __tablename__ = "atlas_boards"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    icon: Mapped[str] = mapped_column(String(50), nullable=False, default="home")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="maya")

    cards: Mapped[list["Card"]] = relationship(
        back_populates="board",
        cascade="all, delete-orphan",
        order_by="Card.position",
    )


class Card(Base, TimestampMixin):
    __tablename__ = "atlas_cards"
    __table_args__ = (
        CheckConstraint("type in ('kpi','line','bar','donut','table','form')", name="atlas_cards_type_check"),
        CheckConstraint("span in (1,2)", name="atlas_cards_span_check"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    board_id: Mapped[str] = mapped_column(ForeignKey("atlas_boards.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(200), nullable=True)
    icon: Mapped[str | None] = mapped_column(String(50), nullable=True)
    span: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    board: Mapped["Board"] = relationship(back_populates="cards")


class Alert(Base):
    __tablename__ = "atlas_alerts"
    __table_args__ = (
        CheckConstraint("sev in ('high','med','low')", name="atlas_alerts_sev_check"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    sev: Mapped[str] = mapped_column(String(10), nullable=False)
    icon: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    meta: Mapped[str] = mapped_column(String(200), nullable=False)
    time_label: Mapped[str] = mapped_column(String(50), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class AlertRead(Base):
    __tablename__ = "atlas_alert_reads"
    __table_args__ = (
        UniqueConstraint("alert_id", "owner", name="atlas_alert_reads_alert_owner_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_id: Mapped[str] = mapped_column(ForeignKey("atlas_alerts.id", ondelete="CASCADE"), nullable=False)
    owner: Mapped[str] = mapped_column(String(120), nullable=False)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserPref(Base):
    __tablename__ = "atlas_user_prefs"

    owner: Mapped[str] = mapped_column(String(120), primary_key=True)
    theme: Mapped[str] = mapped_column(String(20), nullable=False, default="calm")
    accent: Mapped[str] = mapped_column(String(40), nullable=False, default="oklch(0.58 0.15 252)")
    density: Mapped[str] = mapped_column(String(20), nullable=False, default="comfortable")
    chat_side: Mapped[str] = mapped_column(String(10), nullable=False, default="right")
    rail_open: Mapped[bool] = mapped_column(default=True)
    chat_open: Mapped[bool] = mapped_column(default=True)
    dotgrid: Mapped[bool] = mapped_column(default=False)
```

- [ ] **Step 4: Export from the models package**

Read `ct_api/app/models/__init__.py` first, then add (following its existing import/`__all__` style):

```python
from app.models.atlas import Board, Card, Alert, AlertRead, UserPref
```

Add `"Board", "Card", "Alert", "AlertRead", "UserPref"` to `__all__` if one exists.

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_api && pytest tests/test_atlas_boards.py::test_models_have_expected_tables -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/models/atlas.py ct_api/app/models/__init__.py ct_api/tests/test_atlas_boards.py
git commit -m "feat(ct_api): atlas ORM models (boards, cards, alerts, prefs)"
```

---

## Task 5: Schemas + `current_user` dependency

**Files:**
- Create: `ct_api/app/schemas/atlas.py`, `ct_api/app/atlas/deps.py`
- Modify: `ct_api/app/schemas/__init__.py`

- [ ] **Step 1: Create the `current_user` dependency**

Create `ct_api/app/atlas/deps.py`:

```python
"""First slice has no auth — every request is the seeded manager. Tables already
carry an `owner` column so adding real auth later is purely additive."""

DEFAULT_USER = "maya"


def current_user() -> str:
    return DEFAULT_USER
```

- [ ] **Step 2: Create the schemas**

Create `ct_api/app/schemas/atlas.py`:

```python
from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class CardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    key: str
    type: str
    title: str
    subtitle: str | None = None
    icon: str | None = None
    span: int
    position: int
    data: dict[str, Any]


class BoardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    icon: str
    position: int
    cards: list[CardResponse] = []


class BoardCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    icon: str = "home"


class CardCreate(BaseModel):
    key: str


class CardUpdate(BaseModel):
    title: str | None = None
    subtitle: str | None = None
    span: int | None = Field(default=None, ge=1, le=2)
    refresh: bool = False


class ReorderItem(BaseModel):
    id: str
    position: int


class LibraryItem(BaseModel):
    key: str
    label: str
    icon: str
    desc: str


class LibraryGroup(BaseModel):
    group: str
    items: list[LibraryItem]


class AlertResponse(BaseModel):
    id: str
    sev: str
    icon: str
    title: str
    meta: str
    time: str
    detail: dict[str, Any]
    unread: bool


class PrefsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    theme: str
    accent: str
    density: str
    chat_side: str
    rail_open: bool
    chat_open: bool
    dotgrid: bool


class PrefsUpdate(BaseModel):
    theme: str | None = None
    accent: str | None = None
    density: str | None = None
    chat_side: str | None = None
    rail_open: bool | None = None
    chat_open: bool | None = None
    dotgrid: bool | None = None


class AssistantRequest(BaseModel):
    text: str
    board_id: str


class AssistantResponse(BaseModel):
    trace: list[str]
    reply: str
    card: CardResponse | None = None
    chips: list[str] | None = None
```

- [ ] **Step 3: Export from the schemas package**

Read `ct_api/app/schemas/__init__.py`, then add an import line for the atlas schemas matching its existing style (e.g. `from app.schemas.atlas import *` only if that's the established pattern; otherwise an explicit import list).

- [ ] **Step 4: Verify import**

Run: `cd ct_api && python -c "from app.schemas.atlas import BoardResponse, AssistantResponse; from app.atlas.deps import current_user; print(current_user())"`
Expected: prints `maya`.

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/schemas/atlas.py ct_api/app/schemas/__init__.py ct_api/app/atlas/deps.py
git commit -m "feat(ct_api): atlas pydantic schemas + current_user dep"
```

---

## Task 6: Boards + cards + library router

**Files:**
- Create: `ct_api/app/api/routes/atlas_boards.py`
- Modify: `ct_api/app/main.py`
- Test: `ct_api/tests/test_atlas_boards.py`, `ct_api/tests/test_atlas_cards.py`

- [ ] **Step 1: Write failing endpoint tests**

Append to `ct_api/tests/test_atlas_boards.py`:

```python
async def test_create_list_board_and_add_card(client):
    # empty initially
    r = await client.get("/api/v1/boards")
    assert r.status_code == 200 and r.json() == []

    # create board
    r = await client.post("/api/v1/boards", json={"name": "My board", "icon": "home"})
    assert r.status_code == 201
    board = r.json()
    assert board["name"] == "My board" and board["cards"] == []
    bid = board["id"]

    # add a card from a library key
    r = await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})
    assert r.status_code == 201
    card = r.json()
    assert card["type"] == "kpi" and card["key"] == "otd" and card["position"] == 0
    assert card["data"]["value"] == "94.2"

    # board now reports the card
    r = await client.get("/api/v1/boards")
    assert len(r.json()[0]["cards"]) == 1


async def test_add_card_unknown_key_returns_404(client):
    r = await client.post("/api/v1/boards", json={"name": "B"})
    bid = r.json()["id"]
    r = await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "nope"})
    assert r.status_code == 404


async def test_add_card_to_missing_board_returns_404(client):
    r = await client.post("/api/v1/boards/missing/cards", json={"key": "otd"})
    assert r.status_code == 404


async def test_get_library(client):
    r = await client.get("/api/v1/library")
    assert r.status_code == 200
    groups = r.json()
    assert groups[0]["group"] == "Summary stats"
    assert any(it["key"] == "otd" for it in groups[0]["items"])


async def test_reorder_cards(client):
    r = await client.post("/api/v1/boards", json={"name": "B"})
    bid = r.json()["id"]
    c1 = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})).json()
    c2 = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "fillrate"})).json()
    # swap positions
    r = await client.patch(f"/api/v1/boards/{bid}/cards",
                           json=[{"id": c1["id"], "position": 1}, {"id": c2["id"], "position": 0}])
    assert r.status_code == 200
    cards = (await client.get("/api/v1/boards")).json()[0]["cards"]
    assert [c["key"] for c in cards] == ["fillrate", "otd"]


async def test_reorder_rejects_card_not_on_board(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})
    # an id that isn't a card on this board must be rejected, not silently ignored
    r = await client.patch(f"/api/v1/boards/{bid}/cards",
                           json=[{"id": "not-a-real-card", "position": 0}])
    assert r.status_code == 422
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd ct_api && pytest tests/test_atlas_boards.py -v`
Expected: FAIL — 404s / route not found (router not registered yet).

- [ ] **Step 3: Implement the router**

Create `ct_api/app/api/routes/atlas_boards.py`:

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.models.atlas import Board, Card
from app.schemas.atlas import (
    BoardResponse, BoardCreate, CardResponse, CardCreate, ReorderItem, LibraryGroup,
)

router = APIRouter(tags=["atlas"])


async def _load_board(db: AsyncSession, board_id: str, owner: str) -> Board:
    result = await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == owner)
    )
    board = result.scalar_one_or_none()
    if not board:
        raise HTTPException(404, "Board not found")
    return board


def _card_from_spec(board_id: str, spec: dict, position: int) -> Card:
    return Card(
        board_id=board_id, key=spec["key"], type=spec["type"], title=spec["title"],
        subtitle=spec.get("subtitle"), icon=spec.get("icon"),
        span=spec.get("span", 1), position=position, data=spec["data"],
    )


def _next_position(board: Board) -> int:
    """Append position that is gap-safe: max existing + 1 (0 when empty).
    Using len(cards) would collide after a delete leaves a gap in positions."""
    return max((c.position for c in board.cards), default=-1) + 1


@router.get("/library", response_model=list[LibraryGroup])
async def get_library():
    return seed.LIBRARY


@router.get("/boards", response_model=list[BoardResponse])
async def list_boards(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    result = await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.owner == owner).order_by(Board.position)
    )
    return result.scalars().all()


@router.post("/boards", response_model=BoardResponse, status_code=201)
async def create_board(data: BoardCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    max_pos = await db.scalar(select(func.max(Board.position)).where(Board.owner == owner))
    board = Board(name=data.name, icon=data.icon, owner=owner, position=(max_pos + 1) if max_pos is not None else 0)
    db.add(board)
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


@router.get("/boards/{board_id}/cards", response_model=list[CardResponse])
async def list_cards(board_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    return sorted(board.cards, key=lambda c: c.position)


@router.post("/boards/{board_id}/cards", response_model=CardResponse, status_code=201)
async def add_card(board_id: str, data: CardCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    try:
        spec = seed.instantiate(data.key)
    except KeyError:
        raise HTTPException(404, f"Unknown card key: {data.key}")
    card = _card_from_spec(board.id, spec, _next_position(board))
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return card


@router.patch("/boards/{board_id}/cards", response_model=list[CardResponse])
async def reorder_cards(board_id: str, items: list[ReorderItem],
                        db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    by_id = {c.id: c for c in board.cards}
    unknown = [item.id for item in items if item.id not in by_id]
    if unknown:
        raise HTTPException(422, f"Cards not on this board: {', '.join(unknown)}")
    # Apply the client's intended positions, then normalize to a dense 0..n-1
    # sequence so a partial or duplicate-valued payload can't leave two cards
    # sharing a position. At a tied target position, a card the client explicitly
    # moved wins the slot; remaining ties fall back to the prior order.
    overrides = {item.id: item.position for item in items}
    ordered = sorted(
        board.cards,
        key=lambda c: (overrides.get(c.id, c.position), 0 if c.id in overrides else 1, c.position),
    )
    for i, c in enumerate(ordered):
        c.position = i
    await db.commit()
    await db.refresh(board, ["cards"])
    return sorted(board.cards, key=lambda c: c.position)
```

- [ ] **Step 4: Register the router in `main.py`**

In `ct_api/app/main.py`, add to the routes import block:

```python
from app.api.routes import atlas_boards
```

and after the existing `include_router` calls:

```python
app.include_router(atlas_boards.router, prefix="/api/v1")
```

- [ ] **Step 5: Run to verify they pass**

Run: `cd ct_api && pytest tests/test_atlas_boards.py -v`
Expected: PASS (all board/library/reorder tests).

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/atlas_boards.py ct_api/app/main.py ct_api/tests/test_atlas_boards.py
git commit -m "feat(ct_api): atlas boards/cards/library endpoints"
```

---

## Task 7: Card mutations (refresh, span/title edit, delete, duplicate)

**Files:**
- Modify: `ct_api/app/api/routes/atlas_boards.py` (add card-scoped endpoints)
- Test: `ct_api/tests/test_atlas_cards.py`

- [ ] **Step 1: Write the failing tests**

Create `ct_api/tests/test_atlas_cards.py`:

```python
import pytest_asyncio


@pytest_asyncio.fixture
async def board_with_card(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    card = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})).json()
    return bid, card


async def test_patch_card_edits_title_and_span(client, board_with_card):
    _, card = board_with_card
    r = await client.patch(f"/api/v1/cards/{card['id']}", json={"title": "Renamed", "span": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Renamed" and body["span"] == 2


async def test_patch_card_refresh_reseeds_data(client, board_with_card):
    _, card = board_with_card
    r = await client.patch(f"/api/v1/cards/{card['id']}", json={"refresh": True})
    assert r.status_code == 200
    # otd is deterministic, so refreshed data equals the seed value
    assert r.json()["data"]["value"] == "94.2"


async def test_duplicate_card_inserts_after(client, board_with_card):
    bid, card = board_with_card
    r = await client.post(f"/api/v1/cards/{card['id']}/duplicate")
    assert r.status_code == 201
    dup = r.json()
    assert dup["id"] != card["id"] and dup["key"] == "otd" and dup["position"] == 1
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert len(cards) == 2


async def test_delete_card(client, board_with_card):
    bid, card = board_with_card
    r = await client.delete(f"/api/v1/cards/{card['id']}")
    assert r.status_code == 204
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert cards == []


async def test_mutations_on_missing_card_404(client):
    assert (await client.patch("/api/v1/cards/nope", json={"title": "x"})).status_code == 404
    assert (await client.delete("/api/v1/cards/nope")).status_code == 404
    assert (await client.post("/api/v1/cards/nope/duplicate")).status_code == 404


async def test_add_after_delete_has_no_position_collision(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    a = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})).json()
    (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "fillrate"})).json()
    (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "revenue"})).json()
    await client.delete(f"/api/v1/cards/{a['id']}")  # positions left: fillrate=1, revenue=2
    new = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "backorders"})).json()
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    positions = [c["position"] for c in cards]
    assert len(positions) == len(set(positions)), f"duplicate positions: {positions}"
    assert new["position"] == 3  # max(1,2)+1, not len(cards)==3 which would collide with revenue


async def test_partial_reorder_normalizes_without_collision(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})
    await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "fillrate"})
    c3 = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "revenue"})).json()
    r = await client.patch(f"/api/v1/boards/{bid}/cards", json=[{"id": c3["id"], "position": 0}])
    assert r.status_code == 200
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert [c["position"] for c in cards] == [0, 1, 2]
    assert cards[0]["key"] == "revenue"
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd ct_api && pytest tests/test_atlas_cards.py -v`
Expected: FAIL — 404/405 (card endpoints don't exist yet).

- [ ] **Step 3: Add the card-scoped endpoints**

Append to `ct_api/app/api/routes/atlas_boards.py`:

```python
from app.schemas.atlas import CardUpdate


async def _load_card(db: AsyncSession, card_id: str, owner: str) -> Card:
    result = await db.execute(
        select(Card).join(Board, Card.board_id == Board.id)
        .where(Card.id == card_id, Board.owner == owner)
    )
    card = result.scalar_one_or_none()
    if not card:
        raise HTTPException(404, "Card not found")
    return card


@router.patch("/cards/{card_id}", response_model=CardResponse)
async def update_card(card_id: str, data: CardUpdate,
                      db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _load_card(db, card_id, owner)
    if data.refresh:
        try:
            card.data = seed.instantiate(card.key)["data"]
        except KeyError:
            raise HTTPException(404, f"Unknown card key: {card.key}")
    if data.title is not None:
        card.title = data.title
    if data.subtitle is not None:
        card.subtitle = data.subtitle
    if data.span is not None:
        card.span = data.span
    await db.commit()
    await db.refresh(card)
    return card


@router.post("/cards/{card_id}/duplicate", response_model=CardResponse, status_code=201)
async def duplicate_card(card_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _load_card(db, card_id, owner)
    board = await _load_board(db, card.board_id, owner)
    # shift everything after the source down one slot, insert the copy right after.
    for c in board.cards:
        if c.position > card.position:
            c.position += 1
    copy_card = Card(
        board_id=card.board_id, key=card.key, type=card.type, title=card.title,
        subtitle=card.subtitle, icon=card.icon, span=card.span,
        position=card.position + 1, data=card.data,
    )
    db.add(copy_card)
    await db.commit()
    await db.refresh(copy_card)
    return copy_card


@router.delete("/cards/{card_id}", status_code=204)
async def delete_card(card_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _load_card(db, card_id, owner)
    await db.delete(card)
    await db.commit()
```

- [ ] **Step 4: Run to verify they pass**

Run: `cd ct_api && pytest tests/test_atlas_cards.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/api/routes/atlas_boards.py ct_api/tests/test_atlas_cards.py
git commit -m "feat(ct_api): atlas card refresh/edit/duplicate/delete endpoints"
```

---

## Task 8: Alerts router with per-user read-state

**Files:**
- Create: `ct_api/app/api/routes/atlas_alerts.py`
- Modify: `ct_api/app/main.py`
- Test: `ct_api/tests/test_atlas_alerts.py`

Read-state model: an alert is **unread** for a user when there is no `AlertRead` row for `(alert_id, owner)`. Seeded alerts marked `unread: False` get a read row at seed time; `GET /alerts` falls back to seeding the alert catalog on first call if empty (so the endpoint works without the separate seed script in tests).

- [ ] **Step 1: Write the failing tests**

Create `ct_api/tests/test_atlas_alerts.py`:

```python
async def test_list_alerts_seeds_and_reports_unread(client):
    r = await client.get("/api/v1/alerts")
    assert r.status_code == 200
    alerts = r.json()
    assert len(alerts) == 5
    by_id = {a["id"]: a for a in alerts}
    # al-1..al-3 seeded unread, al-4/al-5 seeded read
    assert by_id["al-1"]["unread"] is True
    assert by_id["al-4"]["unread"] is False
    assert by_id["al-1"]["detail"]["actions"][0] == "Expedite PO #44120"


async def test_mark_one_read(client):
    await client.get("/api/v1/alerts")  # seed
    r = await client.patch("/api/v1/alerts/al-1/read")
    assert r.status_code == 200
    by_id = {a["id"]: a for a in (await client.get("/api/v1/alerts")).json()}
    assert by_id["al-1"]["unread"] is False


async def test_mark_all_read(client):
    await client.get("/api/v1/alerts")
    r = await client.patch("/api/v1/alerts/read-all")
    assert r.status_code == 200
    assert all(a["unread"] is False for a in (await client.get("/api/v1/alerts")).json())


async def test_mark_read_missing_alert_404(client):
    await client.get("/api/v1/alerts")
    assert (await client.patch("/api/v1/alerts/nope/read")).status_code == 404
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd ct_api && pytest tests/test_atlas_alerts.py -v`
Expected: FAIL — route not found.

- [ ] **Step 3: Implement the router**

Create `ct_api/app/api/routes/atlas_alerts.py`:

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.models.atlas import Alert, AlertRead
from app.schemas.atlas import AlertResponse

router = APIRouter(tags=["atlas-alerts"])


async def _ensure_alerts_seeded(db: AsyncSession, owner: str) -> None:
    existing = await db.scalar(select(Alert.id).limit(1))
    if existing is not None:
        return
    for pos, a in enumerate(seed.ALERTS):
        db.add(Alert(id=a["id"], sev=a["sev"], icon=a["icon"], title=a["title"],
                     meta=a["meta"], time_label=a["time"], position=pos, detail=a["detail"]))
        if not a["unread"]:
            db.add(AlertRead(alert_id=a["id"], owner=owner))
    await db.commit()


@router.get("/alerts", response_model=list[AlertResponse])
async def list_alerts(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    await _ensure_alerts_seeded(db, owner)
    alerts = (await db.execute(select(Alert).order_by(Alert.position))).scalars().all()
    read_ids = set((await db.execute(
        select(AlertRead.alert_id).where(AlertRead.owner == owner))).scalars().all())
    return [
        AlertResponse(id=a.id, sev=a.sev, icon=a.icon, title=a.title, meta=a.meta,
                      time=a.time_label, detail=a.detail, unread=a.id not in read_ids)
        for a in alerts
    ]


@router.patch("/alerts/read-all")
async def mark_all_read(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    await _ensure_alerts_seeded(db, owner)
    alert_ids = (await db.execute(select(Alert.id))).scalars().all()
    read_ids = set((await db.execute(
        select(AlertRead.alert_id).where(AlertRead.owner == owner))).scalars().all())
    for aid in alert_ids:
        if aid not in read_ids:
            db.add(AlertRead(alert_id=aid, owner=owner))
    await db.commit()
    return {"status": "ok"}


@router.patch("/alerts/{alert_id}/read")
async def mark_read(alert_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    await _ensure_alerts_seeded(db, owner)
    alert = await db.get(Alert, alert_id)
    if not alert:
        raise HTTPException(404, "Alert not found")
    already = await db.scalar(
        select(AlertRead.id).where(AlertRead.alert_id == alert_id, AlertRead.owner == owner))
    if already is None:
        db.add(AlertRead(alert_id=alert_id, owner=owner))
        await db.commit()
    return {"status": "ok"}
```

> Route order matters: `/alerts/read-all` is declared before `/alerts/{alert_id}/read` so "read-all" isn't captured as an `alert_id`.

- [ ] **Step 4: Register in `main.py`**

Add `atlas_alerts` to the import and `app.include_router(atlas_alerts.router, prefix="/api/v1")`.

- [ ] **Step 5: Run to verify they pass**

Run: `cd ct_api && pytest tests/test_atlas_alerts.py -v`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/atlas_alerts.py ct_api/app/main.py ct_api/tests/test_atlas_alerts.py
git commit -m "feat(ct_api): atlas alerts endpoints with per-user read-state"
```

---

## Task 9: Prefs router

**Files:**
- Create: `ct_api/app/api/routes/atlas_prefs.py`
- Modify: `ct_api/app/main.py`
- Test: `ct_api/tests/test_atlas_prefs.py`

- [ ] **Step 1: Write the failing tests**

Create `ct_api/tests/test_atlas_prefs.py`:

```python
async def test_get_prefs_returns_defaults(client):
    r = await client.get("/api/v1/prefs")
    assert r.status_code == 200
    p = r.json()
    assert p["theme"] == "calm" and p["density"] == "comfortable"
    assert p["chat_side"] == "right" and p["rail_open"] is True


async def test_patch_prefs_persists(client):
    r = await client.patch("/api/v1/prefs", json={"theme": "precise", "dotgrid": True})
    assert r.status_code == 200
    assert r.json()["theme"] == "precise" and r.json()["dotgrid"] is True
    # round-trip
    assert (await client.get("/api/v1/prefs")).json()["theme"] == "precise"
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd ct_api && pytest tests/test_atlas_prefs.py -v`
Expected: FAIL — route not found.

- [ ] **Step 3: Implement the router**

Create `ct_api/app/api/routes/atlas_prefs.py`:

```python
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.atlas.deps import current_user
from app.models.atlas import UserPref
from app.schemas.atlas import PrefsResponse, PrefsUpdate

router = APIRouter(tags=["atlas-prefs"])


async def _get_or_create(db: AsyncSession, owner: str) -> UserPref:
    pref = await db.get(UserPref, owner)
    if pref is None:
        pref = UserPref(owner=owner)
        db.add(pref)
        await db.commit()
        await db.refresh(pref)
    return pref


@router.get("/prefs", response_model=PrefsResponse)
async def get_prefs(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    return await _get_or_create(db, owner)


@router.patch("/prefs", response_model=PrefsResponse)
async def update_prefs(data: PrefsUpdate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    pref = await _get_or_create(db, owner)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(pref, key, value)
    await db.commit()
    await db.refresh(pref)
    return pref
```

- [ ] **Step 4: Register in `main.py`**

Add `atlas_prefs` to the import and `app.include_router(atlas_prefs.router, prefix="/api/v1")`.

- [ ] **Step 5: Run to verify they pass**

Run: `cd ct_api && pytest tests/test_atlas_prefs.py -v`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/atlas_prefs.py ct_api/app/main.py ct_api/tests/test_atlas_prefs.py
git commit -m "feat(ct_api): atlas user prefs endpoints"
```

---

## Task 10: Intent resolver + assistant endpoint (stub)

The resolver returns the same envelope a real LLM layer will return. On a card/form intent the endpoint **persists the card on the target board** and returns the created card, the reasoning trace, and the reply — so the assistant truly lands a card. On an unclear intent it returns `reply` + `chips` and no card.

**Files:**
- Create: `ct_api/app/atlas/intent.py`, `ct_api/app/api/routes/atlas_assistant.py`
- Modify: `ct_api/app/main.py`
- Test: `ct_api/tests/test_atlas_assistant.py`

- [ ] **Step 1: Write the failing tests**

Create `ct_api/tests/test_atlas_assistant.py`:

```python
from app.atlas.intent import resolve_intent


def test_resolve_intent_card():
    out = resolve_intent("show me on-time delivery")
    assert out["kind"] == "card" and out["key"] == "otd"
    assert out["steps"][0] == "Parsed metric: on-time delivery"
    assert "On-time delivery" in out["reply"]


def test_resolve_intent_form():
    out = resolve_intent("log a maintenance request")
    assert out["kind"] == "form" and out["key"] == "form-maintenance"


def test_resolve_intent_fallback():
    out = resolve_intent("hello there")
    assert out["kind"] == "talk" and out["chips"]


async def test_assistant_lands_card_on_board(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "revenue trend please", "board_id": bid})
    assert r.status_code == 200
    body = r.json()
    assert body["card"] is not None and body["card"]["key"] == "revtrend"
    assert body["trace"] and "Revenue trend" in body["reply"]
    # persisted on the board
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert cards[0]["key"] == "revtrend"


async def test_assistant_fallback_no_card(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.post("/api/v1/assistant/message", json={"text": "hello", "board_id": bid})
    body = r.json()
    assert body["card"] is None and body["chips"]
    assert (await client.get(f"/api/v1/boards/{bid}/cards")).json() == []


async def test_assistant_unknown_key_from_resolver_returns_404(client, monkeypatch):
    # A future LLM resolver could emit a key outside the catalog; the endpoint
    # must 404 (like add_card) rather than 500 on seed.instantiate's KeyError.
    import app.api.routes.atlas_assistant as mod
    monkeypatch.setattr(
        mod, "resolve_intent",
        lambda text: {"kind": "card", "key": "bogus-key", "title": "X",
                      "steps": ["s"], "reply": "r"},
    )
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.post("/api/v1/assistant/message", json={"text": "anything", "board_id": bid})
    assert r.status_code == 404
    assert (await client.get(f"/api/v1/boards/{bid}/cards")).json() == []
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd ct_api && pytest tests/test_atlas_assistant.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.atlas.intent'`.

- [ ] **Step 3: Implement the resolver**

Create `ct_api/app/atlas/intent.py` (ported from `chat.jsx → resolveIntent`):

```python
"""Deterministic intent resolver — a stand-in for a server-side LLM with tool
calling. Returns the exact envelope shape the LLM layer will return, so the
assistant endpoint and the frontend contract never change when this is replaced.

Replace resolve_intent() with an LLM + create_card/create_form tool calls
grounded in the data catalog (see design handoff 04-ai-assistant.md). DO NOT
ship this keyword matcher to production as the real assistant."""
from __future__ import annotations

FALLBACK = {
    "kind": "talk",
    "reply": ("I can turn that into a board card. Try asking for a metric "
              "(“on-time delivery”, “revenue trend”), a query "
              "(“top SKUs”, “lanes at risk”), or a data-entry form "
              "(“log a maintenance request”)."),
    "chips": ["On-time delivery KPI", "Revenue trend chart", "Top SKUs table", "Log a maintenance request"],
}


def _card(key: str, title: str, steps: list[str]) -> dict:
    return {"kind": "card", "key": key, "title": title, "steps": steps,
            "reply": f"Done — I added a **{title}** card to this board. "
                     f"You can drag it anywhere or refine it from here."}


def _form(slug: str, title: str, steps: list[str]) -> dict:
    return {"kind": "form", "key": "form-" + slug, "title": title, "steps": steps,
            "reply": f"I generated a **{title}** form and placed it on the board. "
                     f"Fill it in and submit to write back to the system."}


def resolve_intent(raw: str) -> dict:
    t = raw.lower()

    def has(*ws: str) -> bool:
        return any(w in t for w in ws)

    if has("form", "log ", "record", "maintain", "enter ", "add a ", "create a record", "data entry", "submit"):
        if has("supplier", "vendor"):
            return _form("supplier", "supplier", ["Detected a data-entry request", "Schema: suppliers (6 fields)", "Generating form card"])
        if has("maintenance", "repair", "equipment", "asset", "work order"):
            return _form("maintenance", "maintenance request", ["Detected a data-entry request", "Schema: maintenance_orders", "Generating form card"])
        if has("inventory", "adjust", "count", "stock"):
            return _form("inventory", "inventory adjustment", ["Detected a data-entry request", "Schema: inventory_txn", "Generating form card"])
        return _form("maintenance", "maintenance request", ["Detected a data-entry request", "No exact schema — using closest", "Generating form card"])

    if has("on-time", "on time", "otd", "delivery perf", "delivery rate"):
        return _card("otd", "On-time delivery", ["Parsed metric: on-time delivery", "Source: shipments (last 14d)", "Building KPI card"])
    if has("fill rate", "fill-rate", "fillrate"):
        return _card("fillrate", "Order fill rate", ["Parsed metric: fill rate", "Source: order_lines", "Building KPI card"])
    if has("backorder", "back order", "oos", "out of stock"):
        return _card("backorders", "Open backorders", ["Parsed metric: backorders", "Source: open_orders", "Building KPI card"])
    if has("cycle time", "dock-to-stock", "cycletime", "lead time"):
        return _card("cycletime", "Avg cycle time", ["Parsed metric: cycle time", "Source: receipts", "Building KPI card"])

    if has("top sku", "top product", "best sell", "velocity", "fast mov"):
        return _card("topskus", "Top SKUs by velocity", ["Interpreted: ranked query", "Source: sku_movement (7d)", "Building table card"])
    if has("lane", "late", "at risk", "delay", "risk"):
        return _card("latelanes", "Lanes at risk", ["Interpreted: predictive query", "Model: ETA risk (48h)", "Building table card"])

    if has("throughput", "units per day", "units/day", "warehouse"):
        return _card("throughput", "Warehouse throughput", ["Interpreted: time series", "Source: outbound (30d)", "Building area chart"])
    if has("revenue trend", "sales trend", "sales over"):
        return _card("revtrend", "Revenue trend", ["Interpreted: time series", "Source: gl_revenue (12mo)", "Building line chart"])
    if has("inventory by", "by region", "on-hand", "on hand", "stock by"):
        return _card("invregion", "Inventory by region", ["Interpreted: grouped aggregate", "Group by: region", "Building bar chart"])
    if has("fulfillment by", "by channel", "orders by", "channel"):
        return _card("fulfilchan", "Fulfillment by channel", ["Interpreted: grouped aggregate", "Group by: channel", "Building bar chart"])
    if has("carrier", "carrier mix", "shipping mix"):
        return _card("carriermix", "Carrier mix", ["Interpreted: share-of-total", "Group by: carrier", "Building donut chart"])
    if has("revenue", "sales", "sell"):
        return _card("revenue", "Revenue (MTD)", ["Parsed metric: revenue MTD", "Source: gl_revenue", "Building KPI card"])

    # Fresh copy so a caller mutating the result can't corrupt the shared default.
    return {**FALLBACK, "chips": list(FALLBACK["chips"])}
```

> Note: `revtrend` is matched before the generic `revenue` KPI (mirrors the prototype's ordering), so "revenue trend" → the line chart and bare "revenue" → the KPI.

- [ ] **Step 4: Implement the assistant endpoint**

Create `ct_api/app/api/routes/atlas_assistant.py`:

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.atlas.intent import resolve_intent
from app.api.routes.atlas_boards import _load_board, _card_from_spec, _next_position
from app.schemas.atlas import AssistantRequest, AssistantResponse, CardResponse

router = APIRouter(tags=["atlas-assistant"])


@router.post("/assistant/message", response_model=AssistantResponse)
async def assistant_message(req: AssistantRequest,
                            db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, req.board_id, owner)

    intent = resolve_intent(req.text)
    if intent["kind"] == "talk":
        return AssistantResponse(trace=[], reply=intent["reply"], card=None, chips=intent["chips"])

    # A real LLM resolver could return a key outside the catalog; guard like add_card.
    try:
        spec = seed.instantiate(intent["key"])
    except KeyError:
        raise HTTPException(404, f"Unknown card key: {intent['key']}")
    card = _card_from_spec(board.id, spec, _next_position(board))
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return AssistantResponse(
        trace=intent["steps"], reply=intent["reply"],
        card=CardResponse.model_validate(card), chips=None,
    )
```

The endpoint reuses `_load_board`, `_card_from_spec`, and `_next_position` from `atlas_boards` (DRY — one definition of board-load, card-construction, and gap-safe append).

- [ ] **Step 5: Register in `main.py`**

Add `atlas_assistant` to the import and `app.include_router(atlas_assistant.router, prefix="/api/v1")`.

- [ ] **Step 6: Run to verify they pass**

Run: `cd ct_api && pytest tests/test_atlas_assistant.py -v`
Expected: PASS (5 tests).

- [ ] **Step 7: Commit**

```bash
git add ct_api/app/atlas/intent.py ct_api/app/api/routes/atlas_assistant.py ct_api/app/main.py ct_api/tests/test_atlas_assistant.py
git commit -m "feat(ct_api): atlas assistant stub endpoint + intent resolver"
```

---

## Task 11: Seed script + Alembic migration

**Files:**
- Create: `ct_api/app/seed_atlas.py`, `ct_api/alembic/versions/006_add_atlas_tables.py`

- [ ] **Step 1: Write the seed script**

Create `ct_api/app/seed_atlas.py`:

```python
"""Idempotent seed for Atlas Ops: creates the 3 initial boards (with cards) and
the 5 alerts for the default user, if none exist. Run: python -m app.seed_atlas"""
import asyncio
from sqlalchemy import select

from app.db import async_session, engine, close_connector
from app.models import Base
from app.models.atlas import Board, Card, Alert, AlertRead
from app.atlas import seed
from app.atlas.deps import DEFAULT_USER


async def run() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session() as db:
        has_board = await db.scalar(select(Board.id).where(Board.owner == DEFAULT_USER).limit(1))
        if has_board is None:
            for bpos, bspec in enumerate(seed.INITIAL_BOARD_SPECS):
                board = Board(name=bspec["name"], icon=bspec["icon"], owner=DEFAULT_USER, position=bpos)
                db.add(board)
                await db.flush()
                for cpos, key in enumerate(bspec["keys"]):
                    spec = seed.instantiate(key)
                    db.add(Card(board_id=board.id, key=spec["key"], type=spec["type"],
                                title=spec["title"], subtitle=spec.get("subtitle"),
                                icon=spec.get("icon"), span=spec.get("span", 1),
                                position=cpos, data=spec["data"]))
            print(f"Seeded {len(seed.INITIAL_BOARD_SPECS)} boards")
        else:
            print("Boards already present — skipping board seed")

        has_alert = await db.scalar(select(Alert.id).limit(1))
        if has_alert is None:
            for pos, a in enumerate(seed.ALERTS):
                db.add(Alert(id=a["id"], sev=a["sev"], icon=a["icon"], title=a["title"],
                             meta=a["meta"], time_label=a["time"], position=pos, detail=a["detail"]))
                if not a["unread"]:
                    db.add(AlertRead(alert_id=a["id"], owner=DEFAULT_USER))
            print(f"Seeded {len(seed.ALERTS)} alerts")
        else:
            print("Alerts already present — skipping alert seed")

        await db.commit()

    await engine.dispose()
    await close_connector()


if __name__ == "__main__":
    asyncio.run(run())
```

- [ ] **Step 2: Write the Alembic migration**

Inspect an existing migration for the `down_revision` of the latest head:

Run: `cd ct_api && ls alembic/versions`
Then open the most recent (e.g. `005_add_target_type_and_snapshot.py`) and note its `revision = "005..."`. Use that as `down_revision`.

Create `ct_api/alembic/versions/006_add_atlas_tables.py`:

```python
"""add atlas ops tables

Revision ID: 006_add_atlas_tables
Revises: 005_add_target_type_and_snapshot
"""
from alembic import op
import sqlalchemy as sa

revision = "006_add_atlas_tables"
down_revision = "005_add_target_type_and_snapshot"  # set to actual revision id of 005
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "atlas_boards",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("icon", sa.String(50), nullable=False, server_default="home"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("owner", sa.String(120), nullable=False, server_default="maya"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "atlas_cards",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("board_id", sa.String(50), sa.ForeignKey("atlas_boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("subtitle", sa.String(200), nullable=True),
        sa.Column("icon", sa.String(50), nullable=True),
        sa.Column("span", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("type in ('kpi','line','bar','donut','table','form')", name="atlas_cards_type_check"),
        sa.CheckConstraint("span in (1,2)", name="atlas_cards_span_check"),
    )
    op.create_table(
        "atlas_alerts",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("sev", sa.String(10), nullable=False),
        sa.Column("icon", sa.String(50), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("meta", sa.String(200), nullable=False),
        sa.Column("time_label", sa.String(50), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.CheckConstraint("sev in ('high','med','low')", name="atlas_alerts_sev_check"),
    )
    op.create_table(
        "atlas_alert_reads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("alert_id", sa.String(50), sa.ForeignKey("atlas_alerts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner", sa.String(120), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("alert_id", "owner", name="atlas_alert_reads_alert_owner_key"),
    )
    op.create_table(
        "atlas_user_prefs",
        sa.Column("owner", sa.String(120), primary_key=True),
        sa.Column("theme", sa.String(20), nullable=False, server_default="calm"),
        sa.Column("accent", sa.String(40), nullable=False, server_default="oklch(0.58 0.15 252)"),
        sa.Column("density", sa.String(20), nullable=False, server_default="comfortable"),
        sa.Column("chat_side", sa.String(10), nullable=False, server_default="right"),
        sa.Column("rail_open", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("chat_open", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("dotgrid", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_table("atlas_user_prefs")
    op.drop_table("atlas_alert_reads")
    op.drop_table("atlas_alerts")
    op.drop_table("atlas_cards")
    op.drop_table("atlas_boards")
```

- [ ] **Step 3: Verify the seed script imports cleanly (no DB connection)**

Run: `cd ct_api && python -c "import app.seed_atlas; print('ok')"`
Expected: prints `ok` (importing does not connect; `run()` is only called under `__main__`).

> Running `python -m app.seed_atlas` for real requires Cloud SQL credentials and is part of deployment, not this test step. The endpoint-level alert seeding (Task 8) means the API is already functional without it; this script seeds the 3 demo boards for a live environment.

- [ ] **Step 4: Commit**

```bash
git add ct_api/app/seed_atlas.py ct_api/alembic/versions/006_add_atlas_tables.py
git commit -m "feat(ct_api): atlas seed script + alembic migration for atlas tables"
```

---

## Task 12: Full suite green + manual smoke

**Files:** none (verification only)

- [ ] **Step 1: Run the entire atlas test suite**

Run: `cd ct_api && pytest tests/ -v`
Expected: ALL PASS (seed: 7, boards: 6, cards: 5, alerts: 4, prefs: 2, assistant: 5 ≈ 29 tests). No failures, no errors.

- [ ] **Step 2: Confirm the app still imports and routers are registered**

Run: `cd ct_api && python -c "from app.main import app; paths=[r.path for r in app.routes]; assert '/api/v1/boards' in paths and '/api/v1/alerts' in paths and '/api/v1/assistant/message' in paths and '/api/v1/prefs' in paths and '/api/v1/library' in paths; print('routes ok')"`
Expected: prints `routes ok`.

- [ ] **Step 3: Commit (if any incidental fixes were needed)**

```bash
git add -A
git commit -m "test(ct_api): full atlas backend suite green" || echo "nothing to commit"
```

---

## Self-Review (completed during planning)

**Spec coverage (§4 of the design):**
- boards/cards tables + CRUD → Tasks 4, 6, 7 ✅
- alerts + per-user read-state → Tasks 4, 8 ✅
- user_prefs → Tasks 4, 9 ✅
- shared server-side card-instantiation (`instantiate`) used by both add-card and assistant → Tasks 3, 6, 10 ✅
- `GET /library` for the AddCardMenu → Task 6 ✅
- assistant stub returning `{trace, card?|reply+chips}` and landing the card → Task 10 ✅
- yfmt represented as portable string tokens (`usdK`/`divK1`/`plainK`) — frontend maps to formatters (documented in Task 2; consumed by Plan 3) ✅
- Alembic migration + seed script → Task 11 ✅

**Type consistency:** `owner` column name used consistently across `Board`, `AlertRead`, `UserPref`, and the `current_user` dep. `instantiate()` returns `{key, type, title, subtitle?, icon?, span, data}` and is consumed identically in `add_card`, `duplicate`/`refresh`, and `assistant_message`. `time_label` (DB) ↔ `time` (API) mapping is handled explicitly in the alerts router.

**Placeholder scan:** none — all builders, alerts, library, resolver branches, and migration columns are written out in full.

**Deferred (correctly out of this plan, per spec §2):** live CT-metric querying, real LLM, auth, frontend (Plans 2–6).

---

## Notes for the frontend plans (2–6)

- **API base:** all endpoints are under `/api/v1` (e.g. `GET /api/v1/boards`). ct_ui's API client should target the same host/port as `ct_config` already uses for `ct_api`.
- **yfmt tokens:** the chart components (Plan 3) need a formatter registry: `usdK → \`$${v}K\``, `divK1 → \`${(v/1000).toFixed(1)}K\``, `plainK → \`${v}K\``.
- **AI badge:** `POST /assistant/message` returns the persisted `card`; the client adds it to the board with the one-time "AI" badge + `card-land` entrance (mirrors the prototype's `justAdded`).
- **Card envelope:** API `CardResponse` matches the design's `03` envelope except it carries a server `position` instead of array order and omits `_new` (the client sets `_new`/AI-badge locally).
- **Forms ride in `card`:** `POST /assistant/message` returns a generated form as a normal `card` with `type: "form"` (there is no separate `form` field on `AssistantResponse`). The client branches on `card.type === "form"` to render `FormCard`. This unifies the persistence path — a form is just a card on the board.
- **Reorder contract:** `PATCH /boards/:id/cards` normalizes to dense `0..n-1` positions server-side. The frontend should send the full reordered card list (each with its new index); partial payloads still work but their exact tiebreak is server-defined. Unknown card ids → 422.
