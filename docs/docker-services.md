# Control Tower -- Docker Services Guide

This document describes each container in the Docker Compose stack, its role in the business event pipeline, and how to configure it.

## Data Flow Overview

```
DB2 (CSNXCQA)                         Host Services
  ASN Capture                          ┌─────────────────┐
  CD Tables (CSNX_CDC)                 │  Config API      │
       │                               │  (ct_api :8001)  │
       │ SQL polling                   └────────┬─────────┘
       │                                        │ GET /api/v1/cdc-mappings
       ▼                                        │
┌──────────────────────────────────────────────▼──────────┐
│                     cdc-service                          │
│                                                          │
│  1. Polls CD tables for new changes                     │
│  2. Looks up CDC mappings (with trigger conditions)     │
│  3. Evaluates triggers: what changed? from→to?          │
│  4. Applies field mappings, transforms, lookups         │
│  5. Publishes business events to Redis Stream           │
│                                                          │
└──────────────────────────┬───────────────────────────────┘
                           │ business events
                           ▼
                    ┌──────────────┐
                    │    redis     │
                    │              │
                    │  ct.events   │
                    │  stream      │
                    └──────┬───────┘
                           │
              ┌────────────┼────────────┐
              ▼            ▼            ▼
        Pipeline      Other         Monitoring
        Worker       Systems       Scripts
       (ct_consume)  (interfaces)
```

---

## Services

### 1. redis

**Role:** Message broker and stream store. Hosts the `ct.events` Redis Stream containing business events consumed by the pipeline worker and any other downstream systems.

| Setting | Value |
|---------|-------|
| Image | `redis:7-alpine` |
| Port | `6379` |
| Persistence | AOF (append-only file) via `--appendonly yes` |
| Volume | `redis-data` (persists across restarts) |
| Health check | `redis-cli ping` |

**Useful Commands:**

```bash
# Check stream length
docker compose exec redis redis-cli XLEN ct.events

# Read last 5 business events
docker compose exec redis redis-cli XREVRANGE ct.events + - COUNT 5

# Monitor all commands in real time
docker compose exec redis redis-cli MONITOR
```

---

### 2. cdc-service

**Role:** The core pipeline service. Polls DB2 SQL Replication CD tables for changes, evaluates trigger conditions and CDC mapping rules, enriches with DB2 lookups, and publishes business events directly to the `ct.events` Redis Stream.

This is a single service that combines CDC polling, event mapping, and enrichment -- there are no intermediate raw event streams.

| Setting | Value |
|---------|-------|
| Build context | `ct_csnx/Dockerfile` |
| Entrypoint | `python service.py` |
| Depends on | `redis` (healthy) |
| Source code | `ct_csnx/service.py`, `ct_csnx/transformer.py`, `ct_csnx/mapping_loader.py`, `ct_csnx/lookup_executor.py` |

**How It Works:**

1. Connects to DB2 with isolation level `UR` (uncommitted read) to avoid lock contention.
2. Queries `ASN.IBMSNAP_REGISTER` to discover CD tables for each configured source table.
3. Initializes offsets to the latest `IBMSNAP_COMMITSEQ` so only new changes are captured.
4. Fetches active CDC mappings from the Config API (refreshes every `MAPPING_REFRESH_INTERVAL_S` seconds).
5. Polls each CD table every `CDC_POLL_INTERVAL_S` seconds. For each new row:
   - Builds before/after images from the CD table's `X`-prefixed and regular columns.
   - Looks up matching CDC mappings by (schema, table, operation).
   - **Evaluates trigger conditions** -- checks if the specified field changed to/from the expected values.
   - Applies change_columns filter, row filter, field mappings, computed fields, and DB2 lookups.
   - Publishes the resulting business event to the `ct.events` Redis Stream.

**Environment Variables:**

| Variable | Description | Example |
|----------|-------------|---------|
| `DB2_DSN` | IBM DB2 connection string | `DATABASE=CSNXCQA;HOSTNAME=34.60.17.146;PORT=50000;...` |
| `REDIS_URL` | Redis connection URL | `redis://redis:6379` |
| `OUTPUT_STREAM` | Redis Stream for business events | `ct.events` |
| `CT_API_URL` | Config API base URL | `http://host.docker.internal:8001/api/v1` |
| `CDC_CONTROL_SCHEMA` | DB2 schema for ASN control tables | `ASN` |
| `CDC_SOURCE_TABLES` | Comma-separated `SCHEMA.TABLE` list | `CSNX.SCWT_TASK,...` |
| `CDC_POLL_INTERVAL_S` | Seconds between polling cycles | `1.0` |
| `MAPPING_REFRESH_INTERVAL_S` | Seconds between mapping reloads | `30` |

**Business Event Format:**

```json
{
  "event_type": "task_completed",
  "event_id": "a1b2c3d4-...",
  "timestamp": "2026-04-11T13:24:55Z",
  "source": "csnx.scwt_task",
  "data": {
    "task_id": 110249212,
    "employee_code": "DJF",
    "complete_date": "2026-04-11",
    "pallet_qty": 10
  }
}
```

**Trigger Conditions:**

Each CDC mapping can optionally define a trigger condition:
- `trigger_field` -- the DB2 column to watch
- `trigger_from` -- the before value (null = any)
- `trigger_to` -- the after value (null = any)

Example: SCWT_TASK with `trigger_field=TASK_STATUS, trigger_to=C` only fires when TASK_STATUS changes **to** `C` (completed).

Multiple mappings per table with different triggers allow different business events from the same table:

| trigger_field | trigger_to | Event Type |
|---|---|---|
| TASK_STATUS | R | `task_ready` |
| TASK_STATUS | A | `task_assigned` |
| TASK_STATUS | S | `task_started` |
| TASK_STATUS | C | `task_completed` |

---

## Host Services (Not Containerized)

### Config API (ct_api)

```bash
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
cd ct_api && .venv/bin/uvicorn app.main:app --port 8001
```

### Config UI (ct_config)

```bash
cd ct_config && npm run dev    # port 5173
```

### Pipeline Worker (ct_consume)

```bash
cd ct_consume && python main.py
```

---

## Startup Order

```bash
# 1. Start infrastructure + service
docker compose up -d --build

# 2. Start host services (in separate terminals)
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
cd ct_api && .venv/bin/uvicorn app.main:app --port 8001
cd ct_config && npm run dev
cd ct_consume && python main.py
```

Dependency chain: `redis (healthy) → cdc-service`

---

## Monitoring and Troubleshooting

```bash
# Container status
docker compose ps

# Service logs
docker compose logs -f cdc-service

# Watch business events
python scripts/consume_ct_events.py

# Inspect all Redis streams
python scripts/consume_cdc_raw.py

# Stream length
docker compose exec redis redis-cli XLEN ct.events
```

### Adding New Tables

1. Enable ASN capture on the DB2 table and verify the CD table exists in `CSNX_CDC`.
2. Add the table to `CDC_SOURCE_TABLES` in docker-compose and restart: `docker compose restart cdc-service`.
3. Create CDC Mapping(s) in the Config UI (`/cdc-mappings/new`) with appropriate trigger conditions.
4. The service picks up new mappings on its next refresh cycle.
