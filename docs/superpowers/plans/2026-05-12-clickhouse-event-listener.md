# ClickHouse Event Listener Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a third Redis-stream listener to `ct_event_store` that persists every event in `ct.events` to a ClickHouse Cloud database, deployed as a sibling Docker container alongside the existing Snowflake and Postgres listeners.

**Architecture:** Implement a new `ClickHouseSink` against the existing `EventSink` protocol (`ensure_ready / write_batch / close`). Wire it into the sink-selection branch in `service.py`. Run as a third compose service with its own Redis consumer group (`event-store-clickhouse`) so it consumes the stream in parallel and independently.

**Tech Stack:** Python 3.12, `clickhouse-connect`, Redis Streams, Docker Compose, `pytest`. ClickHouse Cloud (HTTPS:8443, user/password auth).

**Spec:** `docs/superpowers/specs/2026-05-12-clickhouse-event-listener-design.md`

---

## File Structure

| Path | Action | Responsibility |
|---|---|---|
| `ct_event_store/sinks/clickhouse.py` | **Create** | `ClickHouseSink` class — implements EventSink protocol for ClickHouse Cloud |
| `ct_event_store/tests/test_clickhouse_sink.py` | **Create** | Unit tests with a fake `clickhouse_connect` client |
| `ct_event_store/config.py` | **Modify** | Add `CLICKHOUSE_*` env-var fields to `Config` dataclass |
| `ct_event_store/service.py` | **Modify** | Add `clickhouse` branch in `_build_sink()` |
| `ct_event_store/requirements.txt` | **Modify** | Add `clickhouse-connect` dependency |
| `docker-compose.yml` | **Modify** | Add `ct-event-store-clickhouse` service |

Tasks 1–4 are TDD slices on the sink itself. Task 5 wires it into the service. Task 6 adds Docker deployment. Task 7 is post-merge manual verification.

---

### Task 1: Add `clickhouse-connect` dependency + Config fields

**Files:**
- Modify: `ct_event_store/requirements.txt`
- Modify: `ct_event_store/config.py`

- [ ] **Step 1: Add the dependency**

Edit `ct_event_store/requirements.txt` — add the line `clickhouse-connect>=0.7.0`. After edit the file should read:

```
redis>=5.0.0
cloud-sql-python-connector>=1.12.0
pg8000>=1.31.0
python-dotenv>=1.0.0
snowflake-connector-python>=3.7.0
clickhouse-connect>=0.7.0
cryptography>=42.0.0
pytest>=8.0.0
```

- [ ] **Step 2: Add `CLICKHOUSE_*` fields to `Config`**

Edit `ct_event_store/config.py`. At the end of the `Config` dataclass (after the existing Snowflake fields), append:

```python
    # --- ClickHouse (used when event_sink == "clickhouse") ---
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8443")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "ct_events"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")
```

- [ ] **Step 3: Verify the file parses**

Run from `ct_event_store/`:

```
python -c "from config import Config; c = Config(); print(c.clickhouse_database)"
```

Expected output: `ct_events`

- [ ] **Step 4: Commit**

```bash
git add ct_event_store/requirements.txt ct_event_store/config.py
git commit -m "feat(event_store): add ClickHouse config and dependency"
```

---

### Task 2: TDD `ensure_ready()` — creates the events table

**Files:**
- Create: `ct_event_store/tests/test_clickhouse_sink.py`
- Create: `ct_event_store/sinks/clickhouse.py`

- [ ] **Step 1: Write the failing test**

Create `ct_event_store/tests/test_clickhouse_sink.py` with the following content. This includes a fake `clickhouse_connect` module so the test can run without the real package being importable:

```python
"""Tests for ClickHouseSink (fake-client assertions)."""

import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeClient:
    def __init__(self):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self.closed = False

    def command(self, sql):
        self.commands.append(sql)

    def insert(self, table, rows, column_names=None):
        self.inserts.append({"table": table, "rows": list(rows), "columns": list(column_names or [])})

    def close(self):
        self.closed = True


def _install_fake_clickhouse_connect(client: _FakeClient):
    """Stub `clickhouse_connect` so importing the sink works without the real lib."""
    mod = types.ModuleType("clickhouse_connect")

    def get_client(**kwargs):
        client.connect_kwargs = kwargs
        return client

    mod.get_client = get_client
    sys.modules["clickhouse_connect"] = mod


# Install a default stub at import time so `from sinks.clickhouse import ...` works.
_install_fake_clickhouse_connect(_FakeClient())

from sinks.clickhouse import ClickHouseSink  # noqa: E402


def _make_sink(client: _FakeClient):
    sink = ClickHouseSink.__new__(ClickHouseSink)
    sink._client = client
    sink._config = None
    sink._database = "ct_events"
    return sink


def test_ensure_ready_creates_events_table():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.ensure_ready()
    # Should issue CREATE DATABASE then CREATE TABLE
    joined = " ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS ct_events" in joined
    assert "CREATE TABLE IF NOT EXISTS" in joined
    assert "events" in joined
    assert "ReplacingMergeTree" in joined
    assert "LowCardinality(Nullable(String))" in joined  # source column
    assert "DateTime64(3)" in joined
    assert "PARTITION BY toYYYYMM(timestamp)" in joined
```

- [ ] **Step 2: Run the test — expect it to fail (module missing)**

Run from `ct_event_store/`:

```
python -m pytest tests/test_clickhouse_sink.py -v
```

Expected: `ModuleNotFoundError: No module named 'sinks.clickhouse'` or `ImportError`. The failure proves we have nothing yet.

- [ ] **Step 3: Create the sink with just enough to pass**

Create `ct_event_store/sinks/clickhouse.py`:

```python
"""ClickHouseSink — ClickHouse Cloud persistence for events.

Connects via clickhouse-connect over HTTPS. Idempotent on event_id via
ReplacingMergeTree(ingested_at): duplicates collapse on background merge.
"""

import json
import logging

import clickhouse_connect

logger = logging.getLogger(__name__)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS {db}.events (
    event_id     String,
    event_type   LowCardinality(String),
    timestamp    DateTime64(3),
    source       LowCardinality(Nullable(String)),
    data         String,
    ingested_at  DateTime DEFAULT now()
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(timestamp)
ORDER BY (event_type, timestamp, event_id)
""".strip()


class ClickHouseSink:
    """ClickHouse sink. Idempotency relies on ReplacingMergeTree merge."""

    def __init__(self, config):
        self._config = config
        self._database = config.clickhouse_database
        self._client = self._connect()

    def _connect(self):
        cfg = self._config
        if not cfg.clickhouse_host:
            raise RuntimeError("CLICKHOUSE_HOST is not set")
        if not cfg.clickhouse_user:
            raise RuntimeError("CLICKHOUSE_USER is not set")
        if not cfg.clickhouse_password:
            raise RuntimeError("CLICKHOUSE_PASSWORD is not set")
        logger.info(
            "Connecting to ClickHouse host=%s db=%s user=%s secure=%s",
            cfg.clickhouse_host, cfg.clickhouse_database, cfg.clickhouse_user, cfg.clickhouse_secure,
        )
        return clickhouse_connect.get_client(
            host=cfg.clickhouse_host,
            port=cfg.clickhouse_port,
            username=cfg.clickhouse_user,
            password=cfg.clickhouse_password,
            database=cfg.clickhouse_database,
            secure=cfg.clickhouse_secure,
        )

    def ensure_ready(self) -> None:
        self._client.command(f"CREATE DATABASE IF NOT EXISTS {self._database}")
        self._client.command(_CREATE_TABLE_SQL.format(db=self._database))
        logger.info("Events table ready (ClickHouse)")

    def write_batch(self, events: list[dict]) -> None:
        raise NotImplementedError  # filled in by Task 3

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
```

- [ ] **Step 4: Run the test — expect PASS**

```
python -m pytest tests/test_clickhouse_sink.py::test_ensure_ready_creates_events_table -v
```

Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add ct_event_store/sinks/clickhouse.py ct_event_store/tests/test_clickhouse_sink.py
git commit -m "feat(event_store): ClickHouseSink.ensure_ready creates events table"
```

---

### Task 3: TDD `write_batch()` — single row insert

**Files:**
- Modify: `ct_event_store/tests/test_clickhouse_sink.py`
- Modify: `ct_event_store/sinks/clickhouse.py`

- [ ] **Step 1: Add the failing test**

Append to `ct_event_store/tests/test_clickhouse_sink.py`:

```python
def test_write_batch_single_row_inserts_one_row():
    client = _FakeClient()
    sink = _make_sink(client)
    events = [{
        "event_id": "e1",
        "event_type": "order_created",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"order_id": "O1"},
    }]
    sink.write_batch(events)
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "events"
    assert call["columns"] == ["event_id", "event_type", "timestamp", "source", "data"]
    assert len(call["rows"]) == 1
    row = call["rows"][0]
    assert row[0] == "e1"
    assert row[1] == "order_created"
    assert row[2] == "2026-04-11T13:24:55Z"
    assert row[3] == "csnx.scwt_task"
    # data column is JSON string of the full event
    assert json.loads(row[4]) == events[0]
```

- [ ] **Step 2: Run the test — expect FAIL**

```
python -m pytest tests/test_clickhouse_sink.py::test_write_batch_single_row_inserts_one_row -v
```

Expected: `NotImplementedError`.

- [ ] **Step 3: Implement `write_batch`**

In `ct_event_store/sinks/clickhouse.py`, replace the `write_batch` method body:

```python
    def write_batch(self, events: list[dict]) -> None:
        if not events:
            return
        rows = [
            (
                e["event_id"],
                e["event_type"],
                e["timestamp"],
                e.get("source"),
                json.dumps(e),
            )
            for e in events
        ]
        self._client.insert(
            "events",
            rows,
            column_names=["event_id", "event_type", "timestamp", "source", "data"],
        )
```

- [ ] **Step 4: Run the test — expect PASS**

```
python -m pytest tests/test_clickhouse_sink.py::test_write_batch_single_row_inserts_one_row -v
```

Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add ct_event_store/sinks/clickhouse.py ct_event_store/tests/test_clickhouse_sink.py
git commit -m "feat(event_store): ClickHouseSink.write_batch single-row insert"
```

---

### Task 4: TDD remaining `write_batch` behaviors

**Files:**
- Modify: `ct_event_store/tests/test_clickhouse_sink.py`

These tests pin down multi-row batches, the empty-batch no-op, NULL source handling, error propagation, and `close()`. The implementation from Task 3 should already satisfy them — we just lock the behavior in.

- [ ] **Step 1: Add the failing/regression tests**

Append to `ct_event_store/tests/test_clickhouse_sink.py`:

```python
def test_write_batch_multi_row_one_insert_call():
    client = _FakeClient()
    sink = _make_sink(client)
    events = [
        {"event_id": f"e{i}", "event_type": "x", "timestamp": "2026-04-11T00:00:00Z",
         "source": None, "data": {"i": i}}
        for i in range(3)
    ]
    sink.write_batch(events)
    # One insert call covering all 3 rows
    assert len(client.inserts) == 1
    assert len(client.inserts[0]["rows"]) == 3
    # None source must round-trip as Python None (NULL in ClickHouse)
    for row in client.inserts[0]["rows"]:
        assert row[3] is None


def test_write_batch_empty_is_noop():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.write_batch([])
    assert client.inserts == []


def test_write_batch_propagates_client_error():
    class _BadClient(_FakeClient):
        def insert(self, table, rows, column_names=None):
            raise RuntimeError("simulated clickhouse error")

    client = _BadClient()
    sink = _make_sink(client)
    try:
        sink.write_batch([{
            "event_id": "e1", "event_type": "x",
            "timestamp": "2026-04-11T00:00:00Z", "source": None, "data": {},
        }])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError to propagate")


def test_close_calls_underlying_close():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.close()
    assert client.closed
```

- [ ] **Step 2: Run all sink tests — expect ALL PASS**

```
python -m pytest tests/test_clickhouse_sink.py -v
```

Expected: 6 passed total (the 2 from earlier tasks plus the 4 new ones).

- [ ] **Step 3: Commit**

```bash
git add ct_event_store/tests/test_clickhouse_sink.py
git commit -m "test(event_store): cover ClickHouseSink multi-row, empty, errors, close"
```

---

### Task 5: Wire `clickhouse` branch into the service

**Files:**
- Modify: `ct_event_store/service.py:17-26`

- [ ] **Step 1: Inspect current `_build_sink`**

Open `ct_event_store/service.py`. The current `_build_sink` looks like this:

```python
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
```

- [ ] **Step 2: Add the `clickhouse` branch**

Replace `_build_sink` with:

```python
def _build_sink(config: Config):
    """Pick a sink implementation based on config.event_sink."""
    sink_name = config.event_sink.lower().strip()
    if sink_name == "postgres":
        from sinks.postgres import PostgresSink
        return PostgresSink(config)
    if sink_name == "snowflake":
        from sinks.snowflake import SnowflakeSink
        return SnowflakeSink(config)
    if sink_name == "clickhouse":
        from sinks.clickhouse import ClickHouseSink
        return ClickHouseSink(config)
    raise ValueError(
        f"Unknown EVENT_SINK: {config.event_sink!r} "
        "(expected 'postgres', 'snowflake', or 'clickhouse')"
    )
```

- [ ] **Step 3: Verify imports parse**

Run from `ct_event_store/`:

```
python -c "from service import _build_sink; print('ok')"
```

Expected output: `ok`

- [ ] **Step 4: Run full test suite to make sure nothing regressed**

```
python -m pytest -v
```

Expected: all existing tests still pass (Postgres, Snowflake, buffer, and the new ClickHouse tests).

- [ ] **Step 5: Commit**

```bash
git add ct_event_store/service.py
git commit -m "feat(event_store): wire clickhouse branch into _build_sink"
```

---

### Task 6: Add the Docker Compose service

**Files:**
- Modify: `docker-compose.yml`

- [ ] **Step 1: Add the new service**

Insert the following service block into `docker-compose.yml` immediately after the `ct-event-store-snowflake` block (and before `ct-accumulator`). Use the exact indentation used by the surrounding services (2 spaces for the service key, 4 spaces for fields):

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

- [ ] **Step 2: Validate compose syntax**

Run from the repo root:

```
docker compose config --quiet
```

Expected: no output, exit code 0. Any YAML or schema error will be printed.

- [ ] **Step 3: Confirm `.env` requirements (do not commit secrets)**

Tell the user they need to add three values to the repo-root `.env` before bringing the container up:

```
CLICKHOUSE_HOST=<ClickHouse Cloud hostname>
CLICKHOUSE_USER=<service user>
CLICKHOUSE_PASSWORD=<service user password>
```

(Optionally `CLICKHOUSE_DATABASE` if not using `ct_events`.) Do NOT commit `.env`.

- [ ] **Step 4: Commit**

```bash
git add docker-compose.yml
git commit -m "feat(compose): add ct-event-store-clickhouse listener"
```

---

### Task 7: Manual end-to-end verification

This task is run by the operator after `.env` has the ClickHouse credentials filled in. No code changes; no commit.

- [ ] **Step 1: Build and start the new service**

From the repo root:

```
docker compose up -d --build ct-event-store-clickhouse
```

- [ ] **Step 2: Watch the container logs**

```
docker compose logs -f ct-event-store-clickhouse
```

Expected within ~10 seconds:
- `Connecting to ClickHouse host=...`
- `Events table ready (ClickHouse)`
- `Consumer group 'event-store-clickhouse' …`
- `Event Store consuming from 'ct.events' (group=event-store-clickhouse)`

Then, as CDC events flow: periodic `Stored 100 events` log lines.

- [ ] **Step 3: Verify Redis consumer group**

```
docker compose exec redis redis-cli XINFO GROUPS ct.events
```

Expected: three groups listed — `event-store`, `event-store-snowflake`, `event-store-clickhouse`. The new group's `pending` count should hover near 0 once the initial backlog drains.

- [ ] **Step 4: Verify rows landing in ClickHouse Cloud**

In the ClickHouse Cloud SQL console:

```sql
SELECT count(), min(timestamp), max(timestamp) FROM ct_events.events;
SELECT count() FROM ct_events.events FINAL;  -- dedup-aware count
SELECT event_type, count() FROM ct_events.events GROUP BY event_type ORDER BY count() DESC;
```

Expected: counts increase over time and align (within seconds of lag) with the Snowflake side.

- [ ] **Step 5: A/B sanity check against Snowflake**

Pick a recent 1-hour window. In Snowflake:

```sql
SELECT event_type, COUNT(*) FROM events
WHERE timestamp >= DATEADD(hour, -1, CURRENT_TIMESTAMP())
GROUP BY event_type ORDER BY 2 DESC;
```

In ClickHouse:

```sql
SELECT event_type, count() FROM ct_events.events FINAL
WHERE timestamp >= now() - INTERVAL 1 HOUR
GROUP BY event_type ORDER BY count() DESC;
```

Counts should match. Small drift during high-velocity periods is OK (both sinks ack-on-flush, so they may be a batch apart).

---

## Self-Review Notes

- **Spec coverage:** Every section of the spec (architecture, schema, sink contract, idempotency, configuration, deployment, error handling, testing) maps to a task above (Tasks 2, 2, 3+4, 3+4, 1, 6, 5+inherited-from-service, 2/3/4/7 respectively).
- **No placeholders:** Every code change shows exact content; every command shows expected output.
- **Type consistency:** `ClickHouseSink` method names and signatures match the `EventSink` protocol (`ensure_ready`, `write_batch`, `close`) used by `PostgresSink` and `SnowflakeSink`. The fake test client uses `command()`, `insert(table, rows, column_names=...)`, `close()` — these are real `clickhouse_connect.Client` method names.
- **Idempotency:** Relies on `ReplacingMergeTree(ingested_at)` per spec; no synchronous-dedup code path is introduced.
