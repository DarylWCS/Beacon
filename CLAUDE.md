# Control Tower (CT)

## Project Overview

Control Tower is an event-driven real-time KPI processing system for warehouse management. It captures changes from a DB2 database (CSNXCQA) via SQL Replication CDC, transforms them into business events based on configurable mapping rules, and feeds them into a metrics pipeline.

## Architecture

```
DB2 (34.60.17.146:50000)  →  CDC Service (Python)  →  Redis Streams  →  Pipeline Worker / Other Consumers
                                    ↑
                              Config API (FastAPI)  ←  Config UI (React)
                                    ↑
                          Cloud SQL PostgreSQL (ct_config)
```

**Two Docker containers:** `redis` (message broker) + `cdc-service` (polls DB2, maps to business events).
**Three host services:** Config API (port 8001), Config UI (port 5173), Pipeline Worker.

See `docs/architecture.md` and `docs/docker-services.md` for full details.

## Directory Structure

| Directory | What | Stack |
|-----------|------|-------|
| `ct_csnx/` | CDC service -- polls DB2 CD tables, evaluates trigger conditions, applies field mappings/lookups, publishes business events to Redis | Python 3.12, ibm_db, redis |
| `ct_api/` | Config API -- CRUD for event types, CDC mappings, accumulators, metrics, entity trackers | FastAPI, SQLAlchemy (async), asyncpg, Alembic |
| `ct_config/` | Config UI -- SPA for managing all configuration | React 19, TypeScript, Vite 6, Tailwind CSS 4, TanStack Query |
| `ct_consume/` | Pipeline Worker -- consumes business events, updates accumulators, evaluates KPI metrics | Python, custom expression engine |
| `docs/` | Architecture docs, DB2 CDC setup, Docker services guide, UI style guide |
| `scripts/` | Monitoring scripts for Redis streams |

## Quick Start

### Prerequisites

- Docker + Docker Compose
- Python 3.12+ with venv
- Node.js 20+
- Google Cloud SDK (for Cloud SQL proxy)
- Access to DB2 server at 34.60.17.146:50000

### 1. Start Docker services (Redis + CDC Service)

```bash
docker compose up -d --build
```

This starts:
- **redis** (port 6379) -- message broker with AOF persistence
- **cdc-service** -- polls DB2 CD tables every 1s, publishes business events to `ct.events` Redis Stream

### 2. Start Cloud SQL Proxy

```bash
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
```

### 3. Start Config API

```bash
cd ct_api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8001
```

### 4. Start Config UI

```bash
cd ct_config
npm install
npm run dev
```

UI available at http://localhost:5173

### 5. Start Pipeline Worker (optional)

```bash
cd ct_consume
python main.py
```

## Database Connections

### DB2 (Source -- warehouse data)

- **Host:** 34.60.17.146:50000
- **Database:** CSNXCQA
- **User:** db2inst1
- **Password:** WC55pwd1
- **CDC:** SQL Replication (ASN). Control tables in `ASN` schema, CD tables in `CSNX_CDC` schema.
- **Monitored tables:** SCWT_TASK, SCWT_ITEM_MOVEMENT, SCWT_ADJUSTMENT, SCWT_ASSIGN_DETAIL, SCWT_ASSIGN_HEADER

### PostgreSQL (Config -- Cloud SQL)

- **Instance:** csnx-test:us-central1:prodbox
- **Database:** ct_config
- **User:** csnx
- **Password:** in `ct_api/.env`
- **Access:** via Cloud SQL Auth Proxy on localhost:5555

## CDC Mapping System

CDC mappings define how DB2 table changes become business events. Managed via Config UI or API.

Each mapping has:
- **Source:** schema + table + operations (INSERT/UPDATE/DELETE)
- **Trigger condition:** `trigger_field` + `trigger_from` + `trigger_to` -- fires only when a specific field transitions between values
- **Event type:** the business event name (e.g., `task_completed`)
- **Field mappings:** DB2 column → event field with optional transform
- **Computed fields:** expressions over multiple columns
- **Lookups:** join to related DB2 tables for enrichment
- **Row filter:** expression to skip rows
- **Change columns:** for UPDATEs, only fire if these columns changed

### Business Event Format

```json
{
  "event_type": "task_completed",
  "event_id": "uuid",
  "timestamp": "2026-04-11T13:24:55Z",
  "source": "csnx.scwt_task",
  "data": {
    "task_id": 110249212,
    "employee_code": "DJF",
    "complete_date": "2026-04-11"
  }
}
```

## Key Commands

```bash
# Docker
docker compose up -d --build          # Start/rebuild all
docker compose logs -f cdc-service    # Watch CDC service logs
docker compose down                   # Stop all

# Redis inspection
docker compose exec redis redis-cli XLEN ct.events
docker compose exec redis redis-cli XREVRANGE ct.events + - COUNT 5

# Monitoring scripts
python scripts/consume_ct_events.py   # Watch business events
python scripts/consume_cdc_raw.py     # Inspect all Redis streams

# Database migrations
cd ct_api && .venv/bin/alembic upgrade head
```

## Coding Conventions

- Python 3.12+ with modern type hints (`str | None`, not `Optional[str]`)
- Async SQLAlchemy with asyncpg for the Config API
- ibm_db (low-level) for CDC polling, ibm_db_dbi (DB-API 2.0) for lookups
- Pydantic v2 for API schemas
- React with TypeScript, TanStack Query for data fetching, Tailwind for styling
- No test framework currently in use for ct_csnx; tests are manual via Docker + DB2

## Important Notes

- The CDC service needs the Config API running to load mappings. Without it, it polls but skips all events. It retries every `MAPPING_REFRESH_INTERVAL_S` seconds.
- DB2 CDC uses SQL Replication (ASN), NOT Debezium/ASNCDC. CD tables have before/after column pairs (COL + XCOL prefix).
- The `trigger_field/trigger_from/trigger_to` columns were added to the `cdc_mappings` PostgreSQL table via direct ALTER TABLE, not Alembic. A migration file exists at `ct_api/alembic/versions/001_add_trigger_fields.py` but Alembic hasn't been formally initialized against the database.
- The `host.docker.internal` hostname in docker-compose allows containers to reach host services (API on :8001).
