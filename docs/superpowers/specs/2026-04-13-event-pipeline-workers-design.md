# Event Pipeline Workers Design

## Summary

Two new Docker services that consume business events from the Redis `ct.events` stream:

1. **ct_event_store** -- writes every event to a PostgreSQL database (`ct_events`) for audit/query
2. **ct_accumulator** -- updates running accumulator values in a PostgreSQL database (`ct_data`) based on accumulator configurations from ct-api

Both are independent Python services using separate Redis consumer groups, connecting to Cloud SQL via the Cloud SQL Python Connector.

## Architecture

```
Redis Stream (ct.events)
        |
        |--- ct_event_store (Python) ---> Cloud SQL: ct_events
        |    Consumer group: event-store     (events table)
        |    Stores all events
        |
        +--- ct_accumulator (Python) ---> Cloud SQL: ct_data
             Consumer group: accumulator     (accumulator_values table)
             Loads config from ct-api
             Updates running totals
```

All services on the same Cloud SQL instance (`csnx-test:us-central1:prodbox`), same `csnx` user.

## Service: ct_event_store

### Purpose

Store every event from the Redis stream into PostgreSQL for querying, audit trail, and historical analysis.

### Behavior

- Joins Redis stream `ct.events` as consumer group `event-store`
- For each event, parses the JSON and inserts into the `events` table
- No filtering -- all events are stored
- Acknowledges the message after successful insert

### Database: ct_events

Single table:

```sql
CREATE TABLE events (
    id SERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    event_type TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_events_event_type ON events (event_type);
CREATE INDEX idx_events_timestamp ON events (timestamp);
```

- `event_id`: the UUID from the business event
- `event_type`: extracted as a separate column for filtering
- `timestamp`: extracted as a separate column for time-range queries
- `data`: the full raw JSON event data from the queue

### Directory structure

```
ct_event_store/
    Dockerfile
    requirements.txt
    service.py          # Entry point, Redis consumer loop
    config.py           # Environment-based settings
    db.py               # Cloud SQL connection (same pattern as ct_api)
    store.py            # Insert logic
```

### Environment variables

- `REDIS_URL` (default: `redis://redis:6379`)
- `INPUT_STREAM` (default: `ct.events`)
- `CONSUMER_GROUP` (default: `event-store`)
- `CONSUMER_NAME` (default: `worker-1`)
- `CLOUD_SQL_INSTANCE` (default: `csnx-test:us-central1:prodbox`)
- `DB_NAME` (default: `ct_events`)
- `DB_USER` (default: `csnx`)
- `DB_PASSWORD` (required)
- `GOOGLE_APPLICATION_CREDENTIALS` (path to service account key)

## Service: ct_accumulator

### Purpose

Maintain running accumulator values (COUNT, SUM, AVG, MIN, MAX, LAST, DISTINCT) by processing events and upserting results into PostgreSQL.

### Behavior

1. On startup, loads accumulator configs from ct-api (`GET /api/v1/accumulators`)
2. Builds an index: event_type -> list of (accumulator, field) pairs
3. Joins Redis stream `ct.events` as consumer group `accumulator`
4. For each event:
   - Looks up matching accumulators by event_type
   - For each match, extracts the mapped field value from event data
   - Applies the `filter` expression (if set) -- skip if filter doesn't match
   - Computes group_key from `group_by` fields in the event data
   - Upserts the accumulator value in the database
5. Periodically refreshes accumulator configs from ct-api
6. Acknowledges the message after all accumulators are updated

### Accumulator operations

| Type | Upsert logic |
|------|-------------|
| COUNT | `value = value + 1` |
| SUM | `value = value + event_value` |
| AVG | `value = value + event_value, count = count + 1` (read as `value / count`) |
| MIN | `value = LEAST(value, event_value)` |
| MAX | `value = GREATEST(value, event_value)` |
| LAST | `value = event_value` |
| DISTINCT | `value = value + 1` only if event_value not seen before (track in `distinct_values` JSONB) |

### Database: ct_data

Single table:

```sql
CREATE TABLE accumulator_values (
    id SERIAL PRIMARY KEY,
    accumulator_id TEXT NOT NULL,
    group_key JSONB NOT NULL DEFAULT '{}',
    value DOUBLE PRECISION NOT NULL DEFAULT 0,
    count BIGINT NOT NULL DEFAULT 0,
    distinct_values JSONB DEFAULT '[]',
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (accumulator_id, group_key)
);

CREATE INDEX idx_accval_accumulator_id ON accumulator_values (accumulator_id);
```

- `accumulator_id`: matches the accumulator ID from ct-api config
- `group_key`: JSON object of dimension values, e.g. `{"whse": "ATL", "carrier": "FedEx"}`. Empty `{}` when no group_by.
- `value`: current running value (for AVG, this is the running sum)
- `count`: number of events processed (used for AVG computation)
- `distinct_values`: JSON array tracking seen values for DISTINCT type
- Unique constraint on `(accumulator_id, group_key)` enables upsert

### Directory structure

```
ct_accumulator/
    Dockerfile
    requirements.txt
    service.py          # Entry point, Redis consumer loop
    config.py           # Environment-based settings
    db.py               # Cloud SQL connection
    accumulator.py      # Accumulator update logic + upsert
    mapping_loader.py   # Load accumulator configs from ct-api
```

### Environment variables

- `REDIS_URL` (default: `redis://redis:6379`)
- `INPUT_STREAM` (default: `ct.events`)
- `CONSUMER_GROUP` (default: `accumulator`)
- `CONSUMER_NAME` (default: `worker-1`)
- `CT_API_URL` (default: `http://ct-api:8001/api/v1`)
- `MAPPING_REFRESH_INTERVAL_S` (default: `30`)
- `CLOUD_SQL_INSTANCE` (default: `csnx-test:us-central1:prodbox`)
- `DB_NAME` (default: `ct_data`)
- `DB_USER` (default: `csnx`)
- `DB_PASSWORD` (required)
- `GOOGLE_APPLICATION_CREDENTIALS` (path to service account key)

## Accumulator model change (ct_api)

### Current model

```python
source_field: str | None  # single field from a single (implicit) event type
```

### New model

Replace `source_field` with `event_sources` -- a JSON list of `{event_type, field}` objects:

```python
event_sources: list[dict]  # JSON column, default []
```

Example value:
```json
[
  {"event_type": "pick", "field": "pick_qty"},
  {"event_type": "Pallet Received", "field": "pallet_qty"}
]
```

### Migration

- Add `event_sources` column (JSON, default `[]`)
- Drop `source_field` column
- Update Pydantic schemas (AccumulatorCreate, AccumulatorUpdate, AccumulatorResponse)
- Update API routes if needed

### API response example

```json
{
  "id": "total_picks",
  "display_name": "Total Picks",
  "type": "SUM",
  "event_sources": [
    {"event_type": "pick", "field": "pick_qty"},
    {"event_type": "Pallet Received", "field": "pallet_qty"}
  ],
  "filter": "",
  "group_by": ["whse"],
  "created_at": "2026-04-13T12:00:00Z",
  "updated_at": null
}
```

## Docker additions

### docker-compose.yml

Two new services added:

```yaml
ct-event-store:
  build: ./ct_event_store
  depends_on:
    redis:
      condition: service_healthy
  environment:
    REDIS_URL: redis://redis:6379
    INPUT_STREAM: ct.events
    CLOUD_SQL_INSTANCE: csnx-test:us-central1:prodbox
    DB_NAME: ct_events
    DB_USER: csnx
    DB_PASSWORD: ${DB_PASSWORD}
    GOOGLE_APPLICATION_CREDENTIALS: /app/credentials.json
  volumes:
    - ./csnx-test-42670ac109b3.json:/app/credentials.json:ro
  restart: unless-stopped

ct-accumulator:
  build: ./ct_accumulator
  depends_on:
    redis:
      condition: service_healthy
    ct-api:
      condition: service_healthy
  environment:
    REDIS_URL: redis://redis:6379
    INPUT_STREAM: ct.events
    CT_API_URL: http://ct-api:8001/api/v1
    CLOUD_SQL_INSTANCE: csnx-test:us-central1:prodbox
    DB_NAME: ct_data
    DB_USER: csnx
    DB_PASSWORD: ${DB_PASSWORD}
    GOOGLE_APPLICATION_CREDENTIALS: /app/credentials.json
  volumes:
    - ./csnx-test-42670ac109b3.json:/app/credentials.json:ro
  restart: unless-stopped
```

## Redis Consumer Groups

Both services use Redis consumer groups on the same stream. This means:

- Each service gets its own copy of every message (independent consumption)
- Within a consumer group, messages are distributed across consumers (scalable)
- Messages are acknowledged after processing (at-least-once delivery)
- Pending messages are re-delivered if a consumer crashes

The CDC service continues to use `XADD` (no consumer group on the producer side). The two new services each create their consumer group on first startup if it doesn't exist.

## New files summary

| File | Purpose |
|------|---------|
| `ct_event_store/Dockerfile` | Python 3.12 container |
| `ct_event_store/requirements.txt` | redis, cloud-sql-python-connector, asyncpg, psycopg2-binary |
| `ct_event_store/service.py` | Redis consumer loop + event insertion |
| `ct_event_store/config.py` | Environment settings |
| `ct_event_store/db.py` | Cloud SQL connection |
| `ct_event_store/store.py` | Insert logic |
| `ct_accumulator/Dockerfile` | Python 3.12 container |
| `ct_accumulator/requirements.txt` | redis, requests, cloud-sql-python-connector, asyncpg, psycopg2-binary |
| `ct_accumulator/service.py` | Redis consumer loop + accumulator processing |
| `ct_accumulator/config.py` | Environment settings |
| `ct_accumulator/db.py` | Cloud SQL connection |
| `ct_accumulator/accumulator.py` | Upsert logic per accumulator type |
| `ct_accumulator/mapping_loader.py` | Load configs from ct-api |

## Files modified

| File | Change |
|------|--------|
| `docker-compose.yml` | Add ct-event-store and ct-accumulator services |
| `ct_api/app/models/accumulator.py` | Replace `source_field` with `event_sources` (JSON) |
| `ct_api/app/schemas/accumulator.py` | Update Pydantic schemas for event_sources |
