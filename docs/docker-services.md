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
│ cdc-poller  │──▶│  kafka   │──▶│    transformer      │
│             │    │          │    │                      │
│ CD tables   │    │ cdc.csnx │    │ Applies mappings,   │
│ → Debezium  │    │  .*      │    │ filters, lookups    │
│   format    │    │          │    │                      │
└─────────────┘    │          │    └──────────┬───────────┘
                   │          │               │
  ┌────────────────│          │◀──────────────┘
  │                │ ct.events│
  ▼                │          │
Pipeline Worker    └──────────┘
(ct_consume)            │
                        │
                   ┌────▼─────┐
                   │zookeeper │
                   └──────────┘
```

---

## Services

### 1. zookeeper

**Role:** Coordination service for the Kafka broker. Manages broker metadata, topic configuration, and leader election.

| Setting | Value |
|---------|-------|
| Image | `confluentinc/cp-zookeeper:7.6.0` |
| Port | `2181` |
| Depends on | nothing |

**Environment Variables:**

| Variable | Description | Default |
|----------|-------------|---------|
| `ZOOKEEPER_CLIENT_PORT` | Port for client connections | `2181` |

**Notes:**
- No persistent data volume is configured -- state is lost on container removal (acceptable for local dev).
- In production, Kafka 3.x+ supports KRaft mode which eliminates the Zookeeper dependency.

---

### 2. kafka

**Role:** Message broker. Hosts two categories of Kafka topics:

- **CDC topics** (`cdc.csnx.CSNX.*`) -- raw change events from the CDC poller, one topic per source table.
- **Output topic** (`ct.events`) -- normalized events produced by the transformer and consumed by the pipeline worker.

| Setting | Value |
|---------|-------|
| Image | `confluentinc/cp-kafka:7.6.0` |
| Ports | `9092` (host access), `29092` (inter-container) |
| Depends on | `zookeeper` |
| Health check | Lists topics via `kafka-topics` CLI |

**Environment Variables:**

| Variable | Description | Default |
|----------|-------------|---------|
| `KAFKA_BROKER_ID` | Unique broker identifier | `1` |
| `KAFKA_ZOOKEEPER_CONNECT` | Zookeeper connection string | `zookeeper:2181` |
| `KAFKA_ADVERTISED_LISTENERS` | Listener addresses for internal and host access | `PLAINTEXT://kafka:29092,HOST://localhost:9092` |
| `KAFKA_AUTO_CREATE_TOPICS_ENABLE` | Allow topics to be created on first produce | `true` |
| `KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR` | Replication factor (1 for single-broker dev) | `1` |

**Topics Created Automatically:**

| Topic | Producer | Consumer |
|-------|----------|----------|
| `cdc.csnx.CSNX.SCWT_TASK` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ITEM_MOVEMENT` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ADJUSTMENT` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ASSIGN_DETAIL` | cdc-poller | transformer |
| `cdc.csnx.CSNX.SCWT_ASSIGN_HEADER` | cdc-poller | transformer |
| `ct.events` | transformer | pipeline worker |

**Useful Commands:**

```bash
# List all topics
docker compose exec kafka kafka-topics --bootstrap-server localhost:9092 --list

# Consume raw events from a topic
docker compose exec kafka kafka-console-consumer \
  --bootstrap-server localhost:9092 \
  --topic cdc.csnx.CSNX.SCWT_TASK \
  --from-beginning --max-messages 5
```

---

### 3. cdc-poller

**Role:** Reads change data from DB2 SQL Replication CD tables and publishes Debezium-format JSON events to Kafka. This replaces a traditional Debezium Connect deployment because the DB2 environment uses SQL Replication (ASN) with before/after image CD tables, which is not compatible with Debezium's built-in DB2 connector.

| Setting | Value |
|---------|-------|
| Build context | `ct_csnx/Dockerfile.poller` |
| Entrypoint | `python cdc_poller.py` |
| Depends on | `kafka` (healthy) |
| Source code | `ct_csnx/cdc_poller.py` |

**How It Works:**

1. Connects to DB2 and sets isolation level to `UR` (uncommitted read) to avoid lock contention with the ASN capture agent.
2. Queries `ASN.IBMSNAP_REGISTER` to discover which CD table corresponds to each source table (e.g., `SCWT_TASK` -> `CSNX_CDC.CD_TASK`).
3. Introspects column metadata from `SYSCAT.COLUMNS` to identify before-image (`X`-prefixed) and after-image columns.
4. Initializes offsets to the latest `IBMSNAP_COMMITSEQ` in each CD table so only new changes are captured.
5. Polls each CD table every `CDC_POLL_INTERVAL_S` seconds for rows with a `COMMITSEQ` greater than the last processed.
6. Converts each CD row into a Debezium-format envelope (`op`, `before`, `after`, `source`) and publishes to the corresponding Kafka topic.

**Environment Variables:**

| Variable | Description | Example |
|----------|-------------|---------|
| `DB2_DSN` | IBM DB2 connection string | `DATABASE=CSNXCQA;HOSTNAME=34.60.17.146;PORT=50000;PROTOCOL=TCPIP;UID=db2inst1;PWD=WC55pwd1` |
| `KAFKA_BOOTSTRAP_SERVERS` | Kafka broker address (use internal Docker address) | `kafka:29092` |
| `KAFKA_TOPIC_PREFIX` | Prefix for CDC Kafka topics | `cdc.csnx` |
| `CDC_CONTROL_SCHEMA` | DB2 schema containing ASN control tables (`IBMSNAP_REGISTER`, etc.) | `ASN` |
| `CDC_SOURCE_TABLES` | Comma-separated `SCHEMA.TABLE` list of tables to capture | `CSNX.SCWT_TASK,...` |
| `CDC_POLL_INTERVAL_S` | Seconds between polling cycles | `1.0` |

**Output Event Format:**

Each event is a JSON object matching the Debezium envelope structure:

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

### 4. transformer

**Role:** Consumes raw CDC events from the `cdc.csnx.*` Kafka topics, applies configurable mapping rules (field mappings, transforms, computed fields, row filters, lookups), and produces normalized CT events to the `ct.events` topic.

| Setting | Value |
|---------|-------|
| Build context | `ct_csnx/Dockerfile` |
| Entrypoint | `python service.py` |
| Depends on | `kafka` (healthy) |
| Source code | `ct_csnx/service.py`, `ct_csnx/transformer.py`, `ct_csnx/mapping_loader.py`, `ct_csnx/lookup_executor.py` |

**How It Works:**

1. On startup, fetches active CDC mapping configurations from the Config API (`GET /api/v1/cdc-mappings?active=true`).
2. Subscribes to all `cdc.csnx.*` Kafka topics via pattern matching.
3. For each incoming CDC event:
   - Extracts the source schema, table, and operation from the Debezium envelope.
   - Looks up matching CDC mapping(s) by (schema, table, operation).
   - Applies **row filter** -- evaluates a Python expression against the row data; skips the event if false.
   - Checks **change columns** (UPDATE only) -- skips if none of the specified columns actually changed.
   - Maps **source columns to target fields** with optional transforms (e.g., `float(value)`, `value == 'Y'`).
   - Evaluates **computed fields** -- expressions that combine multiple columns (e.g., `ORIGIN + ' -> ' + DEST`).
   - Executes **lookups** -- queries related DB2 tables to enrich the event with additional fields.
4. Produces the normalized event to the `ct.events` topic.
5. Refreshes CDC mappings from the API every `MAPPING_REFRESH_INTERVAL_S` seconds to pick up configuration changes without restart.

**Environment Variables:**

| Variable | Description | Example |
|----------|-------------|---------|
| `CT_API_URL` | Config API base URL | `http://host.docker.internal:8001/api/v1` |
| `KAFKA_BOOTSTRAP_SERVERS` | Kafka broker address | `kafka:29092` |
| `KAFKA_CDC_TOPICS` | Topic pattern to subscribe to | `cdc.csnx.*` |
| `KAFKA_OUTPUT_TOPIC` | Topic to produce normalized events to | `ct.events` |
| `KAFKA_GROUP_ID` | Kafka consumer group ID | `ct-csnx-transformer` |
| `MAPPING_REFRESH_INTERVAL_S` | How often to reload mappings from the API (seconds) | `30` |
| `DB2_DSN` | DB2 connection string for lookup queries (optional) | `DATABASE=CSNXCQA;HOSTNAME=...` |

**Notes:**
- The `extra_hosts` entry maps `host.docker.internal` to the Docker host, allowing the container to reach the Config API running on the host machine.
- CDC mappings are managed through the Config UI at `http://localhost:5173/cdc-mappings`.
- If `DB2_DSN` is not set, lookup-based enrichment is skipped silently.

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
zookeeper  ->  kafka (waits for healthy)  ->  cdc-poller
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
docker compose logs -f kafka           # Broker activity
```

### Watch raw CDC events

```bash
python scripts/consume_cdc_raw.py
```

### Watch normalized events

```bash
python scripts/consume_ct_events.py
```

### Adding New Tables

1. Enable ASN capture on the DB2 table and verify the CD table exists in `CSNX_CDC`.
2. Add the table to the `CDC_SOURCE_TABLES` environment variable in the `cdc-poller` service.
3. Restart the cdc-poller: `docker compose restart cdc-poller`.
4. Create a CDC Mapping in the Config UI (`/cdc-mappings/new`) to define how the table's changes map to CT events.
5. The transformer automatically picks up new mappings on its next refresh cycle.
