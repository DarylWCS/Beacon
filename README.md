# Control Tower POC

An event-driven real-time KPI processing system for warehouse management. Control Tower captures changes from a DB2 database via SQL Replication CDC, transforms them into business events based on configurable mapping rules, stores them for audit, and feeds them into a metrics accumulation pipeline.

## Architecture

```
DB2 (CLICKS)                                           PostgreSQL (container)
     |                                                  +-----------------+
     v                                                  | ct_config       |
+-------------+     +--------+     +--------------+     | (mappings, etc) |
| CDC Service |---->| Redis  |---->| Event Store  |---->+-----------------+
| (ct_csnx)   |     | Stream |     | (ct_event_   |     | ct_events       |
+-------------+     | ct.    |     |  store)      |     | (all events)    |
     ^              | events |     +--------------+     +-----------------+
     |              |        |                          | ct_data         |
+---------+         |        |---->+--------------+     | (accumulator    |
| Config  |         +--------+     | Accumulator  |---->|  values)        |
| API     |<-----------+          | (ct_          |     +-----------------+
| (ct_api)|            |          |  accumulator) |
+---------+            |          +--------------+
     ^                 |
     |            Config UI
     +-----------(ct_config)
```

## Services

| Service | Directory | Port | Description |
|---------|-----------|------|-------------|
| **Config API** | `ct_api/` | 8001 | FastAPI CRUD for event types, CDC mappings, accumulators, metrics, entity trackers |
| **Config UI** | `ct_config/` | 5173 | React SPA for managing all configuration |
| **CDC Service** | `ct_csnx/` | -- | Polls DB2 CD tables, applies mappings and trigger conditions, publishes business events to Redis |
| **Event Store** | `ct_event_store/` | -- | Consumes all events from Redis and stores them in PostgreSQL (`ct_events`) |
| **Accumulator** | `ct_accumulator/` | -- | Consumes events, updates running totals (COUNT, SUM, AVG, MIN, MAX, LAST, DISTINCT) in PostgreSQL (`ct_data`) |
| **Redis** | -- | 6379 | Message broker using Redis Streams |

## Quick Start

### Prerequisites

- Docker and Docker Compose
- A `.env` with `DB_PASSWORD` and `PG_SUPERUSER_PASSWORD` (Postgres runs as the `postgres` compose service; see `postgres/README.md`). The Google service-account key is only needed to regenerate the seeds from the old Cloud SQL instance.
- Access to the DB2 source database

### 1. Configure credentials

Place your GCP service account key JSON file in the project root. Create a `.env` file:

```
DB_PASSWORD=<your_cloud_sql_password>
```

### 2. Start all services

```bash
docker compose up -d --build
```

This starts all 6 services. The CDC service will begin polling DB2 immediately. The Config UI is available at http://localhost:5173.

### 3. Verify

```bash
# Check all containers are running
docker compose ps

# Test the API
curl http://localhost:8001/health

# Watch CDC events
docker compose logs -f cdc-service

# Check stored events
docker compose logs -f ct-event-store
```

## Project Structure

```
ct/
+-- docker-compose.yml          # All 6 services
+-- .env                        # DB_PASSWORD (gitignored)
|
+-- ct_api/                     # Config API (FastAPI + SQLAlchemy)
|   +-- app/
|   |   +-- main.py             # FastAPI app with /health endpoint
|   |   +-- config.py           # Settings (PG_HOST selects plain Postgres vs Cloud SQL Connector)
|   |   +-- db.py               # asyncpg engine (plain when PG_HOST set)
|   |   +-- models/             # SQLAlchemy models
|   |   +-- schemas/            # Pydantic request/response schemas
|   |   +-- api/routes/         # REST endpoints
|   +-- alembic/                # Database migrations
|   +-- Dockerfile
|
+-- ct_config/                  # Config UI (React + Vite + Tailwind)
|   +-- src/
|   |   +-- api/                # API client
|   |   +-- components/         # UI components
|   |   +-- pages/              # Page components
|   |   +-- hooks/              # TanStack Query hooks
|   |   +-- lib/schemas/        # Zod validation schemas
|   +-- nginx.conf              # Production nginx (SPA + API proxy)
|   +-- Dockerfile              # Multi-stage: Node build -> nginx
|
+-- ct_csnx/                    # CDC Service
|   +-- service.py              # Main polling loop
|   +-- config.py               # Environment config
|   +-- mapping_loader.py       # Loads CDC mappings from Config API
|   +-- transformer.py          # Transforms DB2 rows to business events
|   +-- lookup_executor.py      # Executes DB2 lookups for enrichment
|   +-- Dockerfile
|
+-- ct_event_store/             # Event Store Service
|   +-- service.py              # Redis consumer -> PostgreSQL insert
|   +-- store.py                # Table creation + insert logic
|   +-- db.py                   # pg8000 (plain when PG_HOST set; Connector fallback)
|   +-- config.py               # Environment config
|   +-- Dockerfile
|
+-- ct_accumulator/             # Accumulator Service
|   +-- service.py              # Redis consumer -> accumulator upserts
|   +-- accumulator.py          # Upsert logic per type (COUNT, SUM, etc)
|   +-- mapping_loader.py       # Loads accumulator configs from API
|   +-- db.py                   # pg8000 (plain when PG_HOST set; Connector fallback)
|   +-- config.py               # Environment config
|   +-- Dockerfile
|
+-- scripts/                    # Monitoring scripts
|   +-- consume_ct_events.py    # Watch business events
|   +-- consume_cdc_raw.py      # Inspect all Redis streams
|
+-- docs/                       # Documentation
    +-- architecture.md         # System architecture details
    +-- db2-cdc-setup.md        # DB2 SQL Replication CDC setup guide
    +-- docker-services.md      # Docker services configuration guide
    +-- ui-style-guide.md       # Config UI design system
```

## Databases

| Database | Instance | Purpose |
|----------|----------|---------|
| `ct_config` | PostgreSQL 18, compose service `postgres` (`localhost:5432`) | Configuration store (event types, CDC mappings, batch feeds, accumulators, metrics, Atlas boards) |
| `ct_data` | PostgreSQL 18, compose service `postgres` (`localhost:5432`) | Accumulator running values, entity state, Postgres-targeted feed tables |
| `ct_events` | ClickHouse, compose service `clickhouse` (`localhost:8123`) | Event audit log and per-type raw/current tables |
| `ct_master` | ClickHouse, compose service `clickhouse` | CDC replica tables (`<t>_raw`, `<t>_current`) |
| `CLICKS` | DB2 (`34.60.17.146:50000`) | Source warehouse data (read-only via CDC) |

## Key Concepts

### CDC Mappings

CDC mappings define how DB2 table changes become business events. Each mapping specifies:

- **Source**: DB2 schema, table, and operations (INSERT/UPDATE/DELETE)
- **Trigger conditions**: Fire only when a field transitions between specific values
- **Field mappings**: DB2 column to event field with optional transforms
- **Computed fields**: Expressions over source columns, with access to `before` and `after` images (e.g., `after['QTY'] - before['QTY']`)
- **Lookups**: Join to related DB2 tables for enrichment
- **Row filters**: Expressions to skip rows

### Accumulators

Accumulators maintain running calculations over events. Each accumulator has:

- **Event sources**: List of `{event_type, field}` pairs defining which events feed it
- **Type**: COUNT, SUM, AVG, MIN, MAX, LAST, DISTINCT
- **Group by**: Dimension fields for breakdowns (e.g., by warehouse, by carrier)
- **Filter**: Expression to skip non-matching events

## Documentation

- [Architecture](docs/architecture.md) -- System design, data flow, and component responsibilities
- [DB2 CDC Setup](docs/db2-cdc-setup.md) -- SQL Replication configuration for DB2
- [Docker Services](docs/docker-services.md) -- Container configuration and networking
- [UI Style Guide](docs/ui-style-guide.md) -- Config UI design patterns and components

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Config API | Python 3.12, FastAPI, SQLAlchemy (async), asyncpg, Pydantic v2 |
| Config UI | React 19, TypeScript, Vite 6, Tailwind CSS 4, TanStack Query |
| CDC Service | Python 3.12, ibm_db, redis |
| Event Store | Python 3.12, cloud-sql-python-connector, pg8000, redis |
| Accumulator | Python 3.12, cloud-sql-python-connector, pg8000, redis |
| Message Broker | Redis 7 (Streams) |
| Config Database | PostgreSQL 18 (compose container; moved off Google Cloud SQL 2026-09-13) |
| Source Database | IBM DB2 (SQL Replication CDC) |
| Deployment | Docker Compose (local), Google Cloud Run (target) |
