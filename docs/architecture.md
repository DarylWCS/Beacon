# Control Tower -- Deployment Architecture

## Overview

The Control Tower is an event-driven system that ingests data changes from the CSNX DB2 database, transforms them into normalized events, and computes real-time KPI metrics. The system consists of five main components spread across Docker containers, cloud services, and the host machine.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          DB2 (CSNXCQA)                                  │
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
│                        Apache Kafka                                     │
│                                                                         │
│  Message broker. Two categories of topics:                              │
│                                                                         │
│  CDC Topics (input):          ct.events (output):                       │
│    cdc.csnx.CSNX.*              Normalized events consumed by          │
│    Raw Debezium envelopes        the CT pipeline worker                │
│                                                                         │
│  Docker: confluentinc/cp-kafka:7.6.0                                   │
│  Ports: 9092 (host), 29092 (internal)                                  │
│  Depends on: Zookeeper (port 2181)                                     │
│                                                                         │
└──────────┬──────────────────────────────────────┬───────────────────────┘
           │                                      │
           │ cdc.csnx.* topics                    │ ct.events topic
           │                                      │
┌──────────▼──────────────────────┐  ┌────────────▼──────────────────────┐
│                                  │  │                                    │
│   CDC Transformer (ct_csnx)      │  │   Pipeline Worker (ct_consume)     │
│                                  │  │                                    │
│   Python service that:           │  │   Python service that:             │
│                                  │  │                                    │
│   1. Subscribes to cdc.csnx.*    │  │   1. Consumes from ct.events      │
│   2. Fetches CDC mappings from   │  │   2. Updates accumulators          │
│      the Config API every 30s    │  │      (COUNT, SUM, AVG, etc.)      │
│   3. For each change event:      │  │   3. Evaluates metric formulae    │
│      - Applies row filter        │  │      via the expression engine    │
│      - Checks change columns     │  │   4. Pushes KPI updates to UI    │
│      - Maps fields + transforms  │  │   5. Writes to ClickHouse        │
│      - Evaluates computed fields │  │                                    │
│      - Executes DB lookups       │  │   Also handles:                   │
│      - Emits normalized event    │  │   - Entity lifecycle tracking     │
│   4. Produces to ct.events       │  │   - Timing metric computation     │
│                                  │  │   - Config hot-reload             │
│   Docker: python:3.12-slim       │  │   - ClickHouse backfill           │
│   Source: ct_csnx/               │  │                                    │
│   Entry: python service.py       │  │   Source: ct_consume/              │
│                                  │  │                                    │
└──────────┬───────────────────────┘  └────────────────────────────────────┘
           │
           │ GET /api/v1/cdc-mappings?active=true
           │ GET /api/v1/entity-trackers?active=true
           │
┌──────────▼──────────────────────────────────────────────────────────────┐
│                                                                         │
│                    Config API (ct_api)                                   │
│                                                                         │
│   FastAPI application serving all Control Tower configuration.          │
│                                                                         │
│   Endpoints:                                                            │
│     /api/v1/event-types        CRUD for event type definitions         │
│     /api/v1/accumulators       CRUD for accumulators (COUNT, SUM, etc) │
│     /api/v1/metrics            CRUD for KPI formulae                   │
│     /api/v1/tags               CRUD for metric categories              │
│     /api/v1/cdc-mappings       CRUD for DB2 table -> event mappings    │
│     /api/v1/entity-trackers    CRUD for entity lifecycle trackers      │
│     /health                    Health check                             │
│                                                                         │
│   Runtime: uvicorn on port 8001                                        │
│   Source: ct_api/                                                       │
│   Database: Cloud SQL PostgreSQL (via proxy)                            │
│                                                                         │
└──────────┬──────────────────────────────────────────────────────────────┘
           │
           │ PostgreSQL (asyncpg)
           │
┌──────────▼──────────────────────────────────────────────────────────────┐
│                                                                         │
│              Cloud SQL PostgreSQL (csnx-test:us-central1:prodbox)       │
│                                                                         │
│   Database: ct_config                                                   │
│                                                                         │
│   Tables:                                                               │
│     event_types          Event type definitions with fields            │
│     event_fields         Fields belonging to event types (FK)          │
│     accumulators         Accumulator configurations                     │
│     metrics              KPI formula definitions                        │
│     tags                 Metric categorization tags                     │
│     cdc_mappings         DB2 table -> CT event mapping rules           │
│     field_mappings       Column -> field mappings per CDC mapping (FK) │
│     entity_trackers      Entity lifecycle tracking configuration       │
│     entity_states        Per-entity event timestamps (runtime state)   │
│                                                                         │
│   Accessed via Cloud SQL Auth Proxy on port 5555                       │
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
│     Accumulators        Configure COUNT, SUM, AVG, etc. with filters   │
│     Metrics             KPI formulae with thresholds and benchmarks    │
│     Tags                Color-coded categories for metrics             │
│     CDC Mappings        Map DB2 tables to events with:                 │
│                           - Field mappings + transforms                │
│                           - Computed fields (multi-column expressions) │
│                           - Event lookups (join to related tables)     │
│                           - Row filters + change column filters        │
│     Entity Trackers     Track entities through lifecycle events        │
│                           and compute timing metrics between them      │
│     Pipeline            Visual DAG of the computation pipeline         │
│                                                                         │
│   Stack: React 19, TypeScript, Vite, Tailwind, TanStack Query         │
│   Runtime: Vite dev server on port 5173 (proxies /api to :8001)       │
│   Source: ct_config/                                                    │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

## Docker Compose Services (Local Development)

| Service | Image | Ports | Purpose |
|---|---|---|---|
| **zookeeper** | confluentinc/cp-zookeeper:7.6.0 | 2181 | Kafka coordination |
| **kafka** | confluentinc/cp-kafka:7.6.0 | 9092 (host), 29092 (internal) | Message broker for CDC and normalized events |
| **cdc-poller** | python:3.12-slim (built from ct_csnx/) | none (internal only) | Polls DB2 CD tables, publishes CDC events to Kafka |
| **transformer** | python:3.12-slim (built from ct_csnx/) | none (internal only) | CDC event transformation service |

## Host Services (Local Development)

| Service | Port | How to Start |
|---|---|---|
| **Cloud SQL Proxy** | 5555 | `cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555` |
| **Config API** | 8001 | `cd ct_api && .venv/bin/uvicorn app.main:app --port 8001` |
| **Config UI** | 5173 | `cd ct_config && npm run dev` |

## Data Flow

### CDC Event Processing

1. **DB2 change** occurs on a watched table (e.g., SCWT_TASK)
2. **CDC Poller** detects the change in the CD table (`CSNX_CDC.CD_TASK`) and publishes a Debezium-format JSON envelope to Kafka (`cdc.csnx.CSNX.SCWT_TASK`)
3. **Transformer** consumes the event, looks up the CDC mapping configuration from the API:
   - Applies **row filter** (e.g., `STATUS == 'COMPLETED'`) -- skip if false
   - Checks **change columns** (UPDATE only) -- skip if none of the watched columns changed
   - Maps **source columns to target fields** with optional transforms (e.g., `float(value)`, `value == 'Y'`)
   - Evaluates **computed fields** from expressions over multiple columns (e.g., `ORIGIN_LOC + ' -> ' + DEST_LOC`)
   - Executes **lookups** against related tables to enrich the event (e.g., join to header for customer info)
4. **Normalized event** is produced to `ct.events` with a standard structure
5. **Pipeline Worker** consumes the normalized event and:
   - Updates accumulators (running totals, counts, averages)
   - Evaluates metric formulae via the expression engine DAG
   - Pushes changed KPI values to the UI

### Entity Lifecycle Tracking

1. Events arrive for tracked entities (e.g., `pallet_received`, `pallet_shipped`)
2. **Entity Tracker** records the timestamp of each lifecycle event per entity
3. When a "to" event fires (e.g., shipped), computes the **timing metric** (e.g., dwell_time = shipped - received)
4. Emits a **synthetic timing event** back into the pipeline (e.g., `pallet_timing` with `value_hours: 4.5`)
5. Timing values feed into regular accumulators/metrics (e.g., `AVG(dwell_time)`)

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
| Database | PostgreSQL (Cloud SQL) |
| Messaging | Apache Kafka (Confluent Platform) |
| CDC | Custom CDC Poller (DB2 SQL Replication CD tables) |
| Transformer | Python, confluent-kafka |
| Pipeline | Python, custom expression engine with bytecode compiler |
| Containers | Docker, Docker Compose |
