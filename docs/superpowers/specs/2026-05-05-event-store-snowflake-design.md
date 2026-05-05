# Event Store → Snowflake — Design

**Status:** Approved by user, ready for implementation plan
**Date:** 2026-05-05
**Author:** Claude (brainstorming session)

## Summary

Move the `ct-event-store` worker's persistence target from Cloud SQL Postgres (`ct_events`) to Snowflake. Keep the worker behaviour, scope, and place in the system identical — it remains a Redis-stream consumer that persists every business event. Introduce a thin `EventSink` interface so the destination is swappable later. Cut over via parallel run with both sinks live, then retire the Postgres consumer once Snowflake matches.

The motivation is analytics: Snowflake is the planned analytical layer; the event firehose is high-volume columnar-friendly data and belongs there. Postgres `ct_events` was always operationally sized; it never made sense as the long-term home for billions of events.

## Decisions log

| Decision | Choice | Reasoning |
|----------|--------|-----------|
| Ingest pattern | **Batched INSERT via `snowflake-connector-python`** (Option A from brainstorm) | Smallest code change. Worker keeps its current shape; we just swap the DB driver and add an in-memory buffer with size+time flush thresholds. No new GCP infrastructure (no GCS bucket, no Pub/Sub, no pipes). Headroom up to a few thousand events/sec — well above expected warehouse-CDC volume. We can upgrade to Snowpipe later if real-world volume demands it. |
| Vendor independence | **L1: code-level interface, schema kept Snowflake-shaped** | Define an `EventSink` Protocol with `ensure_ready / write_batch / close`. Implement for Snowflake (new) and keep a Postgres implementation for local dev / tests / fallback. Schema uses `VARIANT` because forcing a generic schema would lose Snowflake's main analytical advantage. The system-level portability boundary is already Redis Streams — anyone can add another sink as a new consumer. |
| Schema | One row per event with flattened `event_id, event_type, timestamp, source` plus full event in `VARIANT data`, plus `ingested_at` audit column | `VARIANT` is queryable directly via dot/bracket notation in Snowflake; better than Postgres JSONB for analytics. Flattened columns enable indexed-style filtering without unpacking the variant. Drop the legacy `SERIAL id` — `event_id` is the natural key. |
| Dedup | `MERGE INTO events ... WHEN NOT MATCHED THEN INSERT` per batch flush | Snowflake's PRIMARY KEY constraint is advisory (not enforced). The existing `ON CONFLICT (event_id) DO NOTHING` semantic translates to MERGE with a NOT MATCHED clause. Idempotent under Redis consumer-group redelivery. |
| Cutover | **Parallel run** via a separate Redis consumer group | Existing `event-store` consumer group keeps writing to Postgres untouched. Add a new `event-store-snowflake` consumer group. Both process every event independently; Redis Streams tracks each group's offset separately. Cut over when satisfied; retire Postgres consumer at that point. |
| Backfill | **One-shot Postgres → Snowflake dump** at cutover time | Cleanest semantics — Snowflake ends up with the full history. MERGE handles any overlap with new events that arrived during the dump. Alternative ("none" or "streaming via Redis") leaves you with a split history or relies on Redis stream retention. |
| Worker container | **Reuse existing `ct-event-store`** | The Sink swap is internal to the worker. Same compose service, same Redis consumer behaviour, just new env vars for Snowflake credentials. |
| Auth to Snowflake | **Key-pair auth** (preferred) with username/password fallback supported | Key-pair is the standard for service accounts. The Python connector accepts a path to a private key. We'll plumb both as config options; choose at deployment. |
| Future ct_data migration | **Deferred to a separate brainstorm** | OLTP workload (entities + accumulators) is a different design problem requiring evaluation of Snowflake Hybrid Tables. Out of scope here. |

## Architecture

```
                         ┌──────────────────┐
   CDC firehose          │ ct.events stream │
   ─────────────────────▶│   (Redis)        │
                         └─────────┬────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              │                    │                    │
              ▼                    ▼                    ▼
   consumer group           consumer group        consumer group
   "accumulator"            "ct-entity"           "event-store"  ───╮
                                                                    │
                                                                    │ Postgres ct_events (legacy,
                                                                    │ kept running during parallel run,
                                                                    │ retired after cutover)
                                   ▼
                         consumer group
                         "event-store-snowflake"
                                   │
                                   │ batched MERGE
                                   ▼
                            Snowflake events table
```

The `ct-event-store` worker process picks a sink at startup based on `EVENT_SINK` env var. During parallel run, **two instances** of the worker run side-by-side — same image, different env (different `EVENT_SINK` and different `CONSUMER_GROUP`). After cutover the Postgres-bound instance is removed.

## Data model

### Snowflake DDL

```sql
CREATE DATABASE IF NOT EXISTS ct_events;
CREATE SCHEMA IF NOT EXISTS ct_events.public;

USE DATABASE ct_events;
USE SCHEMA public;

CREATE TABLE IF NOT EXISTS events (
  event_id     VARCHAR(64)  NOT NULL,
  event_type   VARCHAR(100) NOT NULL,
  timestamp    TIMESTAMP_NTZ NOT NULL,
  source       VARCHAR(100),
  data         VARIANT      NOT NULL,
  ingested_at  TIMESTAMP_NTZ NOT NULL DEFAULT CURRENT_TIMESTAMP(),
  PRIMARY KEY (event_id)
);
```

`PRIMARY KEY` is informational only in Snowflake — kept for documentation and to help downstream tools. Dedup is enforced by the worker via MERGE.

No explicit `CLUSTER BY` in v1. Snowflake auto-clusters by ingest order which closely tracks `ingested_at` and roughly tracks `timestamp` for a near-real-time append-only log. Add explicit clustering only if query patterns prove it necessary (e.g. heavy filtering by `event_type` against a multi-billion-row table).

### Mapping from current Postgres schema

| Postgres column | Snowflake column | Notes |
|-----------------|------------------|-------|
| `id SERIAL`     | *dropped*        | `event_id` is the natural key. |
| `event_id`      | `event_id VARCHAR(64) PK` | |
| `event_type`    | `event_type VARCHAR(100)` | |
| `timestamp`     | `timestamp TIMESTAMP_NTZ` | UTC; Postgres `TIMESTAMPTZ` parsed to UTC during MERGE. |
| —               | `source VARCHAR(100)`     | New top-level column. Pulled from the event payload's `source` field; null if absent (current Postgres has it only inside `data`). |
| `data JSONB`    | `data VARIANT`            | Full event JSON, same payload as today. |
| `created_at`    | `ingested_at`             | Renamed for clarity; identical semantic (when the row was written). |

### MERGE statement

Per batch flush:

```sql
MERGE INTO events AS e
USING (
  SELECT
    column1::VARCHAR     AS event_id,
    column2::VARCHAR     AS event_type,
    column3::TIMESTAMP_NTZ AS timestamp,
    column4::VARCHAR     AS source,
    PARSE_JSON(column5)  AS data
  FROM VALUES
    (:event_id_1, :event_type_1, :timestamp_1, :source_1, :data_1),
    (:event_id_2, :event_type_2, :timestamp_2, :source_2, :data_2),
    ...
) AS s
ON e.event_id = s.event_id
WHEN NOT MATCHED THEN
  INSERT (event_id, event_type, timestamp, source, data)
  VALUES (s.event_id, s.event_type, s.timestamp, s.source, s.data);
```

The connector binds parameters per row. We send up to ~500 rows per MERGE; Snowflake handles batches of this size in a single call comfortably.

## Worker — `ct-event-store` v2

### File structure (after refactor)

```
ct_event_store/
  Dockerfile
  requirements.txt
  config.py            # extended with snowflake + sink config
  service.py           # rewritten: buffer + flush loop, sink-agnostic
  sinks/
    __init__.py
    base.py            # EventSink Protocol
    postgres.py        # current Postgres logic, repackaged behind interface
    snowflake.py       # new
  tests/
    __init__.py
    test_buffer.py     # buffer threshold logic (size + time)
    test_postgres_sink.py  # optional, mocks pg cursor
    test_snowflake_sink.py # optional, mocks snowflake cursor
```

The legacy `db.py` and `store.py` modules are absorbed into `sinks/postgres.py` and removed.

### `EventSink` interface (`sinks/base.py`)

```python
from typing import Protocol


class EventSink(Protocol):
    """Persistence target for events. Implementations must be idempotent
    on event_id."""

    def ensure_ready(self) -> None:
        """Create tables/indexes/etc. as needed. Idempotent. Called once at startup."""
        ...

    def write_batch(self, events: list[dict]) -> None:
        """Write a batch of events. Must be idempotent w.r.t. event_id —
        a redelivered batch is a no-op for events already stored."""
        ...

    def close(self) -> None:
        """Release resources (DB connections, etc.). Idempotent."""
        ...
```

### Buffer + flush loop (replaces current per-event INSERT)

```python
buffer: list[tuple[str, dict]] = []   # (msg_id, event)
last_flush = time.monotonic()

while running:
    msgs = r.xreadgroup(consumer_group, consumer_name,
                        {input_stream: ">"}, count=100, block=1000)

    for stream, entries in msgs or []:
        for msg_id, payload in entries:
            event = json.loads(payload.get("data", "{}"))
            if not event.get("event_id"):
                r.xack(input_stream, consumer_group, msg_id)   # malformed — drop
                continue
            buffer.append((msg_id, event))

    age = time.monotonic() - last_flush
    if len(buffer) >= batch_size or (buffer and age >= flush_interval_s):
        try:
            sink.write_batch([e for _, e in buffer])
            for msg_id, _ in buffer:
                r.xack(input_stream, consumer_group, msg_id)
            buffer.clear()
            last_flush = time.monotonic()
        except Exception:
            logger.exception("Sink write failed; not ACKing this batch")
            # Leave messages un-ACKed; Redis will redeliver on next iteration.
            # Sink implementations are idempotent so retries are safe.
```

Properties:
- **Idempotent under crash.** If the worker crashes between `write_batch` and `xack`, Redis redelivers and MERGE no-ops the duplicates.
- **Bounded memory.** Buffer never exceeds ~`batch_size` events.
- **Bounded latency.** Worst case event-to-Snowflake latency is `flush_interval_s` plus the MERGE round-trip.
- **Graceful shutdown.** SIGTERM handler sets `running = False`, then a final flush of any pending buffer before exit.

### Snowflake sink (`sinks/snowflake.py`)

Key responsibilities:

- Open a Snowflake connection at startup using the connector library, supporting both key-pair and username/password auth.
- `ensure_ready` — `CREATE TABLE IF NOT EXISTS events ...` (DDL above) once per startup. Idempotent.
- `write_batch` — build a `MERGE INTO events ... USING (SELECT ... FROM VALUES (...)) ...` and execute as a single statement with parameter binding for each row.
- `close` — close the connection.
- Reconnect on `OperationalError` / network errors (matches current Postgres reconnect behaviour).

Connection settings (read from env at startup):
- `SNOWFLAKE_ACCOUNT` — full account locator (e.g. `xy12345.us-central1.gcp`)
- `SNOWFLAKE_USER`
- `SNOWFLAKE_PRIVATE_KEY_PATH` *or* `SNOWFLAKE_PASSWORD` (use whichever is set; key-pair preferred)
- `SNOWFLAKE_WAREHOUSE` — compute warehouse name (e.g. `CT_INGEST_WH`)
- `SNOWFLAKE_DATABASE` — `ct_events`
- `SNOWFLAKE_SCHEMA` — `public`
- `SNOWFLAKE_ROLE` — service-account role (e.g. `CT_INGEST_ROLE`)

### Postgres sink (`sinks/postgres.py`)

Repackaged from current `db.py` + `store.py`. Same SQL, same Cloud SQL Connector. Kept for:
- Parallel run during cutover.
- Local dev (no Snowflake credentials needed).
- Future fallback if Snowflake outage forces a temporary downgrade.

After the cutover stabilises, the user can choose to delete it; we don't force the issue in this spec.

### Config (`config.py`) — additions

```python
@dataclass
class Config:
    # ...existing fields (redis_url, input_stream, consumer_group, consumer_name)...

    # NEW — sink selection
    event_sink: str = field(default_factory=lambda: os.getenv("EVENT_SINK", "postgres"))
    batch_size: int = field(default_factory=lambda: int(os.getenv("BATCH_SIZE", "500")))
    flush_interval_s: float = field(default_factory=lambda: float(os.getenv("FLUSH_INTERVAL_S", "10")))

    # NEW — Snowflake (only read when event_sink == "snowflake")
    snowflake_account: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_ACCOUNT", ""))
    snowflake_user: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_USER", ""))
    snowflake_password: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PASSWORD", ""))
    snowflake_private_key_path: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH", ""))
    snowflake_private_key_passphrase: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", ""))
    snowflake_warehouse: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_WAREHOUSE", "CT_INGEST_WH"))
    snowflake_database: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_DATABASE", "ct_events"))
    snowflake_schema: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_SCHEMA", "public"))
    snowflake_role: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_ROLE", "CT_INGEST_ROLE"))
```

`event_sink="postgres"` keeps existing behaviour byte-for-byte (after the refactor); `event_sink="snowflake"` switches to the new sink.

### Compose (`docker-compose.yml`) — parallel run setup

The existing `ct-event-store` service stays as-is (now keyed to `EVENT_SINK=postgres` explicitly). A new sibling service `ct-event-store-snowflake` is added with the same image, different env. After cutover one of them is removed.

```yaml
  ct-event-store:                       # legacy / Postgres-bound (existing)
    # ...existing config...
    environment:
      EVENT_SINK: postgres
      CONSUMER_GROUP: event-store
      # ...existing CLOUD_SQL_INSTANCE etc...

  ct-event-store-snowflake:             # new
    build:
      context: ./ct_event_store
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
    environment:
      EVENT_SINK: snowflake
      CONSUMER_GROUP: event-store-snowflake
      REDIS_URL: redis://redis:6379
      INPUT_STREAM: ct.events
      BATCH_SIZE: "500"
      FLUSH_INTERVAL_S: "10"
      SNOWFLAKE_ACCOUNT: ${SNOWFLAKE_ACCOUNT}
      SNOWFLAKE_USER: ${SNOWFLAKE_USER}
      SNOWFLAKE_PRIVATE_KEY_PATH: /app/snowflake_key.p8
      SNOWFLAKE_WAREHOUSE: ${SNOWFLAKE_WAREHOUSE}
      SNOWFLAKE_DATABASE: ct_events
      SNOWFLAKE_SCHEMA: public
      SNOWFLAKE_ROLE: ${SNOWFLAKE_ROLE}
    volumes:
      - ./snowflake_key.p8:/app/snowflake_key.p8:ro
    restart: unless-stopped
```

Required `.env` additions (at repo root):
```
SNOWFLAKE_ACCOUNT=xy12345.us-central1.gcp
SNOWFLAKE_USER=CT_INGEST_USER
SNOWFLAKE_WAREHOUSE=CT_INGEST_WH
SNOWFLAKE_ROLE=CT_INGEST_ROLE
```

The private key file (`snowflake_key.p8`) is mounted from the repo root, parallel to the existing `csnx-test-42670ac109b3.json` GCP credentials. **Add `snowflake_key.p8` to `.gitignore`.**

## Snowflake provisioning (one-time, by user)

Run as `ACCOUNTADMIN` once:

```sql
-- Compute warehouse (XS is plenty for ingest at this volume)
CREATE WAREHOUSE IF NOT EXISTS CT_INGEST_WH
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60       -- suspend after 1 min idle
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;

-- Database + schema
CREATE DATABASE IF NOT EXISTS ct_events;
CREATE SCHEMA  IF NOT EXISTS ct_events.public;

-- Role for the worker
CREATE ROLE IF NOT EXISTS CT_INGEST_ROLE;
GRANT USAGE  ON WAREHOUSE CT_INGEST_WH TO ROLE CT_INGEST_ROLE;
GRANT USAGE  ON DATABASE  ct_events    TO ROLE CT_INGEST_ROLE;
GRANT USAGE  ON SCHEMA    ct_events.public TO ROLE CT_INGEST_ROLE;
GRANT CREATE TABLE ON SCHEMA ct_events.public TO ROLE CT_INGEST_ROLE;
GRANT INSERT, SELECT, UPDATE ON ALL TABLES IN SCHEMA ct_events.public TO ROLE CT_INGEST_ROLE;
GRANT INSERT, SELECT, UPDATE ON FUTURE TABLES IN SCHEMA ct_events.public TO ROLE CT_INGEST_ROLE;

-- Service-account user with key-pair auth
CREATE USER IF NOT EXISTS CT_INGEST_USER
  DEFAULT_ROLE      = CT_INGEST_ROLE
  DEFAULT_WAREHOUSE = CT_INGEST_WH
  RSA_PUBLIC_KEY    = 'MIIB... (paste public-key contents) ...';
GRANT ROLE CT_INGEST_ROLE TO USER CT_INGEST_USER;
```

Generate the key-pair locally before the above:

```bash
openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out snowflake_key.p8 -nocrypt
openssl rsa -in snowflake_key.p8 -pubout -out snowflake_key.pub
```

Paste the contents of `snowflake_key.pub` (without the `-----BEGIN/END...-----` lines and without newlines) into `RSA_PUBLIC_KEY = '...'`.

The user can also use password auth for v1 if key-pair is friction; just set `SNOWFLAKE_PASSWORD` and skip key-pair entirely. The sink supports both.

## Migration & cutover

### Phase 0 — Provision (user, one-off)

1. Run the Snowflake provisioning SQL above.
2. Generate the key-pair, upload public to Snowflake, save private as `snowflake_key.p8` at repo root.
3. Add the new env vars to `.env`.

### Phase 1 — Refactor existing worker (no behaviour change)

Pull the current `db.py` + `store.py` logic into `sinks/postgres.py` behind the `EventSink` interface. Add the buffer/flush loop. With `EVENT_SINK=postgres` set, behaviour matches today byte-for-byte (including dedup semantics).

Verify the refactor is benign by running the existing service and confirming events still flow into Postgres.

### Phase 2 — Add Snowflake sink

Implement `sinks/snowflake.py`. Wire it into the sink-selection logic. Add the new compose service `ct-event-store-snowflake`.

Bring up the new service alongside the existing one. **Both** consumer groups now process every new event:
- `event-store` → Postgres (existing)
- `event-store-snowflake` → Snowflake (new)

Snowflake starts catching up from the live tail. **It does not have history yet** — that comes in Phase 3.

### Phase 3 — Backfill historical events

One-shot script: `scripts/backfill_events_to_snowflake.py`. Reads from current `ct_events.events` Postgres table in chunks (e.g. 1000 rows by `id`), MERGEs into Snowflake. MERGE de-duplicates against any rows already arrived via the live consumer.

Run this once after Phase 2 stabilises. Expected runtime depends on current Postgres volume — likely minutes to an hour.

### Phase 4 — Validate

Compare counts and a sample of events:

```sql
-- In Postgres
SELECT DATE(timestamp) AS d, COUNT(*) FROM events GROUP BY d ORDER BY d;

-- In Snowflake
SELECT DATE(timestamp) AS d, COUNT(*) FROM events GROUP BY d ORDER BY d;
```

Counts per day should match. Spot-check 10 random `event_id`s exist in both with identical `data`.

### Phase 5 — Retire Postgres consumer

Once validation passes:
- Stop the legacy `ct-event-store` (Postgres-bound) compose service.
- Optionally drop the `event-store` consumer group from Redis (frees up the pending list).
- Optionally drop the `events` table from Postgres (or leave as a frozen archive).
- Remove the legacy service block from `docker-compose.yml`.
- Optionally rename `ct-event-store-snowflake` → `ct-event-store` for tidiness; that's a label-only rename.

The Postgres sink module stays in the codebase (for local dev, tests, future flexibility).

## Out of scope

- **`ct_data` migration** to Hybrid Tables — separate brainstorm.
- **Snowpipe / Snowpipe Streaming** — wait for actual volume to demand it.
- **Schema evolution** — adding new top-level columns later means an ALTER TABLE; that's fine for now, no managed migration framework in this spec.
- **Retention / archival** policies in Snowflake — a separate operational concern. Default behaviour is "keep forever" until the user picks a TTL.
- **Time-travel / replication** — Snowflake offers these; not configured in v1.
- **Search optimization service** — Snowflake feature for fast point lookups on VARIANT. Not enabled in v1; revisit if downstream queries demand sub-second event lookups.
- **Backwards-incompatible schema changes** — we don't promise this; future shape changes will be coordinated explicitly.

## Open questions (non-blocking)

1. **Snowflake region** — user has provisioned the account; the spec doesn't depend on which region, but compose env should reflect it. Confirm during implementation.
2. **Authentication choice** — key-pair preferred; if user wants password auth for v1 simplicity, that's supported with no spec change.
3. **Once Snowflake is canonical**, fate of the Postgres `ct_events` DB — keep as cold archive or drop? The spec defers this to the user; doesn't impact implementation.

## Testing

- **Unit tests** for the buffer/flush threshold logic (size-trigger, time-trigger, force-flush on shutdown, idempotent retries on flush failure). Pure Python, no I/O.
- **Unit tests** for the Postgres sink against a mock cursor (regression baseline — should pass before and after the refactor).
- **Unit tests** for the Snowflake sink against a mock cursor (assert MERGE is well-formed, parameter binding correct).
- **Manual end-to-end smoke test** (Phase 4 above): emit synthetic events through Redis, confirm both Postgres and Snowflake have them, counts match.

The codebase has no broader test infrastructure; we follow the same pattern as `ct_entity/tests/` (pytest with sys.path insert, plain assert tests).

## Implementation order (suggested for the plan)

1. Refactor existing worker into the `sinks/` layout, `EventSink` Protocol, buffer/flush loop. No new behaviour. `EVENT_SINK=postgres` keeps current behaviour identical.
2. Snowflake sink implementation (with both auth methods).
3. Compose: new `ct-event-store-snowflake` service.
4. Backfill script.
5. Cutover validation + Postgres consumer retirement (mostly user-driven).
