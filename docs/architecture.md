# Control Tower -- Deployment Architecture

## Overview

The Control Tower is an event-driven system that ingests data changes from the CSNX DB2 database, transforms them into normalized events, and computes real-time KPI metrics. The system consists of five main components spread across Docker containers, cloud services, and the host machine.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          DB2 (CLICKS)                                   │
│                                                                         │
│  Source Tables: SCWT_TASK, SCWT_ITEM_MOVEMENT, SCWT_ADJUSTMENT,        │
│                 SCWT_ASSIGN_DETAIL, SCWT_ASSIGN_HEADER                 │
│  ASN Capture enabled -> CD tables in CSNX_CDC schema                   │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │
                                │ SQL polling (ibm_db, isolation=UR)
                                │
┌───────────────────────────────▼─────────────────────────────────────────┐
│                      CDC Poller (cdc_poller.py)                         │
│                                                                         │
│  Custom Python service that polls DB2 SQL Replication CD tables         │
│  and publishes Debezium-format JSON events to Kafka topics.            │
│                                                                         │
│  Topics created:                                                        │
│    cdc.csnx.CSNX.SCWT_TASK                                            │
│    cdc.csnx.CSNX.SCWT_ITEM_MOVEMENT                                   │
│    cdc.csnx.CSNX.SCWT_ADJUSTMENT                                      │
│    cdc.csnx.CSNX.SCWT_ASSIGN_DETAIL                                   │
│    cdc.csnx.CSNX.SCWT_ASSIGN_HEADER                                   │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │
                                │ Debezium-format change events (JSON)
                                │
┌───────────────────────────────▼─────────────────────────────────────────┐
│                                                                         │
│                   Redis (redis:7-alpine, port 6379)                     │
│                                                                         │
│  ct.events stream:                                                      │
│    Business events consumed by the CT pipeline worker                  │
│    and any other downstream systems                                    │
│                                                                         │
└──────────────────────────────────┬──────────────────────────────────────┘
                                   │
                                   │ ct.events stream
                                   │
                    ┌──────────────▼──────────────────────┐
                    │                                      │
                    │   Pipeline Worker (ct_consume)        │
                    │                                      │
                    │   Python service that:                │
                    │                                      │
                    │   1. Consumes from ct.events         │
                    │   2. Writes ClickHouse event tables   │
                    │      (typed _raw / _current)         │
                    │   3. Evaluates metric formulae       │
                    │      via the expression engine       │
                    │   4. Pushes KPI updates to UI        │
                    │   5. Writes to ClickHouse            │
                    │                                      │
                    │   Also handles:                      │
                    │   - Config hot-reload                │
                    │   - ClickHouse backfill              │
                    │                                      │
                    │   Source: ct_consume/                 │
                    │                                      │
                    └──────────────────────────────────────┘

  CDC Service fetches mappings from the Config API:
    GET /api/v1/cdc-mappings?active=true
    GET /api/v1/batch-feeds?load_mode=cdc
           │
┌──────────▼──────────────────────────────────────────────────────────────┐
│                                                                         │
│                    Config API (ct_api)                                   │
│                                                                         │
│   FastAPI application serving all Control Tower configuration.          │
│                                                                         │
│   Endpoints:                                                            │
│     /api/v1/event-types        CRUD for event type definitions         │
│     /api/v1/accumulators       CRUD for measures (COUNT, SUM, etc)     │
│     /api/v1/metrics            CRUD for KPI formulae                   │
│     /api/v1/tags               CRUD for metric categories              │
│     /api/v1/cdc-mappings       CRUD for DB2 table -> event mappings    │
│     /api/v1/values             Evaluate measures/metrics from ClickHouse│
│     /health                    Health check                             │
│                                                                         │
│   Runtime: uvicorn on port 8001                                        │
│   Source: ct_api/                                                       │
│   Database: Postgres 18 container (asyncpg)                             │
│                                                                         │
└──────────┬──────────────────────────────────────────────────────────────┘
           │
           │ PostgreSQL (asyncpg)
           │
┌──────────▼──────────────────────────────────────────────────────────────┐
│                                                                         │
│              PostgreSQL 18 -- compose service `postgres` (:5432)        │
│                                                                         │
│   Databases: ct_config (below), ct_data (feed tables only)              │
│                                                                         │
│   Tables:                                                               │
│     event_types          Event type definitions with fields            │
│     event_fields         Fields belonging to event types (FK)          │
│     accumulators         Measure definitions                            │
│     metrics              KPI formula definitions                        │
│     tags                 Metric categorization tags                     │
│     cdc_mappings         DB2 table -> CT event mapping rules           │
│     field_mappings       Column -> field mappings per CDC mapping (FK) │
│     batch_feeds          Batch / cdc replica feed definitions          │
│                                                                         │
│   Host access: localhost:5441 (psql, GUIs, Alembic)                    │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│                                                                         │
│                    Config UI (ct_config)                                 │
│                                                                         │
│   React/TypeScript single-page application for managing all            │
│   Control Tower configuration through the Config API.                  │
│                                                                         │
│   Sections:                                                             │
│     Dashboard           Overview with stat cards and quick actions      │
│     Events              Define event types and their fields            │
│     Measures            Aggregates over event fields, with filters     │
│     Metrics             KPI formulae with thresholds and benchmarks    │
│     Tags                Color-coded categories for metrics             │
│     CDC Mappings        Map DB2 tables to events with:                 │
│                           - Field mappings + transforms                │
│                           - Computed fields (multi-column expressions) │
│                           - Event lookups (join to related tables)     │
│                           - Row filters + change column filters        │
│     Batch Feeds         Scheduled loads and cdc replica feeds           │
│     Pipeline            Visual DAG of the computation pipeline         │
│                                                                         │
│   Stack: React 19, TypeScript, Vite, Tailwind, TanStack Query         │
│   Runtime: Vite dev server on port 5178 (proxies /api to :8001)       │
│   Source: ct_config/                                                    │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

## Docker Compose Services (Local Development)

| Service | Image | Ports | Purpose |
|---|---|---|---|
| **redis** | redis:7-alpine | 6379 | Stream broker for business events |
| **cdc-service** | python:3.12-slim (built from ct_csnx/) | none (internal only) | Polls DB2, maps to business events, publishes to Redis |
| **ct-query** | python:3.12-slim (built from ct_query/) | 8003 | JSON/CSV read API over ClickHouse event data (API keys, scopes, audit) |
| **ct-odata** | python:3.12-slim (built from ct_odata/) | 127.0.0.1:8004 | OData v4 read feed over `ct_reporting` for Power BI / Excel (Import mode) |
| **ct-api-proxy** | caddy:2.8.4-alpine | 443, 80 | HTTPS front door of the external APIs: `/odata/v1` → ct-odata, `/v1` → ct-query |

## Host Services (Local Development)

| Service | Port | How to Start |
|---|---|---|
| **Postgres** | 5441 | `docker compose up -d postgres` (compose service; host tools connect to `localhost:5441`) |
| **Config API** | 8001 | `cd ct_api && .venv/bin/uvicorn app.main:app --port 8001` |
| **Config UI** | 5178 | `cd ct_config && npm run dev` |

## External APIs

```
Power BI / Excel (OData connector) ─┐
BI / simulation clients (JSON, CSV) ─┼─> ct-api-proxy (HTTPS, API_PUBLIC_HOST)
                                     ├─> /odata/v1 ─> ct-odata ─> ClickHouse ct_reporting (as ct_odata_reader, one tenant)
                                     └─> /v1       ─> ct-query ─> ClickHouse ct_events
              both: API keys from ct-api (api_clients), audit rows in api_audit_log
```

The OData feed is Import mode; live reports stay on the ClickHouseWCS DirectQuery
connector, which sees the same view and column names. Spec:
`docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md`.

## Data Flow

### CDC Event Processing

1. **DB2 change** occurs on a watched table (e.g., SCWT_TASK)
2. **CDC Service** detects the change in the CD table (`CSNX_CDC.CD_TASK`) and looks up the CDC mapping configuration from the API:
   - Applies **row filter** (e.g., `STATUS == 'COMPLETED'`) -- skip if false
   - Checks **change columns** (UPDATE only) -- skip if none of the watched columns changed
   - Maps **source columns to target fields** with optional transforms (e.g., `float(value)`, `value == 'Y'`)
   - Evaluates **computed fields** from expressions over multiple columns (e.g., `ORIGIN_LOC + ' -> ' + DEST_LOC`)
   - Evaluates **trigger conditions** (e.g., TASK_STATUS changed to 'C' → emit `task_completed`)
   - Executes **lookups** against related tables to enrich the event (e.g., join to header for customer info)
3. **Business event** is published to `ct.events` Redis Stream
4. **Consumers** on `ct.events`:
   - `ct-router` re-publishes to `ct.events.<type>`; `ct-writer` lands each type in a typed ClickHouse table `ct_events.<type>_raw` (and an optional `<type>_current`)
   - `ct-event-store-clickhouse` persists the schema-agnostic audit log `ct_events.events`
5. **Measures and metrics.** Each measure is a ClickHouse view, `ct_reporting.kv_<id>`, built by `ct-api` when the measure is saved. It reads a curated `dv_`/`rv_` replica view or event `_raw` tables, grouped by a time bucket (tenant-local wall-clock) and the measure's breakdowns, and stores only additive parts (sums, counts, distinct keys). A measure that any metric uses is pre-aggregated into `ct_metric.agg_<id>` by a refreshable materialized view behind the same view name. `GET /values` re-aggregates the `kv_` views for a card's window and applies the metric formula; Power BI reads the same views and gets the same formulas as generated DAX (`/api/v1/metrics/export/powerbi.dax`). `kv__status` reports each measure's last refresh, so cards and reports show how fresh they are. Plan: `docs/superpowers/plans/2026-10-02-metric-definitions.md`.

### Entity Lifecycles (ClickHouse views)

Milestone timings per business entity are views over data the platform already holds, versioned in `clickhouse/views/` and applied with `scripts/ch_apply_views.sh`:

- `ct_master.v_task_cycle_times` — ready → started → completed per task, straight from the CDC replica (`SCWT_TASK` carries its own milestone columns)
- `ct_events.v_pr_lifecycle` — booked → arrived → pallets received per planned receipt, stitched across three event types

If a view becomes hot, the same `SELECT` becomes a refreshable materialized view into an `AggregatingMergeTree` keyed by the entity.

## CDC Mapping Configuration

Each CDC mapping defines how a DB2 table change becomes a CT event:

```
CDC Mapping: "Shipment Header to Delivery"
  Source: CSNX.SHIPMENT_HEADER
  Operations: INSERT, UPDATE
  Target Event: delivery
  Row Filter: STATUS == 'COMPLETED'
  Change Columns: SHIPMENT_STATUS, ON_TIME_FLG

  Field Mappings:
    CARRIER_CODE  ->  carrier
    DEST_REGION   ->  region
    SHIP_COST     ->  cost        (transform: float(value))
    ON_TIME_FLG   ->  on_time     (transform: value == 'Y')

  Computed Fields:
    route = ORIGIN_LOC + ' -> ' + DEST_LOC

  Lookups:
    CSNX.CUSTOMER_MASTER (join on CUSTOMER_ID = CUSTOMER_ID)
      CUSTOMER_NAME -> customer_name
```

## Technology Stack

| Layer | Technology |
|---|---|
| UI | React 19, TypeScript, Vite 6, Tailwind CSS 4, TanStack Query, Zustand, react-hook-form, Zod |
| API | FastAPI, SQLAlchemy (async), Pydantic, asyncpg, Alembic |
| Database | PostgreSQL 18 (compose container `postgres`; moved off Cloud SQL 2026-09-13) |
| Messaging | Redis Streams |
| CDC | Custom CDC Poller (DB2 SQL Replication CD tables) |
| CDC Service | Python, redis, ibm_db |
| Pipeline | Python, custom expression engine with bytecode compiler |
| Containers | Docker, Docker Compose |
