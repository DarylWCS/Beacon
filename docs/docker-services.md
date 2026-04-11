# Control Tower -- Docker Services Guide

This document describes each container in the Docker Compose stack, its role in the CDC event pipeline, and how to configure it.

## Data Flow Overview

```
DB2 (CSNXCQA)                         Host Services
  ASN Capture                          ┌─────────────────┐
  CD Tables (CSNX_CDC)                 │  Config API      │
       │                               │  (ct_api :8001)  │
       │ SQL polling                   └────────┬─────────┘
       │                                        │ GET /api/v1/cdc-mappings
       ▼                                        │
┌─────────────┐    ┌──────────┐    ┌────────────▼────────┐
│ cdc-poller  │──▶│  redis   │──▶│    transformer      │
│             │    │          │    │                      │
│ CD tables   │    │ cdc.csnx │    │ Applies mappings,   │
│ → Debezium  │    │  .*      │    │ filters, lookups    │
│   format    │    │ streams  │    │                      │
└─────────────┘    │          │    └──────────┬───────────┘
                   │          │               │
  ┌────────────────│          │◀──────────────┘
  │                │ ct.events│
  ▼                │ stream   │
Pipeline Worker    └──────────┘
(ct_consume)
```

---

## Services

### 1. redis

**Role:** Message broker and stream store. Hosts Redis Streams used as the event transport between services. Replaces Kafka + Zookeeper with a single lightweight container.

Two categories of streams:

- **CDC streams** (`cdc.csnx.CSNX.*`) -- raw change events from the CDC poller, one stream per source table.
- **Output stream** (`ct.events`) -- normalized events produced by the transformer and consumed by the pipeline worker.

| Setting | Value |
|---------|-------|
| Image | `redis:7-alpine` |
| Port | `6379` |
| Depends on | nothing |
| Persistence | AOF (append-only file) via `--appendonly yes` |
| Volume | `redis-data` (persists across restarts) |
| Health check | `redis-cli ping` |

**Streams Created Automatically:**

| Stream | Producer | Consumer |
|--------|----------|----------|
| `cdc.csnx.CSNX.SCWT_TASK` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ITEM_MOVEMENT` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ADJUSTMENT` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ASSIGN_DETAIL` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ASSIGN_HEADER` | cdc-poller | transformer |
| `ct.events` | transformer | pipeline worker |

**Useful Commands:**

```bash
# List all streams
docker compose exec redis redis-cli KEYS 'cdc.csnx.*'

# Check stream length
docker compose exec redis redis-cli XLEN cdc.csnx.CSNX.SCWT_TASK

# Read last 5 entries from a stream
docker compose exec redis redis-cli XREVRANGE cdc.csnx.CSNX.SCWT_TASK + - COUNT 5

# Check consumer group status
docker compose exec redis redis-cli XINFO GROUPS cdc.csnx.CSNX.SCWT_TASK

# Monitor all commands in real time
docker compose exec redis redis-cli MONITOR
```

---

### 2. cdc-poller

**Role:** Reads change data from DB2 SQL Replication CD tables and publishes Debezium-format JSON events to Redis Streams. This replaces a traditional Debezium Connect deployment because the DB2 environment uses SQL Replication (ASN) with before/after image CD tables, which is not compatible with Debezium's built-in DB2 connector.

| Setting | Value |
|---------|-------|
| Build context | `ct_csnx/Dockerfile.poller` |
| Entrypoint | `python cdc_poller.py` |
| Depends on | `redis` (healthy) |
| Source code | `ct_csnx/cdc_poller.py` |

**How It Works:**

1. Connects to DB2 and sets isolation level to `UR` (uncommitted read) to avoid lock contention with the ASN capture agent.
2. Queries `ASN.IBMSNAP_REGISTER` to discover which CD table corresponds to each source table (e.g., `SCWT_TASK` -> `CSNX_CDC.CD_TASK`).
3. Introspects column metadata from `SYSCAT.COLUMNS` to identify before-image (`X`-prefixed) and after-image columns.
4. Initializes offsets to the latest `IBMSNAP_COMMITSEQ` in each CD table so only new changes are captured.
5. Polls each CD table every `CDC_POLL_INTERVAL_S` seconds for rows with a `COMMITSEQ` greater than the last processed.
6. Converts each CD row into a Debezium-format envelope (`op`, `before`, `after`, `source`) and publishes to the corresponding Redis Stream via `XADD`.

**Environment Variables:**

| Variable | Description | Example |
|----------|-------------|---------|
| `DB2_DSN` | IBM DB2 connection string | `DATABASE=CSNXCQA;HOSTNAME=34.60.17.146;PORT=50000;PROTOCOL=TCPIP;UID=db2inst1;PWD=WC55pwd1` |
| `REDIS_URL` | Redis connection URL | `redis://redis:6379` |
| `STREAM_PREFIX` | Prefix for CDC Redis Streams | `cdc.csnx` |
| `CDC_CONTROL_SCHEMA` | DB2 schema containing ASN control tables (`IBMSNAP_REGISTER`, etc.) | `ASN` |
| `CDC_SOURCE_TABLES` | Comma-separated `SCHEMA.TABLE` list of tables to capture | `CSNX.SCWT_TASK,...` |
| `CDC_POLL_INTERVAL_S` | Seconds between polling cycles | `1.0` |

**Output Event Format:**

Each event is stored as a single `data` field in the Redis Stream entry, containing a JSON object matching the Debezium envelope structure:

```json
{
  "op": "u",
  "before": {"TASK_ID": 100, "TASK_STATUS": "A", ...},
  "after":  {"TASK_ID": 100, "TASK_STATUS": "C", ...},
  "source": {"schema": "CSNX", "table": "SCWT_TASK", "ts_ms": 1712808000000},
  "ts_ms": 1712808000000
}
```

Operation codes: `c` = insert, `u` = update, `d` = delete.

**DB2 Prerequisites:**

- ASN capture must be enabled and running on the DB2 instance.
- CD tables must exist in the `CSNX_CDC` schema (registered via `ASN.IBMSNAP_REGISTER`).
- The DB2 user must have `SELECT` access on the CD tables, `ASN.IBMSNAP_REGISTER`, and `SYSCAT.COLUMNS`.
- DB2 must be reachable from the Docker host on port 50000.

---

### 3. transformer

**Role:** Consumes raw CDC events from the `cdc.csnx.*` Redis Streams, applies configurable mapping rules (field mappings, transforms, computed fields, row filters, lookups), and produces normalized CT events to the `ct.events` stream.

| Setting | Value |
|---------|-------|
| Build context | `ct_csnx/Dockerfile` |
| Entrypoint | `python service.py` |
| Depends on | `redis` (healthy) |
| Source code | `ct_csnx/service.py`, `ct_csnx/transformer.py`, `ct_csnx/mapping_loader.py`, `ct_csnx/lookup_executor.py` |

**How It Works:**

1. On startup, fetches active CDC mapping configurations from the Config API (`GET /api/v1/cdc-mappings?active=true`).
2. Discovers all `cdc.csnx.*` Redis Streams and creates a consumer group on each.
3. Re-discovers streams every 30 seconds to pick up new tables without restart.
4. For each incoming CDC event (via `XREADGROUP`):
   - Extracts the source schema, table, and operation from the Debezium envelope.
   - Looks up matching CDC mapping(s) by (schema, table, operation).
   - Applies **row filter** -- evaluates a Python expression against the row data; skips the event if false.
   - Checks **change columns** (UPDATE only) -- skips if none of the specified columns actually changed.
   - Maps **source columns to target fields** with optional transforms (e.g., `float(value)`, `value == 'Y'`).
   - Evaluates **computed fields** -- expressions that combine multiple columns (e.g., `ORIGIN + ' -> ' + DEST`).
   - Executes **lookups** -- queries related DB2 tables to enrich the event with additional fields.
5. Produces the normalized event to the `ct.events` stream via `XADD`.
6. Acknowledges the source message via `XACK`.
7. Refreshes CDC mappings from the API every `MAPPING_REFRESH_INTERVAL_S` seconds.

**Environment Variables:**

| Variable | Description | Example |
|----------|-------------|---------|
| `CT_API_URL` | Config API base URL | `http://host.docker.internal:8001/api/v1` |
| `REDIS_URL` | Redis connection URL | `redis://redis:6379` |
| `STREAM_PREFIX` | Prefix for CDC streams to consume | `cdc.csnx` |
| `OUTPUT_STREAM` | Stream to produce normalized events to | `ct.events` |
| `CONSUMER_GROUP` | Redis consumer group name | `ct-csnx-transformer` |
| `MAPPING_REFRESH_INTERVAL_S` | How often to reload mappings from the API (seconds) | `30` |
| `DB2_DSN` | DB2 connection string for lookup queries (optional) | `DATABASE=CSNXCQA;HOSTNAME=...` |

**Notes:**
- The `extra_hosts` entry maps `host.docker.internal` to the Docker host, allowing the container to reach the Config API running on the host machine.
- CDC mappings are managed through the Config UI at `http://localhost:5173/cdc-mappings`.
- If `DB2_DSN` is not set, lookup-based enrichment is skipped silently.
- Consumer groups ensure at-least-once delivery -- if the transformer crashes, unacknowledged messages are redelivered on restart.

---

## Host Services (Not Containerized)

These services run on the host machine during local development:

### Config API (ct_api)

FastAPI application serving all Control Tower configuration (event types, accumulators, metrics, CDC mappings, entity trackers).

```bash
cd ct_api && .venv/bin/uvicorn app.main:app --port 8001
```

Requires the Cloud SQL Auth Proxy for database access:

```bash
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
```

### Config UI (ct_config)

React/TypeScript SPA for managing configuration.

```bash
cd ct_config && npm run dev    # port 5173
```

### Pipeline Worker (ct_consume)

Consumes normalized events from `ct.events`, updates accumulators, evaluates metric formulae.

```bash
cd ct_consume && python main.py
```

---

## Startup Order

```bash
# 1. Start infrastructure + services
docker compose up -d --build

# 2. Start host services (in separate terminals)
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
cd ct_api && .venv/bin/uvicorn app.main:app --port 8001
cd ct_config && npm run dev
cd ct_consume && python main.py
```

The Docker Compose dependency chain ensures correct startup:

```
redis (waits for healthy)  ->  cdc-poller
                           ->  transformer
```

---

## Monitoring and Troubleshooting

### Check container status

```bash
docker compose ps
```

### View logs

```bash
docker compose logs -f cdc-poller      # CDC polling activity
docker compose logs -f transformer     # Event transformation
docker compose logs -f redis           # Redis activity
```

### Watch raw CDC events

```bash
python scripts/consume_cdc_raw.py
```

### Watch normalized events

```bash
python scripts/consume_ct_events.py
```

### Inspect Redis Streams directly

```bash
# Stream lengths
docker compose exec redis redis-cli XLEN cdc.csnx.CSNX.SCWT_TASK
docker compose exec redis redis-cli XLEN ct.events

# Consumer group lag (pending messages)
docker compose exec redis redis-cli XINFO GROUPS cdc.csnx.CSNX.SCWT_TASK

# Read recent entries
docker compose exec redis redis-cli XREVRANGE cdc.csnx.CSNX.SCWT_TASK + - COUNT 3
```

### Adding New Tables

1. Enable ASN capture on the DB2 table and verify the CD table exists in `CSNX_CDC`.
2. Add the table to the `CDC_SOURCE_TABLES` environment variable in the `cdc-poller` service.
3. Restart the cdc-poller: `docker compose restart cdc-poller`.
4. Create a CDC Mapping in the Config UI (`/cdc-mappings/new`) to define how the table's changes map to CT events.
5. The transformer automatically discovers new streams every 30 seconds and creates consumer groups on them.
