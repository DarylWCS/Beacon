# ClickHouse Event Listener — Design

**Status:** Draft
**Date:** 2026-05-12
**Owner:** Daryl
**Related:** `2026-05-05-event-store-snowflake-design.md`, `ct_event_store/`

## Goal

Add a third Redis-stream consumer to `ct_event_store` that persists every event in `ct.events` into a ClickHouse Cloud database, alongside the existing Postgres and Snowflake listeners. The purpose is to evaluate ClickHouse as a target for analytical queries against the event stream — A/B comparison against Snowflake on the same data is a primary goal.

## Non-goals

- Replacing Snowflake or Postgres. All three sinks coexist.
- Fan-out from a single container to multiple sinks. Each sink runs as its own container so a slow/failing sink doesn't back-pressure the others.
- Flattening event payloads into typed columns. We store the full event JSON, mirroring the Snowflake schema, so the eval is apples-to-apples.
- Stronger-than-eventual deduplication. ReplacingMergeTree-on-merge is sufficient for an evaluation; we can revisit if ClickHouse becomes a primary store.

## Architecture

```
                            ┌─→ ct-event-store-postgres   (group: event-store)
ct.events (Redis stream) ───┼─→ ct-event-store-snowflake  (group: event-store-snowflake)
                            └─→ ct-event-store-clickhouse (group: event-store-clickhouse)  ← NEW
```

The new listener reuses everything in `ct_event_store`:

- The service loop in `service.py` (`xreadgroup` → buffer → flush → `XACK`).
- The `EventBuffer` (size + time thresholds).
- The `EventSink` protocol in `sinks/base.py`.
- The container image (same Dockerfile, same entrypoint).

The only code additions are `sinks/clickhouse.py`, a `clickhouse` branch in `_build_sink()`, new env vars in `config.py`, and the `clickhouse-connect` dependency.

Each listener has its own Redis consumer group, so every event is delivered to every sink independently. A failure or backlog in one listener does not affect the others.

## ClickHouse Schema

Database: `ct_events` (configurable). Table: `events`.

```sql
CREATE TABLE IF NOT EXISTS events (
  event_id     String,
  event_type   LowCardinality(String),
  timestamp    DateTime64(3),
  source       LowCardinality(Nullable(String)),
  data         String,                              -- raw event JSON
  ingested_at  DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(timestamp)
ORDER BY (event_type, timestamp, event_id);
```

**Design notes**

- Column set mirrors the Snowflake `events` table so queries can be ported with minimal change.
- `data` is stored as `String` (raw JSON), not the native `JSON` type. Keeps the eval comparable to Snowflake's `VARIANT` and avoids a moving-target type. Use `JSONExtract*` functions in queries.
- `LowCardinality(String)` on `event_type` and `source` because they have a small, stable cardinality (handful of CDC mappings × handful of source tables).
- `ReplacingMergeTree(ingested_at)` collapses duplicate `event_id`s on background merge. Queries that require point-in-time uniqueness should use `FINAL` or `argMax(..., ingested_at) GROUP BY event_id`.
- Partition by month to keep parts manageable; ORDER BY puts `event_type` first for typical "events of type X over time" queries.

## Sink Contract & Batching

`ClickHouseSink` implements the existing `EventSink` protocol:

| Method | Behavior |
|---|---|
| `__init__(config)` | Constructs a `clickhouse_connect` client. No I/O beyond TCP/TLS connect. |
| `ensure_ready()` | Issues `CREATE DATABASE IF NOT EXISTS …`, then `CREATE TABLE IF NOT EXISTS events …` with the schema above. Idempotent. Called once at startup. |
| `write_batch(events)` | One `client.insert("events", rows, column_names=[...])` call per batch. Raises on failure. |
| `close()` | Closes the client. Idempotent. |

**Row construction inside `write_batch`:**

```python
rows = [
    (
        e["event_id"],
        e["event_type"],
        e["timestamp"],          # ISO 8601 string; clickhouse-connect parses to DateTime64
        e.get("source"),         # None → SQL NULL (column is Nullable)
        json.dumps(e),           # full event as JSON string in `data`
    )
    for e in events
]
client.insert("events", rows,
              column_names=["event_id", "event_type", "timestamp", "source", "data"])
```

`ingested_at` is filled by the table default (`now()`), so we don't send it.

The existing `EventBuffer` (default `BATCH_SIZE=500`, `FLUSH_INTERVAL_S=10`) drives this — the sink itself is stateless beyond its connection.

## Idempotency & Delivery Semantics

The Redis stream is the source of truth. On successful `write_batch`, the service `XACK`s every `msg_id`; on failure, it leaves them un-acked and Redis redelivers on the next iteration. This is identical to the Snowflake listener.

ClickHouse-side dedup relies on `ReplacingMergeTree(ingested_at)`: the engine keeps the highest `ingested_at` per `event_id` during background merges. Until a merge runs, duplicates are visible — queries that care must use `FINAL` or `argMax`.

**Why this is acceptable for an eval:**

- Redelivery is rare (only on container crash or transient ClickHouse failure mid-batch).
- The Snowflake listener gives us a synchronous-MERGE'd source of truth for any analyst who needs strict uniqueness today.
- If ClickHouse becomes primary later, we can revisit with `CollapsingMergeTree` or an explicit pre-check.

## Configuration

New env vars added to `ct_event_store/config.py`:

| Variable | Default | Notes |
|---|---|---|
| `CLICKHOUSE_HOST` | *(required)* | ClickHouse Cloud hostname, e.g. `abc123.us-east-1.aws.clickhouse.cloud` |
| `CLICKHOUSE_PORT` | `8443` | HTTPS port |
| `CLICKHOUSE_USER` | *(required)* | Service user |
| `CLICKHOUSE_PASSWORD` | *(required)* | Service user password |
| `CLICKHOUSE_DATABASE` | `ct_events` | Database name |
| `CLICKHOUSE_SECURE` | `true` | Use TLS (always true for Cloud) |

`ct_event_store/requirements.txt` gains `clickhouse-connect`. No new file mounts needed (unlike Snowflake's key file).

## Deployment

Add to `docker-compose.yml`:

```yaml
ct-event-store-clickhouse:
  build:
    context: ./ct_event_store
    dockerfile: Dockerfile
  depends_on:
    redis:
      condition: service_healthy
  environment:
    EVENT_SINK: clickhouse
    CONSUMER_GROUP: event-store-clickhouse
    REDIS_URL: redis://redis:6379
    INPUT_STREAM: ct.events
    BATCH_SIZE: "500"
    FLUSH_INTERVAL_S: "10"
    CLICKHOUSE_HOST: ${CLICKHOUSE_HOST}
    CLICKHOUSE_PORT: ${CLICKHOUSE_PORT:-8443}
    CLICKHOUSE_USER: ${CLICKHOUSE_USER}
    CLICKHOUSE_PASSWORD: ${CLICKHOUSE_PASSWORD}
    CLICKHOUSE_DATABASE: ${CLICKHOUSE_DATABASE:-ct_events}
    CLICKHOUSE_SECURE: "true"
  restart: unless-stopped
```

`.env` gains `CLICKHOUSE_HOST`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` (and optionally `CLICKHOUSE_DATABASE`).

## Error Handling

Matches the Snowflake listener:

- **Connection failure at startup:** sink constructor raises → container exits → Docker restarts it.
- **Insert failure mid-run:** `write_batch` raises → service loop logs, leaves batch un-acked, retries on the next iteration. Redis is the durable buffer.
- **Malformed event JSON / missing `event_id`:** `XACK` and drop, identical to existing behavior. These never reach the sink.
- **ClickHouse Cloud temporary unavailability:** the service keeps trying; consumer-group pending entries accumulate; once Cloud is back, the backlog drains. No data loss as long as `ct.events` stream retention covers the outage window.

## Testing

1. **Unit test** `ct_event_store/tests/test_clickhouse_sink.py`, mirroring `test_snowflake_sink.py`:
   - Monkeypatch `clickhouse_connect.get_client` with a fake client that records `insert` calls.
   - Verify column names, row shape, JSON serialization of `data`, batch size.
   - Verify `ensure_ready` issues `CREATE TABLE` with `IF NOT EXISTS`.

2. **Integration test (optional, gated):** spin up `clickhouse/clickhouse-server` locally; write a batch; `SELECT count(*)` to confirm. Gate on `CLICKHOUSE_INTEGRATION=1`.

3. **Manual verification after deploy:**
   - `docker compose up -d --build ct-event-store-clickhouse`
   - Trigger a CDC event (or wait for natural traffic).
   - In ClickHouse Cloud: `SELECT count(*), max(timestamp) FROM events`.
   - Compare against Snowflake: same count (modulo eventual-merge dedup, use `FINAL` for ClickHouse).
   - Verify the new consumer group via `redis-cli XINFO GROUPS ct.events` — should see `event-store-clickhouse` alongside the other groups.

## Open Questions

None at design time. ClickHouse Cloud account, user, and credentials need to be provisioned before deployment; this is an operational step outside the code change.

## Out of Scope (for this spec)

- Backfilling historical events from Snowflake into ClickHouse.
- Adding a ClickHouse-backed accumulator or query API.
- Selecting flatter, typed schemas optimized for specific event types.
- Replicated or sharded table engines (ClickHouse Cloud handles replication transparently).
