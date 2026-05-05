# Event Store → Snowflake Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move `ct-event-store` persistence from Cloud SQL Postgres to Snowflake (GCP us-central1), behind a swappable `EventSink` interface, with parallel-run cutover and a one-shot historical backfill.

**Architecture:** Refactor the existing worker so persistence is hidden behind an `EventSink` Protocol, with a buffer that flushes batches by size or time. Implement a `SnowflakeSink` using `snowflake-connector-python` and idempotent `MERGE`. Run two compose services side-by-side during cutover (one per sink, one per Redis consumer group), validate, then retire the Postgres-bound service.

**Tech Stack:** Python 3.12 worker (`ct_event_store`) using `redis`, `pg8000`, `snowflake-connector-python`, `cryptography` (for key-pair auth); pytest for unit tests; Docker Compose; Snowflake on GCP us-central1.

**Reference:** Design spec at `docs/superpowers/specs/2026-05-05-event-store-snowflake-design.md`.

---

## File structure (after this plan lands)

```
ct_event_store/
  Dockerfile                       # unchanged
  config.py                        # extended with EVENT_SINK + Snowflake settings
  service.py                       # rewritten: sink-agnostic buffer/flush loop
  buffer.py                        # NEW: EventBuffer (size + time thresholds)
  requirements.txt                 # adds snowflake-connector-python, cryptography
  sinks/                           # NEW
    __init__.py
    base.py                        # EventSink Protocol
    postgres.py                    # absorbs current db.py + store.py
    snowflake.py                   # NEW
  tests/                           # NEW
    __init__.py
    test_buffer.py                 # buffer threshold logic
    test_postgres_sink.py          # mock-cursor regression tests
    test_snowflake_sink.py         # mock-cursor MERGE tests
  # REMOVED at end of Phase 1: db.py, store.py

scripts/
  backfill_events_to_snowflake.py  # NEW: one-shot Postgres → Snowflake dump

docker-compose.yml                 # adds ct-event-store-snowflake service
.gitignore                         # adds snowflake_key.p8
```

---

## Phase 1 — Refactor existing worker (no behaviour change)

After this phase, the worker behaves identically with `EVENT_SINK=postgres` (the default). All new structure is in place; Snowflake sink comes in Phase 2.

### Task 1: Scaffold sinks/, tests/, and the `EventSink` Protocol

**Files:**
- Create: `ct_event_store/sinks/__init__.py` (empty)
- Create: `ct_event_store/sinks/base.py`
- Create: `ct_event_store/tests/__init__.py` (empty)

- [ ] **Step 1: Create empty package markers**

```bash
mkdir -p "C:/Users/Daryl Fisher/develop/ct/ct_event_store/sinks"
mkdir -p "C:/Users/Daryl Fisher/develop/ct/ct_event_store/tests"
```

Then create empty files at:
- `ct_event_store/sinks/__init__.py`
- `ct_event_store/tests/__init__.py`

- [ ] **Step 2: Write the `EventSink` Protocol**

Create `ct_event_store/sinks/base.py` with this exact content:

```python
"""EventSink Protocol — common interface for event-store persistence backends.

Every implementation must be idempotent on event_id: a redelivered batch
(same event_ids) must not produce duplicate rows.
"""

from typing import Protocol


class EventSink(Protocol):
    """Persistence target for events from the Redis stream."""

    def ensure_ready(self) -> None:
        """Create tables/indexes/etc. as needed. Idempotent. Called once at startup."""
        ...

    def write_batch(self, events: list[dict]) -> None:
        """Write a batch of events. Must be idempotent w.r.t. event_id."""
        ...

    def close(self) -> None:
        """Release resources (DB connections, etc.). Idempotent."""
        ...
```

- [ ] **Step 3: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/sinks/__init__.py ct_event_store/sinks/base.py ct_event_store/tests/__init__.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): add EventSink Protocol and sinks/tests directories"
```

---

### Task 2: Implement `EventBuffer` (TDD)

**Files:**
- Create: `ct_event_store/buffer.py`
- Create: `ct_event_store/tests/test_buffer.py`

The buffer holds `(msg_id, event)` tuples and decides when to flush based on size or elapsed time. No I/O — pure Python, exhaustively testable.

- [ ] **Step 1: Write the failing tests**

Create `ct_event_store/tests/test_buffer.py` with this exact content:

```python
"""Tests for EventBuffer (size-and-time-thresholded flush)."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from buffer import EventBuffer


def test_empty_buffer_does_not_flush():
    b = EventBuffer(batch_size=5, flush_interval_s=10)
    assert not b.should_flush(now=0.0)
    assert not b.should_flush(now=100.0)  # plenty of time passed but empty


def test_flushes_when_size_threshold_reached():
    b = EventBuffer(batch_size=3, flush_interval_s=10)
    b.add("m1", {"event_id": "e1"})
    b.add("m2", {"event_id": "e2"})
    assert not b.should_flush(now=0.5)
    b.add("m3", {"event_id": "e3"})
    assert b.should_flush(now=0.5)


def test_flushes_when_time_threshold_reached():
    b = EventBuffer(batch_size=100, flush_interval_s=10, now=lambda: 0.0)
    b.add("m1", {"event_id": "e1"})
    assert not b.should_flush(now=5.0)
    assert b.should_flush(now=10.0)
    assert b.should_flush(now=15.0)


def test_take_returns_buffer_contents_in_order():
    b = EventBuffer(batch_size=10, flush_interval_s=10)
    b.add("m1", {"event_id": "e1"})
    b.add("m2", {"event_id": "e2"})
    items = b.take()
    assert items == [("m1", {"event_id": "e1"}), ("m2", {"event_id": "e2"})]


def test_clear_empties_buffer_and_resets_timer():
    b = EventBuffer(batch_size=10, flush_interval_s=10, now=lambda: 0.0)
    b.add("m1", {"event_id": "e1"})
    b.clear(now=0.0)
    assert len(b) == 0
    # After clear, time threshold restarts
    assert not b.should_flush(now=5.0)
    assert b.should_flush(now=10.0)


def test_take_does_not_clear():
    """take() returns contents but does NOT clear — clear is explicit so the caller
    can leave the buffer intact if write_batch fails (the items will be retried)."""
    b = EventBuffer(batch_size=10, flush_interval_s=10)
    b.add("m1", {"event_id": "e1"})
    b.take()
    assert len(b) == 1


def test_len_reports_buffer_size():
    b = EventBuffer(batch_size=10, flush_interval_s=10)
    assert len(b) == 0
    b.add("m1", {"event_id": "e1"})
    b.add("m2", {"event_id": "e2"})
    assert len(b) == 2
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -m pytest tests/test_buffer.py -v
```

Expected: ImportError ("No module named 'buffer'") because `buffer.py` doesn't exist yet.

- [ ] **Step 3: Implement `EventBuffer`**

Create `ct_event_store/buffer.py` with this exact content:

```python
"""EventBuffer — accumulates events until a size or time threshold triggers a flush.

Pure-Python, no I/O. The service loop drives it; the sink performs the actual write.
"""

import time
from typing import Callable


class EventBuffer:
    """Holds (msg_id, event) tuples; tells the caller when to flush.

    Flush triggers (whichever first):
      - size: len(buffer) >= batch_size
      - time: now() - last_flush >= flush_interval_s

    The caller (service loop) is responsible for:
      1. Calling add() for each new event
      2. Periodically calling should_flush() and, if True, take() + sink.write_batch()
      3. On successful write, calling clear() (which also resets the timer)
      4. On failed write, NOT clearing — items will be retried on the next iteration
    """

    def __init__(
        self,
        batch_size: int,
        flush_interval_s: float,
        now: Callable[[], float] = time.monotonic,
    ):
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if flush_interval_s <= 0:
            raise ValueError("flush_interval_s must be positive")
        self.batch_size = batch_size
        self.flush_interval_s = flush_interval_s
        self._now = now
        self._buffer: list[tuple[str, dict]] = []
        self._last_flush: float = now()

    def add(self, msg_id: str, event: dict) -> None:
        self._buffer.append((msg_id, event))

    def should_flush(self, now: float | None = None) -> bool:
        if not self._buffer:
            return False
        n = self._now() if now is None else now
        if len(self._buffer) >= self.batch_size:
            return True
        if n - self._last_flush >= self.flush_interval_s:
            return True
        return False

    def take(self) -> list[tuple[str, dict]]:
        """Return a copy of the buffer contents. Does NOT clear — call clear()
        explicitly after a successful write."""
        return list(self._buffer)

    def clear(self, now: float | None = None) -> None:
        """Empty the buffer and reset the time threshold."""
        self._buffer.clear()
        self._last_flush = self._now() if now is None else now

    def __len__(self) -> int:
        return len(self._buffer)
```

- [ ] **Step 4: Run the tests and confirm they pass**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -m pytest tests/test_buffer.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/buffer.py ct_event_store/tests/test_buffer.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): add EventBuffer with size+time flush thresholds"
```

---

### Task 3: Implement `PostgresSink` (move db.py + store.py logic behind the interface)

**Files:**
- Create: `ct_event_store/sinks/postgres.py`
- Create: `ct_event_store/tests/test_postgres_sink.py`

The current `db.py` + `store.py` modules are absorbed here behind `EventSink`. The legacy files are removed in Task 6 once `service.py` no longer imports them.

The sink uses the existing pg8000 + Cloud SQL Connector pattern. `write_batch` is rewritten as a single multi-row `INSERT ... ON CONFLICT DO NOTHING` so the batch is one round-trip.

- [ ] **Step 1: Write the failing tests**

Create `ct_event_store/tests/test_postgres_sink.py` with this exact content:

```python
"""Tests for PostgresSink (mock-cursor regression baseline)."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sinks.postgres import PostgresSink


class _Cursor:
    def __init__(self):
        self.executed: list[tuple[str, list]] = []

    def execute(self, sql, params=()):
        self.executed.append((sql, list(params)))

    def close(self):
        pass


class _Conn:
    def __init__(self):
        self.cursors_made: list[_Cursor] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self):
        c = _Cursor()
        self.cursors_made.append(c)
        return c

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _make_sink(conn):
    """Build a PostgresSink without going through __init__ (which would try to
    connect for real)."""
    sink = PostgresSink.__new__(PostgresSink)
    sink._conn = conn
    sink._config = None
    return sink


def test_ensure_ready_creates_table_and_indexes():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.ensure_ready()
    statements = [s for s, _ in conn.cursors_made[0].executed]
    assert any("CREATE TABLE" in s and "events" in s for s in statements)
    assert any("CREATE INDEX" in s for s in statements)
    assert conn.commits >= 1


def test_write_batch_single_row_uses_on_conflict_do_nothing():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [{
        "event_id": "e1",
        "event_type": "order_created",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"order_id": "O1"},
    }]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    assert "INSERT INTO events" in sql
    assert "ON CONFLICT (event_id) DO NOTHING" in sql
    # Each event contributes 5 params: event_id, event_type, timestamp, source, data(json)
    assert len(params) == 5
    assert params[0] == "e1"
    assert params[1] == "order_created"
    assert params[2] == "2026-04-11T13:24:55Z"
    assert params[3] == "csnx.scwt_task"
    # data is the FULL event JSON, not just event["data"]
    assert json.loads(params[4]) == events[0]
    assert conn.commits == 1


def test_write_batch_multiple_rows_packs_into_one_statement():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [
        {"event_id": f"e{i}", "event_type": "x", "timestamp": "2026-04-11T00:00:00Z",
         "source": None, "data": {"i": i}}
        for i in range(3)
    ]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    # 3 events * 5 params each = 15 params, one statement
    assert len(params) == 15
    assert sql.count("(%s, %s, %s, %s, %s)") == 3
    assert conn.commits == 1


def test_write_batch_empty_is_a_noop():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.write_batch([])
    assert len(conn.cursors_made) == 0
    assert conn.commits == 0


def test_write_batch_rolls_back_on_error():
    class _BadCursor(_Cursor):
        def execute(self, sql, params=()):
            raise RuntimeError("simulated DB error")

    class _BadConn(_Conn):
        def cursor(self):
            c = _BadCursor()
            self.cursors_made.append(c)
            return c

    conn = _BadConn()
    sink = _make_sink(conn)
    try:
        sink.write_batch([{"event_id": "e1", "event_type": "x",
                           "timestamp": "2026-04-11T00:00:00Z", "source": None, "data": {}}])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError to propagate")
    assert conn.rollbacks == 1
    assert conn.commits == 0


def test_close_calls_underlying_close():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.close()
    assert conn.closed
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -m pytest tests/test_postgres_sink.py -v
```

Expected: ImportError on `from sinks.postgres import PostgresSink`.

- [ ] **Step 3: Implement `PostgresSink`**

Note: the existing deployed `events` table has columns `id SERIAL, event_id, event_type, timestamp, data, created_at`. We're adding a new `source` column to match what the Snowflake sink writes. The `ALTER TABLE ADD COLUMN IF NOT EXISTS source TEXT` runs idempotently at startup so existing deployments pick up the new column without manual SQL.

Create `ct_event_store/sinks/postgres.py` with this exact content:

```python
"""PostgresSink — Cloud SQL persistence for events. Repackaged from the
legacy db.py + store.py and extended with a top-level `source` column."""

import json
import logging
from google.cloud.sql.connector import Connector

logger = logging.getLogger(__name__)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id SERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    event_type TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    source TEXT,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
"""

_ALTER_ADD_SOURCE_SQL = (
    "ALTER TABLE events ADD COLUMN IF NOT EXISTS source TEXT;"
)

_CREATE_INDEX_TYPE_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_events_event_type ON events (event_type);"
)
_CREATE_INDEX_TS_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events (timestamp);"
)


class PostgresSink:
    """Cloud SQL Postgres sink. One persistent connection, batched INSERTs
    with ON CONFLICT DO NOTHING for idempotency."""

    _connector: Connector | None = None

    def __init__(self, config):
        self._config = config
        self._conn = self._connect()

    def _connect(self):
        if PostgresSink._connector is None:
            PostgresSink._connector = Connector()
        return PostgresSink._connector.connect(
            self._config.cloud_sql_instance,
            "pg8000",
            user=self._config.db_user,
            password=self._config.db_password,
            db=self._config.db_name,
        )

    def ensure_ready(self) -> None:
        cursor = self._conn.cursor()
        try:
            cursor.execute(_CREATE_TABLE_SQL)
            cursor.execute(_ALTER_ADD_SOURCE_SQL)
            cursor.execute(_CREATE_INDEX_TYPE_SQL)
            cursor.execute(_CREATE_INDEX_TS_SQL)
            self._conn.commit()
            logger.info("Events table ready (Postgres)")
        finally:
            cursor.close()

    def write_batch(self, events: list[dict]) -> None:
        if not events:
            return
        cursor = self._conn.cursor()
        try:
            row_placeholders = ",".join("(%s, %s, %s, %s, %s)" for _ in events)
            sql = (
                "INSERT INTO events (event_id, event_type, timestamp, source, data) "
                f"VALUES {row_placeholders} "
                "ON CONFLICT (event_id) DO NOTHING"
            )
            params: list = []
            for e in events:
                params.extend([
                    e["event_id"],
                    e["event_type"],
                    e["timestamp"],
                    e.get("source"),
                    json.dumps(e),
                ])
            cursor.execute(sql, params)
            self._conn.commit()
        except Exception:
            try:
                self._conn.rollback()
            except Exception:
                pass
            raise
        finally:
            cursor.close()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    @classmethod
    def close_global_connector(cls) -> None:
        if cls._connector is not None:
            try:
                cls._connector.close()
            except Exception:
                pass
            cls._connector = None
```

- [ ] **Step 4: Run the tests and confirm they pass**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -m pytest tests/ -v
```

Expected: all tests pass — 7 buffer tests + 6 postgres-sink tests = 13 total.

- [ ] **Step 5: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/sinks/postgres.py ct_event_store/tests/test_postgres_sink.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): add PostgresSink behind EventSink protocol"
```

---

### Task 4: Update `config.py`

**Files:**
- Modify: `ct_event_store/config.py`

The existing config has Redis + Cloud SQL settings only. Add `event_sink`, batch settings, and the Snowflake settings (read but unused until Phase 2's sink lands).

- [ ] **Step 1: Read the existing config**

```bash
cat "C:/Users/Daryl Fisher/develop/ct/ct_event_store/config.py"
```

- [ ] **Step 2: Replace the `Config` dataclass**

The existing `Config` dataclass currently has the following fields (verify against the file content from Step 1):
`redis_url`, `input_stream`, `consumer_group`, `consumer_name`, `cloud_sql_instance`, `db_name`, `db_user`, `db_password`.

Replace the entire content of `ct_event_store/config.py` with:

```python
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # --- Redis (unchanged) ---
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "event-store"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "worker-1"))

    # --- Sink selection + batching ---
    event_sink: str = field(default_factory=lambda: os.getenv("EVENT_SINK", "postgres"))
    batch_size: int = field(default_factory=lambda: int(os.getenv("BATCH_SIZE", "500")))
    flush_interval_s: float = field(default_factory=lambda: float(os.getenv("FLUSH_INTERVAL_S", "10")))

    # --- Postgres (used when event_sink == "postgres") ---
    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_name: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_events"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))

    # --- Snowflake (used when event_sink == "snowflake") ---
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

If the existing file already has any of these field names with different defaults from what the deployed env provides, preserve the env var name — defaults are only fallbacks.

- [ ] **Step 3: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/config.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): extend config with sink selection and Snowflake settings"
```

---

### Task 5: Rewrite `service.py` to use sink + buffer

**Files:**
- Modify: `ct_event_store/service.py`

The current loop calls `insert_event(conn, event)` per message. The new loop calls `buffer.add(...)` per message and `sink.write_batch(...)` only when the buffer says to flush.

- [ ] **Step 1: Replace `service.py`**

Replace the entire content of `ct_event_store/service.py` with:

```python
"""Event Store Service — consumes the Redis events stream and persists every
event to the configured sink (Postgres or Snowflake)."""

import json
import logging
import signal
import sys

import redis

from buffer import EventBuffer
from config import Config

logger = logging.getLogger(__name__)


def _build_sink(config: Config):
    """Pick a sink implementation based on config.event_sink."""
    sink_name = config.event_sink.lower().strip()
    if sink_name == "postgres":
        from sinks.postgres import PostgresSink
        return PostgresSink(config)
    if sink_name == "snowflake":
        from sinks.snowflake import SnowflakeSink
        return SnowflakeSink(config)
    raise ValueError(f"Unknown EVENT_SINK: {config.event_sink!r} (expected 'postgres' or 'snowflake')")


def _flush(buffer: EventBuffer, sink, r: redis.Redis, stream: str, group: str) -> int:
    """Flush the buffer through the sink. On success, ACK every msg_id and clear
    the buffer. On failure, leave the buffer intact (Redis will redeliver)."""
    items = buffer.take()
    if not items:
        return 0
    events = [e for _, e in items]
    sink.write_batch(events)            # may raise — caller decides what to do
    for msg_id, _ in items:
        r.xack(stream, group, msg_id)
    buffer.clear()
    return len(items)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    config = Config()
    logger.info(
        "Event Store starting -- sink=%s batch_size=%d flush_interval_s=%.1f",
        config.event_sink, config.batch_size, config.flush_interval_s,
    )

    sink = _build_sink(config)
    sink.ensure_ready()

    buffer = EventBuffer(
        batch_size=config.batch_size,
        flush_interval_s=config.flush_interval_s,
    )

    r = redis.from_url(config.redis_url, decode_responses=True)

    try:
        r.xgroup_create(config.input_stream, config.consumer_group, id="0", mkstream=True)
        logger.info("Created consumer group '%s' on stream '%s'", config.consumer_group, config.input_stream)
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            logger.info("Consumer group '%s' already exists", config.consumer_group)
        else:
            raise

    running = True

    def handle_signal(sig, frame):
        nonlocal running
        logger.info("Received signal %s, stopping...", sig)
        running = False

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    logger.info("Event Store consuming from '%s' (group=%s)", config.input_stream, config.consumer_group)

    total_stored = 0
    total_errors = 0

    while running:
        try:
            messages = r.xreadgroup(
                config.consumer_group,
                config.consumer_name,
                {config.input_stream: ">"},
                count=100,
                block=1000,
            )

            for stream_name, entries in messages or []:
                for msg_id, payload in entries:
                    try:
                        event = json.loads(payload.get("data", "{}"))
                    except json.JSONDecodeError:
                        logger.warning("Invalid JSON in message %s; XACK to drop", msg_id)
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        continue
                    if not event.get("event_id"):
                        logger.warning("Skipping message %s -- no event_id", msg_id)
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        continue
                    buffer.add(msg_id, event)

            if buffer.should_flush():
                try:
                    n = _flush(buffer, sink, r, config.input_stream, config.consumer_group)
                    total_stored += n
                    if total_stored and total_stored // 100 != (total_stored - n) // 100:
                        logger.info("Stored %d events", total_stored)
                except Exception:
                    logger.exception("Flush failed; will retry on next iteration")
                    total_errors += 1

        except Exception:
            logger.exception("Consumer loop error")

    # Graceful shutdown: final flush
    try:
        n = _flush(buffer, sink, r, config.input_stream, config.consumer_group)
        total_stored += n
    except Exception:
        logger.exception("Final flush failed")
        total_errors += 1

    logger.info("Shutting down -- stored=%d errors=%d", total_stored, total_errors)
    try:
        sink.close()
    except Exception:
        pass
    if config.event_sink.lower().strip() == "postgres":
        from sinks.postgres import PostgresSink
        PostgresSink.close_global_connector()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Verify imports cleanly**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -c "
import sys; sys.path.insert(0, '.')
import service
print('service.py imports OK; main:', service.main.__name__)
"
```

Expected: `service.py imports OK; main: main`. (If snowflake-connector-python is not yet installed locally, the import is fine because `sinks.snowflake` is only imported inside `_build_sink` when `event_sink == "snowflake"`.)

- [ ] **Step 3: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/service.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): rewrite service.py to use sink + EventBuffer"
```

---

### Task 6: Remove legacy `db.py` and `store.py`

**Files:**
- Delete: `ct_event_store/db.py`
- Delete: `ct_event_store/store.py`

The new `sinks/postgres.py` absorbs all their logic. Remove the old files so there's one source of truth.

- [ ] **Step 1: Confirm nothing imports them**

```bash
grep -rn "from db import\|from store import\|import db\|import store" "C:/Users/Daryl Fisher/develop/ct/ct_event_store" 2>&1
```

Expected: no matches (other than possibly inside docstrings — visually verify any matches are not real imports).

- [ ] **Step 2: Delete the files**

```bash
rm "C:/Users/Daryl Fisher/develop/ct/ct_event_store/db.py"
rm "C:/Users/Daryl Fisher/develop/ct/ct_event_store/store.py"
```

- [ ] **Step 3: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add -A ct_event_store/
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): remove legacy db.py and store.py (absorbed into PostgresSink)"
```

---

### Task 7: Verify Postgres path still works in Docker

**Files:** none modified. Verification only.

- [ ] **Step 1: Rebuild the worker container**

```bash
cd "C:/Users/Daryl Fisher/develop/ct" && docker compose up -d --build ct-event-store
sleep 4
docker compose logs ct-event-store --tail 30
```

Expected log lines (in order):
- `Event Store starting -- sink=postgres batch_size=500 flush_interval_s=10.0`
- `Events table ready (Postgres)`
- `Created consumer group 'event-store' on stream 'ct.events'` *or* `Consumer group 'event-store' already exists`
- `Event Store consuming from 'ct.events' (group=event-store)`

If you see ERROR lines, STOP. The refactor must produce zero behavioural regression.

- [ ] **Step 2: Emit a synthetic event and confirm it lands in Postgres**

The Cloud SQL proxy must be running on port 5555 for the SELECT below. If not, start it: `cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555`.

Capture the event count BEFORE the test:

```bash
PGPASSWORD='<DB_PASSWORD from ct_api/.env>' psql -h localhost -p 5555 -U csnx -d ct_events -c "SELECT COUNT(*) FROM events;"
```

Note the count as `BEFORE`.

Emit two synthetic events:

```bash
docker compose exec -T redis redis-cli XADD ct.events '*' data '{"event_type":"phase1_smoke","event_id":"phase1-smoke-1","timestamp":"2026-05-05T00:00:00Z","source":"test","data":{}}'
docker compose exec -T redis redis-cli XADD ct.events '*' data '{"event_type":"phase1_smoke","event_id":"phase1-smoke-2","timestamp":"2026-05-05T00:00:01Z","source":"test","data":{}}'
```

Wait at least 12 seconds (slightly more than the 10s flush interval), then re-count:

```bash
sleep 12
PGPASSWORD='...' psql -h localhost -p 5555 -U csnx -d ct_events -c "SELECT COUNT(*) FROM events;"
PGPASSWORD='...' psql -h localhost -p 5555 -U csnx -d ct_events -c "SELECT event_id, source FROM events WHERE event_id LIKE 'phase1-smoke-%' ORDER BY event_id;"
```

Expected: count is `BEFORE + 2`. The second query shows both `phase1-smoke-1` and `phase1-smoke-2` with `source = 'test'`.

If `source` is NULL, the `ALTER TABLE ADD COLUMN IF NOT EXISTS source TEXT` from Task 3 didn't run — check the worker startup logs.

- [ ] **Step 3: Cleanup the smoke events**

```bash
PGPASSWORD='...' psql -h localhost -p 5555 -U csnx -d ct_events -c "DELETE FROM events WHERE event_id LIKE 'phase1-smoke-%';"
```

- [ ] **Step 4: No commit (verification only)**

If everything passes, Phase 1 is complete: the worker behaves identically to before the refactor, just with a clean internal structure.

---

## Phase 2 — Snowflake sink

### Task 8: Add Snowflake dependency

**Files:**
- Modify: `ct_event_store/requirements.txt`

- [ ] **Step 1: Read current requirements**

```bash
cat "C:/Users/Daryl Fisher/develop/ct/ct_event_store/requirements.txt"
```

Expected current content includes `redis`, `pg8000`, `cloud-sql-python-connector`, `python-dotenv`.

- [ ] **Step 2: Add the new dependencies**

Append to `ct_event_store/requirements.txt` (preserve existing lines, just add these):

```
snowflake-connector-python>=3.7.0
cryptography>=42.0.0
pytest>=8.0.0
```

`cryptography` is needed for key-pair auth (the connector requires it to load the PKCS#8 private key). `pytest` is added for parity with `ct_entity` so the worker container can self-test.

- [ ] **Step 3: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/requirements.txt
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): add snowflake-connector-python dependency"
```

---

### Task 9: Implement `SnowflakeSink` with TDD

**Files:**
- Create: `ct_event_store/sinks/snowflake.py`
- Create: `ct_event_store/tests/test_snowflake_sink.py`

The sink does three things: connect (with key-pair or password auth), `ensure_ready` (DDL), `write_batch` (MERGE).

The MERGE statement uses Snowflake's `VALUES ... AS t(...)` aliasing (clearer than implicit `column1`):

```sql
MERGE INTO events AS e
USING (
  SELECT
    event_id,
    event_type,
    timestamp::TIMESTAMP_NTZ AS timestamp,
    source,
    PARSE_JSON(data_json) AS data
  FROM VALUES (?, ?, ?, ?, ?), (?, ?, ?, ?, ?), ...
       AS t(event_id, event_type, timestamp, source, data_json)
) AS s
ON e.event_id = s.event_id
WHEN NOT MATCHED THEN
  INSERT (event_id, event_type, timestamp, source, data)
  VALUES (s.event_id, s.event_type, s.timestamp, s.source, s.data);
```

The `snowflake-connector-python` paramstyle defaults to `pyformat` (`%s` placeholders); we'll use that for binding.

- [ ] **Step 1: Write the failing tests**

Create `ct_event_store/tests/test_snowflake_sink.py` with this exact content:

```python
"""Tests for SnowflakeSink (mock-cursor MERGE assertions)."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# We need to stub out the snowflake.connector module so importing the sink
# doesn't blow up if the package isn't installed locally.
import types
if "snowflake" not in sys.modules:
    snowflake_mod = types.ModuleType("snowflake")
    sys.modules["snowflake"] = snowflake_mod
if "snowflake.connector" not in sys.modules:
    connector_mod = types.ModuleType("snowflake.connector")

    def _connect(**kwargs):  # patched per-test as needed
        raise NotImplementedError("connect should be patched in tests")

    connector_mod.connect = _connect
    sys.modules["snowflake.connector"] = connector_mod
    sys.modules["snowflake"].connector = connector_mod

from sinks.snowflake import SnowflakeSink


class _Cursor:
    def __init__(self):
        self.executed: list[tuple[str, list]] = []

    def execute(self, sql, params=None):
        self.executed.append((sql, list(params or [])))

    def close(self):
        pass


class _Conn:
    def __init__(self):
        self.cursors_made: list[_Cursor] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self):
        c = _Cursor()
        self.cursors_made.append(c)
        return c

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _make_sink(conn):
    sink = SnowflakeSink.__new__(SnowflakeSink)
    sink._conn = conn
    sink._config = None
    return sink


def test_ensure_ready_creates_events_table():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.ensure_ready()
    sql = conn.cursors_made[0].executed[0][0]
    assert "CREATE TABLE IF NOT EXISTS events" in sql
    assert "VARIANT" in sql
    assert "TIMESTAMP_NTZ" in sql
    assert conn.commits >= 1


def test_write_batch_single_row_uses_merge():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [{
        "event_id": "e1",
        "event_type": "order_created",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"order_id": "O1"},
    }]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    assert "MERGE INTO events" in sql
    assert "WHEN NOT MATCHED THEN" in sql
    assert "PARSE_JSON" in sql
    # 1 row * 5 params = 5 params
    assert len(params) == 5
    assert params[0] == "e1"
    assert params[1] == "order_created"
    assert params[2] == "2026-04-11T13:24:55Z"
    assert params[3] == "csnx.scwt_task"
    assert json.loads(params[4]) == events[0]
    assert conn.commits == 1


def test_write_batch_multi_row_packs_into_one_merge():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [
        {"event_id": f"e{i}", "event_type": "x", "timestamp": "2026-04-11T00:00:00Z",
         "source": None, "data": {"i": i}}
        for i in range(3)
    ]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    # 3 rows * 5 params = 15
    assert len(params) == 15
    assert sql.count("(%s, %s, %s, %s, %s)") == 3
    assert "MERGE INTO events" in sql
    assert conn.commits == 1


def test_write_batch_empty_is_a_noop():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.write_batch([])
    assert len(conn.cursors_made) == 0
    assert conn.commits == 0


def test_write_batch_rolls_back_on_error():
    class _BadCursor(_Cursor):
        def execute(self, sql, params=None):
            raise RuntimeError("simulated snowflake error")

    class _BadConn(_Conn):
        def cursor(self):
            c = _BadCursor()
            self.cursors_made.append(c)
            return c

    conn = _BadConn()
    sink = _make_sink(conn)
    try:
        sink.write_batch([{"event_id": "e1", "event_type": "x",
                           "timestamp": "2026-04-11T00:00:00Z", "source": None, "data": {}}])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError to propagate")
    assert conn.rollbacks == 1
    assert conn.commits == 0


def test_close_calls_underlying_close():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.close()
    assert conn.closed
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -m pytest tests/test_snowflake_sink.py -v
```

Expected: ImportError on `from sinks.snowflake import SnowflakeSink`.

- [ ] **Step 3: Implement `SnowflakeSink`**

Create `ct_event_store/sinks/snowflake.py` with this exact content:

```python
"""SnowflakeSink — Snowflake persistence for events. Connects via
snowflake-connector-python with key-pair (preferred) or username/password auth."""

import json
import logging
from pathlib import Path

import snowflake.connector

logger = logging.getLogger(__name__)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    event_id     VARCHAR(64)  NOT NULL,
    event_type   VARCHAR(100) NOT NULL,
    timestamp    TIMESTAMP_NTZ NOT NULL,
    source       VARCHAR(100),
    data         VARIANT      NOT NULL,
    ingested_at  TIMESTAMP_NTZ NOT NULL DEFAULT CURRENT_TIMESTAMP(),
    PRIMARY KEY (event_id)
)
""".strip()


def _load_private_key_bytes(path: str, passphrase: str) -> bytes:
    """Load a PKCS#8 private key from disk and return its DER-encoded form
    suitable for snowflake-connector-python's `private_key` parameter."""
    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives import serialization

    pem_data = Path(path).read_bytes()
    p_pass = passphrase.encode() if passphrase else None
    pkey = serialization.load_pem_private_key(
        pem_data, password=p_pass, backend=default_backend()
    )
    return pkey.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


class SnowflakeSink:
    """Snowflake sink with idempotent batched MERGE."""

    def __init__(self, config):
        self._config = config
        self._conn = self._connect()

    def _connect(self):
        cfg = self._config
        if not cfg.snowflake_account:
            raise RuntimeError("SNOWFLAKE_ACCOUNT is not set")
        if not cfg.snowflake_user:
            raise RuntimeError("SNOWFLAKE_USER is not set")

        kwargs = dict(
            account=cfg.snowflake_account,
            user=cfg.snowflake_user,
            warehouse=cfg.snowflake_warehouse,
            database=cfg.snowflake_database,
            schema=cfg.snowflake_schema,
            role=cfg.snowflake_role,
            client_session_keep_alive=True,
        )

        if cfg.snowflake_private_key_path:
            kwargs["private_key"] = _load_private_key_bytes(
                cfg.snowflake_private_key_path,
                cfg.snowflake_private_key_passphrase,
            )
            logger.info("Connecting to Snowflake via key-pair auth (user=%s)", cfg.snowflake_user)
        elif cfg.snowflake_password:
            kwargs["password"] = cfg.snowflake_password
            logger.info("Connecting to Snowflake via password auth (user=%s)", cfg.snowflake_user)
        else:
            raise RuntimeError(
                "Snowflake auth not configured: set SNOWFLAKE_PRIVATE_KEY_PATH or SNOWFLAKE_PASSWORD"
            )

        return snowflake.connector.connect(**kwargs)

    def ensure_ready(self) -> None:
        cursor = self._conn.cursor()
        try:
            cursor.execute(_CREATE_TABLE_SQL)
            self._conn.commit()
            logger.info("Events table ready (Snowflake)")
        finally:
            cursor.close()

    def write_batch(self, events: list[dict]) -> None:
        if not events:
            return
        cursor = self._conn.cursor()
        try:
            row_placeholders = ",".join("(%s, %s, %s, %s, %s)" for _ in events)
            sql = (
                "MERGE INTO events AS e "
                "USING ("
                "  SELECT "
                "    event_id, "
                "    event_type, "
                "    timestamp::TIMESTAMP_NTZ AS timestamp, "
                "    source, "
                "    PARSE_JSON(data_json) AS data "
                f"  FROM VALUES {row_placeholders} "
                "       AS t(event_id, event_type, timestamp, source, data_json) "
                ") AS s "
                "ON e.event_id = s.event_id "
                "WHEN NOT MATCHED THEN "
                "  INSERT (event_id, event_type, timestamp, source, data) "
                "  VALUES (s.event_id, s.event_type, s.timestamp, s.source, s.data)"
            )
            params: list = []
            for e in events:
                params.extend([
                    e["event_id"],
                    e["event_type"],
                    e["timestamp"],
                    e.get("source"),
                    json.dumps(e),
                ])
            cursor.execute(sql, params)
            self._conn.commit()
        except Exception:
            try:
                self._conn.rollback()
            except Exception:
                pass
            raise
        finally:
            cursor.close()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
```

- [ ] **Step 4: Run the tests and confirm they pass**

```bash
cd "C:/Users/Daryl Fisher/develop/ct/ct_event_store" && python -m pytest tests/ -v
```

Expected: all tests pass — 7 buffer + 6 postgres + 6 snowflake = 19 total.

> **Note on the local snowflake import:** the test file stubs `snowflake.connector` so the test pass even when the real package isn't installed on the host. In Docker the real package is installed via requirements.txt so the import works for real.

- [ ] **Step 5: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add ct_event_store/sinks/snowflake.py ct_event_store/tests/test_snowflake_sink.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(event-store): add SnowflakeSink with key-pair and password auth"
```

---

## Phase 3 — Compose, provisioning, smoke

### Task 10: Add the `ct-event-store-snowflake` compose service

**Files:**
- Modify: `docker-compose.yml`
- Modify: `.gitignore`

- [ ] **Step 1: Read the current compose file**

```bash
cat "C:/Users/Daryl Fisher/develop/ct/docker-compose.yml" | grep -A 30 "ct-event-store:"
```

- [ ] **Step 2: Make the existing `ct-event-store` env explicit**

In `docker-compose.yml`, find the existing `ct-event-store` service block. It has an `environment:` section. Add `EVENT_SINK: postgres` and `CONSUMER_GROUP: event-store` to it (if `CONSUMER_GROUP` already exists in some form, leave it).

For example, if the existing block looks like:

```yaml
  ct-event-store:
    build:
      context: ./ct_event_store
      dockerfile: Dockerfile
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
```

Replace with (additions: `EVENT_SINK`, `CONSUMER_GROUP`):

```yaml
  ct-event-store:
    build:
      context: ./ct_event_store
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
    environment:
      EVENT_SINK: postgres
      CONSUMER_GROUP: event-store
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
```

- [ ] **Step 3: Add the new `ct-event-store-snowflake` service**

Immediately after the `ct-event-store` block, add:

```yaml
  ct-event-store-snowflake:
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
      SNOWFLAKE_PRIVATE_KEY_PASSPHRASE: ${SNOWFLAKE_PRIVATE_KEY_PASSPHRASE:-}
      SNOWFLAKE_WAREHOUSE: ${SNOWFLAKE_WAREHOUSE:-CT_INGEST_WH}
      SNOWFLAKE_DATABASE: ${SNOWFLAKE_DATABASE:-ct_events}
      SNOWFLAKE_SCHEMA: ${SNOWFLAKE_SCHEMA:-public}
      SNOWFLAKE_ROLE: ${SNOWFLAKE_ROLE:-CT_INGEST_ROLE}
    volumes:
      - ./snowflake_key.p8:/app/snowflake_key.p8:ro
    restart: unless-stopped
```

- [ ] **Step 4: Add `snowflake_key.p8` to .gitignore**

Append to `.gitignore` (create if missing):

```
# Snowflake key-pair private key (DO NOT COMMIT)
snowflake_key.p8
snowflake_key.pub
```

- [ ] **Step 5: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add docker-compose.yml .gitignore
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(compose): add ct-event-store-snowflake service for parallel-run cutover"
```

> **Do not yet run `docker compose up -d --build ct-event-store-snowflake`** — Snowflake provisioning (Task 11) and the key-pair file (Task 12) must come first or the container will crash-loop on startup with auth errors.

---

### Task 11: USER STEP — Provision Snowflake account

**Files:** none modified. User runs SQL manually.

This task is performed by the user against their Snowflake account on GCP us-central1. The implementer SHOULD NOT attempt this — they don't have ACCOUNTADMIN credentials.

- [ ] **Step 1 (user): Connect to Snowflake as ACCOUNTADMIN** (Snowsight UI or SnowSQL CLI).

- [ ] **Step 2 (user): Run the provisioning SQL**

```sql
-- Compute warehouse for ingest
CREATE WAREHOUSE IF NOT EXISTS CT_INGEST_WH
  WAREHOUSE_SIZE = XSMALL
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;

-- Database + schema
CREATE DATABASE IF NOT EXISTS ct_events;
CREATE SCHEMA  IF NOT EXISTS ct_events.public;

-- Service-account role
CREATE ROLE IF NOT EXISTS CT_INGEST_ROLE;
GRANT USAGE  ON WAREHOUSE CT_INGEST_WH      TO ROLE CT_INGEST_ROLE;
GRANT USAGE  ON DATABASE  ct_events         TO ROLE CT_INGEST_ROLE;
GRANT USAGE  ON SCHEMA    ct_events.public  TO ROLE CT_INGEST_ROLE;
GRANT CREATE TABLE ON SCHEMA ct_events.public TO ROLE CT_INGEST_ROLE;
GRANT INSERT, SELECT, UPDATE ON ALL TABLES IN SCHEMA ct_events.public TO ROLE CT_INGEST_ROLE;
GRANT INSERT, SELECT, UPDATE ON FUTURE TABLES IN SCHEMA ct_events.public TO ROLE CT_INGEST_ROLE;
```

The `CREATE USER` statement is held back until Task 12 because it needs the public key.

- [ ] **Step 3 (implementer): Wait for user confirmation**

The implementer should pause here and confirm with the user that the SQL ran without error. Do not proceed until confirmed.

---

### Task 12: USER STEP — Generate key-pair, create user, configure .env

**Files:**
- Create (uncommitted, in repo root): `snowflake_key.p8`, `snowflake_key.pub`
- Modify (uncommitted, in repo root): `.env`

- [ ] **Step 1 (user): Generate the key-pair**

From the repo root:

```bash
openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out snowflake_key.p8 -nocrypt
openssl rsa -in snowflake_key.p8 -pubout -out snowflake_key.pub
```

Verify both files exist and `snowflake_key.p8` is in `.gitignore`:

```bash
ls -la snowflake_key.p8 snowflake_key.pub
git check-ignore snowflake_key.p8 snowflake_key.pub
```

- [ ] **Step 2 (user): Create the Snowflake user with public key**

Read the public key contents:

```bash
cat snowflake_key.pub
```

Strip the `-----BEGIN PUBLIC KEY-----` and `-----END PUBLIC KEY-----` lines and any newlines so you have one continuous base64 string. Then run in Snowflake:

```sql
CREATE USER IF NOT EXISTS CT_INGEST_USER
  DEFAULT_ROLE      = CT_INGEST_ROLE
  DEFAULT_WAREHOUSE = CT_INGEST_WH
  RSA_PUBLIC_KEY    = '<paste the stripped key here>';

GRANT ROLE CT_INGEST_ROLE TO USER CT_INGEST_USER;
```

- [ ] **Step 3 (user): Add Snowflake env vars to `.env`**

Append these lines to the project root `.env` file (replace `<account_id>` with your Snowflake account locator):

```
SNOWFLAKE_ACCOUNT=<account_id>.us-central1.gcp
SNOWFLAKE_USER=CT_INGEST_USER
SNOWFLAKE_WAREHOUSE=CT_INGEST_WH
SNOWFLAKE_ROLE=CT_INGEST_ROLE
SNOWFLAKE_DATABASE=ct_events
SNOWFLAKE_SCHEMA=public
```

The `<account_id>` is the part of the Snowflake URL before `.snowflakecomputing.com` (e.g. if your Snowsight URL is `https://abc12345.us-central1.gcp.snowflakecomputing.com`, the account is `abc12345.us-central1.gcp`).

- [ ] **Step 4 (implementer): Wait for user confirmation**

Confirm with the user that key-pair generation, user creation, and `.env` updates are complete before proceeding.

---

### Task 13: Bring up the Snowflake-bound worker and verify

**Files:** none modified. Verification only.

- [ ] **Step 1: Build and start the new service**

```bash
cd "C:/Users/Daryl Fisher/develop/ct" && docker compose up -d --build ct-event-store-snowflake
sleep 8
docker compose logs ct-event-store-snowflake --tail 30
```

Expected log lines (in order):
- `Event Store starting -- sink=snowflake batch_size=500 flush_interval_s=10.0`
- `Connecting to Snowflake via key-pair auth (user=CT_INGEST_USER)`
- `Events table ready (Snowflake)`
- `Created consumer group 'event-store-snowflake' on stream 'ct.events'` *or* `Consumer group 'event-store-snowflake' already exists`
- `Event Store consuming from 'ct.events' (group=event-store-snowflake)`

Common failures:
- `SNOWFLAKE_ACCOUNT is not set` → `.env` not loaded (re-run `docker compose up`).
- `Could not authenticate` / `JWT token is invalid` → public key in Snowflake doesn't match private key on disk; re-run Task 12.
- `Network error connecting to ...` → wrong region in `SNOWFLAKE_ACCOUNT` (should end with `.us-central1.gcp`).

If you see any error, STOP and report verbatim.

- [ ] **Step 2: Confirm both event-store services are running**

```bash
docker compose ps --format "table {{.Service}}\t{{.Status}}" | grep event-store
```

Expected:
```
ct-event-store               Up <time>
ct-event-store-snowflake     Up <time>
```

- [ ] **Step 3: Emit synthetic events and verify they land in BOTH stores**

```bash
docker compose exec -T redis redis-cli XADD ct.events '*' data '{"event_type":"phase3_smoke","event_id":"phase3-smoke-1","timestamp":"2026-05-05T01:00:00Z","source":"test","data":{}}'
docker compose exec -T redis redis-cli XADD ct.events '*' data '{"event_type":"phase3_smoke","event_id":"phase3-smoke-2","timestamp":"2026-05-05T01:00:01Z","source":"test","data":{}}'
sleep 12
```

Verify Postgres has them:

```bash
PGPASSWORD='<DB_PASSWORD>' psql -h localhost -p 5555 -U csnx -d ct_events -c "SELECT event_id FROM events WHERE event_id LIKE 'phase3-smoke-%' ORDER BY event_id;"
```

Expected: rows for `phase3-smoke-1` and `phase3-smoke-2`.

Verify Snowflake has them — using SnowSQL or Snowsight:

```sql
USE WAREHOUSE CT_INGEST_WH;
USE DATABASE ct_events;
USE SCHEMA public;
SELECT event_id FROM events WHERE event_id LIKE 'phase3-smoke-%' ORDER BY event_id;
```

Expected: same two rows.

- [ ] **Step 4: Cleanup the smoke events**

```bash
PGPASSWORD='...' psql -h localhost -p 5555 -U csnx -d ct_events -c "DELETE FROM events WHERE event_id LIKE 'phase3-smoke-%';"
```

```sql
DELETE FROM events WHERE event_id LIKE 'phase3-smoke-%';
```

- [ ] **Step 5: No commit (verification only)**

If everything passes, the parallel run is live. New events flow into both Postgres (legacy) and Snowflake (new).

---

## Phase 4 — Backfill historical events

### Task 14: Backfill script

**Files:**
- Create: `scripts/backfill_events_to_snowflake.py`

The script reads from Postgres `ct_events.events` in chunks ordered by primary key (`id`), and `MERGE`s each chunk into Snowflake. Idempotent: re-running merges only new rows.

- [ ] **Step 1: Create the script**

Create `scripts/backfill_events_to_snowflake.py` with this exact content:

```python
"""One-shot backfill of historical events from Postgres ct_events.events into
Snowflake events. Idempotent — safe to re-run; MERGE skips rows already present.

Usage (from repo root, with Cloud SQL proxy running on :5555 and .env configured):

    python scripts/backfill_events_to_snowflake.py --batch 1000

The script reads the same env vars the worker uses (SNOWFLAKE_*, plus
DB_PASSWORD for Postgres) so configure them in .env.
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import pg8000.dbapi as pg

# Reuse the Snowflake sink so the MERGE stays in one place.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ct_event_store"))
from config import Config  # noqa: E402
from sinks.snowflake import SnowflakeSink  # noqa: E402


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
)
logger = logging.getLogger("backfill")


def _connect_postgres_via_proxy() -> "pg.Connection":
    """Connect to ct_events through the Cloud SQL Auth Proxy on localhost:5555."""
    password = os.getenv("DB_PASSWORD") or ""
    if not password:
        raise SystemExit("DB_PASSWORD must be set in env (.env or shell)")
    return pg.connect(
        host="localhost",
        port=5555,
        user=os.getenv("DB_USER", "csnx"),
        password=password,
        database=os.getenv("DB_NAME", "ct_events"),
    )


def _fetch_chunk(pg_conn, last_id: int, limit: int) -> list[dict]:
    """Fetch one chunk of events newer than `last_id`. Returns a list of event
    dicts shaped exactly like a worker-processed event."""
    cursor = pg_conn.cursor()
    try:
        cursor.execute(
            """
            SELECT id, event_id, event_type, timestamp, source, data
            FROM events
            WHERE id > %s
            ORDER BY id
            LIMIT %s
            """,
            (last_id, limit),
        )
        rows = cursor.fetchall()
    finally:
        cursor.close()

    events: list[dict] = []
    for row_id, event_id, event_type, ts, source, data_json in rows:
        # data_json may already be a dict (pg8000 returns JSONB as Python objects)
        # or a string depending on driver version. Normalise to dict.
        if isinstance(data_json, str):
            data = json.loads(data_json)
        else:
            data = data_json or {}
        events.append({
            "_pk": row_id,                               # internal: tracks pagination
            "event_id": event_id,
            "event_type": event_type,
            # Convert timestamptz to ISO 8601 string (Snowflake parses on MERGE)
            "timestamp": ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            "source": source,
            "data": data,
        })
    return events


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--batch", type=int, default=1000,
                    help="rows per fetch+MERGE batch (default 1000)")
    ap.add_argument("--start-after-id", type=int, default=0,
                    help="resume from this Postgres `id` (exclusive); default 0 = beginning")
    args = ap.parse_args()

    config = Config()
    if config.event_sink.lower() != "snowflake":
        logger.warning("EVENT_SINK is %r; backfill always writes to Snowflake regardless",
                       config.event_sink)

    sink = SnowflakeSink(config)
    sink.ensure_ready()

    pg_conn = _connect_postgres_via_proxy()

    last_id = args.start_after_id
    total_merged = 0
    try:
        while True:
            chunk = _fetch_chunk(pg_conn, last_id, args.batch)
            if not chunk:
                break
            # Strip internal _pk before passing to sink
            events_to_merge = [{k: v for k, v in e.items() if k != "_pk"} for e in chunk]
            sink.write_batch(events_to_merge)
            total_merged += len(chunk)
            last_id = chunk[-1]["_pk"]
            logger.info("Merged %d rows (last_id=%d, total=%d)",
                        len(chunk), last_id, total_merged)
    finally:
        try:
            pg_conn.close()
        except Exception:
            pass
        sink.close()

    logger.info("Backfill complete: %d rows merged", total_merged)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Verify it parses**

```bash
cd "C:/Users/Daryl Fisher/develop/ct" && python -c "import py_compile; py_compile.compile('scripts/backfill_events_to_snowflake.py', doraise=True); print('OK')"
```

Expected: `OK`.

- [ ] **Step 3: Commit**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add scripts/backfill_events_to_snowflake.py
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(scripts): add Postgres → Snowflake events backfill script"
```

---

### Task 15: USER STEP — Run the backfill

**Files:** none modified.

This is a user-driven task because it requires DB credentials and may take a while depending on history size.

- [ ] **Step 1 (user): Confirm the Cloud SQL proxy is running on :5555**

```bash
nc -z localhost 5555 && echo "proxy up" || echo "proxy DOWN — run: cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555"
```

- [ ] **Step 2 (user): Confirm the worker is currently running**

While the backfill is running, the live `ct-event-store-snowflake` worker is also writing new events. That's fine — MERGE handles overlap.

```bash
docker compose ps --format "table {{.Service}}\t{{.Status}}" | grep snowflake
```

- [ ] **Step 3 (user): Run the backfill**

From the repo root, with `.env` loaded into the shell (or use a tool like `direnv`):

```bash
# PowerShell:
$env:DB_PASSWORD = "<password from ct_api/.env>"
python scripts/backfill_events_to_snowflake.py --batch 1000

# OR Bash:
DB_PASSWORD='<password>' python scripts/backfill_events_to_snowflake.py --batch 1000
```

Expected log shape:

```
2026-05-05 01:00:00 INFO     [SnowflakeSink] Connecting to Snowflake via key-pair auth ...
2026-05-05 01:00:01 INFO     [SnowflakeSink] Events table ready (Snowflake)
2026-05-05 01:00:03 INFO     [backfill] Merged 1000 rows (last_id=1000, total=1000)
2026-05-05 01:00:05 INFO     [backfill] Merged 1000 rows (last_id=2000, total=2000)
...
2026-05-05 01:05:00 INFO     [backfill] Backfill complete: N rows merged
```

If the script crashes part-way (network blip etc.), you can resume from `--start-after-id <last_id_from_log>`.

- [ ] **Step 4 (implementer): Wait for user confirmation**

---

## Phase 5 — Validate and cut over

### Task 16: Validate counts and spot-check

**Files:** none modified. Verification only.

- [ ] **Step 1: Compare daily counts**

In Postgres:

```sql
SELECT DATE(timestamp) AS day, COUNT(*) AS n
  FROM events
 GROUP BY day
 ORDER BY day;
```

In Snowflake:

```sql
USE WAREHOUSE CT_INGEST_WH;
USE DATABASE ct_events;
USE SCHEMA public;

SELECT DATE(timestamp) AS day, COUNT(*) AS n
  FROM events
 GROUP BY day
 ORDER BY day;
```

Expected: every Postgres row matches a Snowflake row for each day. Snowflake may have more rows for the most recent day if the cutover happened mid-day (Snowflake has all events forward, Postgres has all events including any that arrived between the backfill and now).

A small tail-discrepancy of <1% on the latest day is acceptable. Anything bigger means MERGE missed something — investigate before continuing.

- [ ] **Step 2: Spot-check 10 random event_ids**

Pick 10 random event_ids from a Postgres query:

```sql
SELECT event_id FROM events ORDER BY RANDOM() LIMIT 10;
```

Confirm each exists in Snowflake with identical `data`:

```sql
SELECT event_id, data FROM events WHERE event_id IN ('id1', 'id2', ...);
```

`data` should round-trip identically (note Snowflake VARIANT pretty-prints differently than Postgres JSONB but the *content* must match).

- [ ] **Step 3: No commit (verification only)**

---

### Task 17: USER STEP — Retire the Postgres consumer

**Files:**
- Modify: `docker-compose.yml`

After Task 16 passes, the Postgres-bound `ct-event-store` is no longer needed for new events. Postgres `events` table can stay as a frozen archive or be dropped — user's call.

- [ ] **Step 1 (user): Stop the legacy Postgres consumer**

```bash
docker compose stop ct-event-store
```

- [ ] **Step 2 (user): Drop the Redis consumer group (optional)**

This frees up the pending list in Redis for that group. Optional cleanup:

```bash
docker compose exec -T redis redis-cli XGROUP DESTROY ct.events event-store
```

- [ ] **Step 3 (user/implementer): Remove the legacy compose service**

In `docker-compose.yml`, remove the entire `ct-event-store:` service block (NOT the `ct-event-store-snowflake:` block).

Optionally rename the remaining `ct-event-store-snowflake` service to `ct-event-store` for tidiness:
- Change the service name in compose.
- Change the consumer group name from `event-store-snowflake` to `event-store` (this means the new consumer starts fresh from the stream tail, so emit a marker event after the rename to confirm processing — same procedure as Task 13 step 3).

If you do rename, also drop the old `event-store-snowflake` consumer group.

- [ ] **Step 4: Commit the compose change**

```bash
git -C "C:/Users/Daryl Fisher/develop/ct" add docker-compose.yml
git -C "C:/Users/Daryl Fisher/develop/ct" commit -m "feat(compose): retire legacy Postgres ct-event-store after Snowflake cutover"
```

- [ ] **Step 5 (user, optional): Drop the Postgres `events` table**

Only do this if you're sure you won't want to query the Postgres archive. Otherwise leave it as a cold backup.

```sql
-- In ct_events Postgres
DROP TABLE events;
```

Or rename it for archival:

```sql
ALTER TABLE events RENAME TO events_archived_2026_05_05;
```

- [ ] **Step 6: No further commit unless steps 3 or 5 changed files**

---

## Self-review notes (for the implementer)

After completing all tasks, run:

```bash
docker compose ps --format "table {{.Service}}\t{{.Status}}"
docker compose logs ct-event-store-snowflake --tail 30
cd ct_event_store && python -m pytest tests/ -v
```

Expected:
- `ct-event-store-snowflake` (or renamed `ct-event-store`) is the only event-store service, and it's `Up`.
- Worker logs show events flowing through (`Stored N events` lines).
- All 19 unit tests pass.

Open the spec at `docs/superpowers/specs/2026-05-05-event-store-snowflake-design.md` and skim each section. For each requirement, confirm there's a corresponding task above. Known intentional gaps (documented in the spec's "Out of scope" section):

- ct_data migration (separate brainstorm).
- Snowpipe / Snowpipe Streaming (defer until volume demands it).
- Schema-evolution framework, retention policies, time-travel, search optimization.

If something else looks missing, raise it before merging.
