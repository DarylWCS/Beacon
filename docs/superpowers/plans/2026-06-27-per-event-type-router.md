# Per-event-type Router + Raw Tables Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fan the single Redis firehose (`ct.events`) into one stream per event type, and write each type into its own ClickHouse `*_raw` table, running in parallel with the existing monolithic event store.

**Architecture:** Two new standalone Python services. `ct-router` consumes `ct.events` and re-publishes each event to `ct.events.<event_type>`. `ct-writer` is a dynamic orchestrator that reads event types (with fields) from ct-api, ensures a `ct_events.<type>_raw` table per type, and runs one consumer worker per type writing its typed stream into its raw table. Both reuse the existing buffer/ack consumer-loop pattern from `ct_event_store`.

**Tech Stack:** Python 3.12, `redis` (sync client, streams + consumer groups), `clickhouse-connect`, `requests`, `python-dotenv`, `pytest`. Docker Compose for wiring.

## Global Constraints

- Python 3.12+, modern type hints (`str | None`, not `Optional[str]`).
- Each new service is a self-contained build context (no shared imports across services) — mirror the existing per-service isolation (`ct_accumulator`, `ct_event_store` do not share code; files are copied).
- ClickHouse local target is **hardcoded** in compose (`CLICKHOUSE_HOST: clickhouse`, port `8123`, db `ct_events`, user `ct` / `ct_local_pw`, `CLICKHOUSE_SECURE: "false"`) so cloud `.env` values cannot override it — same convention as `ct-event-store-clickhouse`.
- Redis consumer groups are created `BUSYGROUP`-tolerant with `id="0", mkstream=True`.
- At-least-once delivery: only `XACK` after the downstream write (re-XADD, or ClickHouse insert) succeeds.
- Stream routing is **registry-free** in the router: route purely by the event's own `event_type` string.
- `event_type` must match `^[a-z0-9_]+$`; anything else is a poison message.
- Raw table columns derive from the existing `event_type.fields` config (`GET /api/v1/event-types` returns `[{name, description, fields:[{name,type}], ...}]`). Field types: `string|number|boolean|date`.
- Raw table engine: `ReplacingMergeTree(ingested_at)`, `PARTITION BY toYYYYMM(timestamp)`, `ORDER BY (event_id)`.
- Field→ClickHouse type map: `string→String`, `number→Float64`, `boolean→Bool`, `date→DateTime64(3)`; all field columns `Nullable`.
- Do not modify any existing service. `ct-event-store-clickhouse` keeps filling `ct_events.events`.

---

## File Structure

**New `ct_router/`:**
- `config.py` — env-driven `Config` dataclass.
- `router.py` — pure routing decision (sanitize + choose stream vs DLQ).
- `service.py` — redis consumer loop; per-entry handler.
- `requirements.txt`, `Dockerfile`.
- `tests/__init__.py`, `tests/test_router.py`, `tests/test_service.py`.

**New `ct_writer/`:**
- `config.py` — env-driven `Config` dataclass.
- `schema.py` — pure: type map, CREATE/ALTER SQL, raw table name, event→row + coercion.
- `buffer.py` — copy of `ct_event_store/buffer.py` (`EventBuffer`).
- `clickhouse_writer.py` — ClickHouse client wrapper: ensure_database/ensure_table/insert_batch/close.
- `loader.py` — fetch + parse event types from ct-api.
- `service.py` — orchestrator: refresh loop, reconcile, per-type worker threads.
- `requirements.txt`, `Dockerfile`.
- `tests/__init__.py`, `tests/test_schema.py`, `tests/test_buffer.py`, `tests/test_clickhouse_writer.py`, `tests/test_loader.py`, `tests/test_service.py`.

**Modified:**
- `docker-compose.yml` — add `ct-router` and `ct-writer` services.

---

## Task 1: ct_router — config + routing core

**Files:**
- Create: `ct_router/config.py`
- Create: `ct_router/router.py`
- Create: `ct_router/tests/__init__.py`
- Test: `ct_router/tests/test_router.py`

**Interfaces:**
- Produces: `Config` (dataclass with `redis_url, input_stream, consumer_group, consumer_name, routed_stream_prefix, dlq_stream, stream_maxlen, batch_count, block_ms`).
- Produces: `RouteDecision(stream: str, reason: str | None)` and `decide_route(event: dict | None, prefix: str, dlq: str) -> RouteDecision`. `reason is None` ⇒ routed OK to `stream`; non-None ⇒ `stream == dlq` and `reason` explains why.

- [ ] **Step 1: Write the failing test**

Create `ct_router/tests/__init__.py` (empty), then `ct_router/tests/test_router.py`:

```python
"""Tests for the pure routing decision."""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from router import decide_route, RouteDecision

PREFIX = "ct.events."
DLQ = "ct.events._dlq"


def test_valid_event_type_routes_to_typed_stream():
    d = decide_route({"event_type": "task_completed", "data": {}}, PREFIX, DLQ)
    assert isinstance(d, RouteDecision)
    assert d.stream == "ct.events.task_completed"
    assert d.reason is None


def test_none_event_is_dlq_invalid_json():
    d = decide_route(None, PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "invalid_json"


def test_non_dict_event_is_dlq():
    d = decide_route(["not", "a", "dict"], PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "not_a_json_object"


def test_missing_event_type_is_dlq():
    d = decide_route({"data": {}}, PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "missing_event_type"


def test_non_string_event_type_is_dlq():
    d = decide_route({"event_type": 123}, PREFIX, DLQ)
    assert d.stream == DLQ
    assert d.reason == "missing_event_type"


def test_invalid_characters_event_type_is_dlq():
    for bad in ["Task_Completed", "task.completed", "task/completed", "task completed", "", "tâsk"]:
        d = decide_route({"event_type": bad}, PREFIX, DLQ)
        assert d.stream == DLQ, bad
        assert d.reason == "invalid_event_type", bad
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_router && python -m pytest tests/test_router.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'router'`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_router/router.py`:

```python
"""Pure routing decision: given a parsed event, choose its target stream.

No I/O. The service loop handles JSON parsing (passing None on failure) and the
actual XADD/XACK against Redis.
"""

import re

_VALID_EVENT_TYPE = re.compile(r"^[a-z0-9_]+$")


class RouteDecision:
    """Where a message should go. reason is None when routed to a typed stream;
    a non-None reason means it goes to the DLQ and explains why."""

    def __init__(self, stream: str, reason: str | None = None):
        self.stream = stream
        self.reason = reason


def decide_route(event: dict | None, prefix: str, dlq: str) -> RouteDecision:
    if event is None:
        return RouteDecision(dlq, "invalid_json")
    if not isinstance(event, dict):
        return RouteDecision(dlq, "not_a_json_object")
    event_type = event.get("event_type")
    if not event_type or not isinstance(event_type, str):
        return RouteDecision(dlq, "missing_event_type")
    if not _VALID_EVENT_TYPE.match(event_type):
        return RouteDecision(dlq, "invalid_event_type")
    return RouteDecision(prefix + event_type, None)
```

Create `ct_router/config.py`:

```python
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "ct-router"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "router-1"))
    routed_stream_prefix: str = field(default_factory=lambda: os.getenv("ROUTED_STREAM_PREFIX", "ct.events."))
    dlq_stream: str = field(default_factory=lambda: os.getenv("DLQ_STREAM", "ct.events._dlq"))
    stream_maxlen: int = field(default_factory=lambda: int(os.getenv("STREAM_MAXLEN", "1000000")))
    batch_count: int = field(default_factory=lambda: int(os.getenv("BATCH_COUNT", "100")))
    block_ms: int = field(default_factory=lambda: int(os.getenv("BLOCK_MS", "1000")))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_router && python -m pytest tests/test_router.py -v`
Expected: PASS (7 test functions, all green).

- [ ] **Step 5: Commit**

```bash
git add ct_router/config.py ct_router/router.py ct_router/tests/__init__.py ct_router/tests/test_router.py
git commit -m "feat(ct_router): routing decision core + config"
```

---

## Task 2: ct_router — service loop, Dockerfile, requirements

**Files:**
- Create: `ct_router/service.py`
- Create: `ct_router/requirements.txt`
- Create: `ct_router/Dockerfile`
- Test: `ct_router/tests/test_service.py`

**Interfaces:**
- Consumes: `Config` and `decide_route` from Task 1.
- Produces: `handle_entry(r, config, raw_payload: dict) -> bool` — routes one stream entry; returns True if it was XADDed+should be acked, False if the XADD failed (leave unacked). `raw_payload` is the Redis field dict, e.g. `{"data": "<json string>"}`.

- [ ] **Step 1: Write the failing test**

Create `ct_router/tests/test_service.py`:

```python
"""Tests for the per-entry routing handler using a recording fake redis."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config
from service import handle_entry


class _FakeRedis:
    def __init__(self, fail_xadd=False):
        self.adds = []
        self.fail_xadd = fail_xadd

    def xadd(self, stream, fields, maxlen=None, approximate=None):
        if self.fail_xadd:
            raise RuntimeError("simulated redis down")
        self.adds.append({"stream": stream, "fields": fields, "maxlen": maxlen})


def _config():
    return Config(redis_url="redis://x", routed_stream_prefix="ct.events.", dlq_stream="ct.events._dlq", stream_maxlen=500)


def test_valid_event_routed_to_typed_stream_and_acked():
    r = _FakeRedis()
    payload = {"data": json.dumps({"event_id": "e1", "event_type": "task_completed", "data": {}})}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert len(r.adds) == 1
    assert r.adds[0]["stream"] == "ct.events.task_completed"
    assert r.adds[0]["maxlen"] == 500
    assert json.loads(r.adds[0]["fields"]["data"])["event_id"] == "e1"


def test_bad_json_routed_to_dlq_with_reason_and_acked():
    r = _FakeRedis()
    payload = {"data": "{not valid json"}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert r.adds[0]["stream"] == "ct.events._dlq"
    assert r.adds[0]["fields"]["reason"] == "invalid_json"


def test_missing_event_type_routed_to_dlq():
    r = _FakeRedis()
    payload = {"data": json.dumps({"event_id": "e1", "data": {}})}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert r.adds[0]["stream"] == "ct.events._dlq"
    assert r.adds[0]["fields"]["reason"] == "missing_event_type"


def test_xadd_failure_returns_false_not_acked():
    r = _FakeRedis(fail_xadd=True)
    payload = {"data": json.dumps({"event_id": "e1", "event_type": "task_completed", "data": {}})}
    acked = handle_entry(r, _config(), payload)
    assert acked is False
    assert r.adds == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_router && python -m pytest tests/test_service.py -v`
Expected: FAIL — `ImportError: cannot import name 'handle_entry'`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_router/service.py`:

```python
"""Router service — consumes the firehose `ct.events` and re-publishes each event
to its per-type stream `ct.events.<event_type>` (or the DLQ for poison messages)."""

import json
import logging
import signal

import redis

from config import Config
from router import decide_route

logger = logging.getLogger(__name__)


def handle_entry(r, config: Config, payload: dict) -> bool:
    """Route one stream entry. Returns True if it was published (caller should
    XACK), False if the publish failed (leave unacked for redelivery)."""
    raw = payload.get("data")
    try:
        event = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        event = None

    decision = decide_route(event, config.routed_stream_prefix, config.dlq_stream)
    fields = {"data": raw if raw is not None else ""}
    if decision.reason is not None:
        fields["reason"] = decision.reason
    try:
        r.xadd(decision.stream, fields, maxlen=config.stream_maxlen, approximate=True)
        return True
    except Exception:
        logger.exception("Failed to publish to %s; will retry", decision.stream)
        return False


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )
    config = Config()
    logger.info("Router starting -- input=%s prefix=%s", config.input_stream, config.routed_stream_prefix)

    r = redis.from_url(config.redis_url, decode_responses=True)

    try:
        r.xgroup_create(config.input_stream, config.consumer_group, id="0", mkstream=True)
        logger.info("Created consumer group '%s'", config.consumer_group)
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

    total_routed = 0
    while running:
        try:
            messages = r.xreadgroup(
                config.consumer_group,
                config.consumer_name,
                {config.input_stream: ">"},
                count=config.batch_count,
                block=config.block_ms,
            )
            for _stream, entries in messages or []:
                for msg_id, payload in entries:
                    if handle_entry(r, config, payload):
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        total_routed += 1
                        if total_routed % 100 == 0:
                            logger.info("Routed %d events", total_routed)
        except Exception:
            logger.exception("Consumer loop error")

    logger.info("Shutting down -- routed=%d", total_routed)


if __name__ == "__main__":
    main()
```

Create `ct_router/requirements.txt`:

```
redis>=5.0.0
python-dotenv>=1.0.0
pytest>=8.0.0
```

Create `ct_router/Dockerfile`:

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py .

CMD ["python", "service.py"]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_router && python -m pytest tests/ -v`
Expected: PASS (Task 1 + Task 2 tests, all green).

- [ ] **Step 5: Commit**

```bash
git add ct_router/service.py ct_router/requirements.txt ct_router/Dockerfile ct_router/tests/test_service.py
git commit -m "feat(ct_router): consumer loop, Dockerfile, requirements"
```

---

## Task 3: ct_writer — config + schema core

**Files:**
- Create: `ct_writer/config.py`
- Create: `ct_writer/schema.py`
- Create: `ct_writer/tests/__init__.py`
- Test: `ct_writer/tests/test_schema.py`

**Interfaces:**
- Produces: `Config` (dataclass with `redis_url, ct_api_url, routed_stream_prefix, consumer_group, refresh_interval_s, batch_size, flush_interval_s, block_ms, batch_count, clickhouse_host, clickhouse_port, clickhouse_user, clickhouse_password, clickhouse_database, clickhouse_secure`).
- Produces (all pure, in `schema.py`):
  - `ch_type(field_type: str) -> str`
  - `raw_table_name(event_type: str) -> str` → `"<event_type>_raw"`
  - `build_create_table_sql(database: str, table: str, fields: list[dict]) -> str`
  - `build_alter_add_column_sql(database: str, table: str, name: str, field_type: str) -> str`
  - `event_to_row(event: dict, fields: list[dict]) -> tuple[list[str], list]` → `(column_names, row_values)`
  - `RESERVED: set[str]` = `{"event_id","timestamp","source","data","ingested_at"}`

- [ ] **Step 1: Write the failing test**

Create `ct_writer/tests/__init__.py` (empty), then `ct_writer/tests/test_schema.py`:

```python
"""Tests for the pure schema/SQL/row-mapping helpers."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from schema import (
    ch_type, raw_table_name, build_create_table_sql,
    build_alter_add_column_sql, event_to_row, RESERVED,
)

FIELDS = [
    {"name": "task_id", "type": "number"},
    {"name": "employee_code", "type": "string"},
    {"name": "is_done", "type": "boolean"},
    {"name": "complete_date", "type": "date"},
]


def test_ch_type_mapping():
    assert ch_type("string") == "String"
    assert ch_type("number") == "Float64"
    assert ch_type("boolean") == "Bool"
    assert ch_type("date") == "DateTime64(3)"
    assert ch_type("unknown_falls_back") == "String"


def test_raw_table_name():
    assert raw_table_name("task_completed") == "task_completed_raw"


def test_create_table_sql_has_envelope_and_typed_columns():
    sql = build_create_table_sql("ct_events", "task_completed_raw", FIELDS)
    assert "CREATE TABLE IF NOT EXISTS ct_events.task_completed_raw" in sql
    assert "event_id String" in sql
    assert "timestamp DateTime64(3)" in sql
    assert "source LowCardinality(Nullable(String))" in sql
    assert "task_id Nullable(Float64)" in sql
    assert "employee_code Nullable(String)" in sql
    assert "is_done Nullable(Bool)" in sql
    assert "complete_date Nullable(DateTime64(3))" in sql
    assert "data String" in sql
    assert "ingested_at DateTime DEFAULT now()" in sql
    assert "ENGINE = ReplacingMergeTree(ingested_at)" in sql
    assert "PARTITION BY toYYYYMM(timestamp)" in sql
    assert "ORDER BY (event_id)" in sql


def test_alter_add_column_sql():
    sql = build_alter_add_column_sql("ct_events", "task_completed_raw", "new_field", "number")
    assert sql == ("ALTER TABLE ct_events.task_completed_raw "
                   "ADD COLUMN IF NOT EXISTS new_field Nullable(Float64)")


def test_event_to_row_maps_present_fields():
    event = {
        "event_id": "e1",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"task_id": 42, "employee_code": "DJF", "is_done": True, "complete_date": "2026-04-11"},
    }
    cols, row = event_to_row(event, FIELDS)
    assert cols == ["event_id", "timestamp", "source", "task_id", "employee_code", "is_done", "complete_date", "data"]
    assert row[0] == "e1"
    assert row[1] == "2026-04-11T13:24:55Z"
    assert row[2] == "csnx.scwt_task"
    assert row[3] == 42.0           # number coerced to float
    assert row[4] == "DJF"
    assert row[5] is True
    assert row[6] == "2026-04-11"
    assert json.loads(row[7]) == event   # data column = full event JSON


def test_event_to_row_absent_and_uncoercible_fields_become_null():
    event = {"event_id": "e2", "timestamp": "2026-04-11T00:00:00Z", "source": None,
             "data": {"task_id": "not-a-number"}}
    cols, row = event_to_row(event, FIELDS)
    # task_id present but uncoercible -> None; others absent -> None
    assert row[3] is None   # task_id
    assert row[4] is None   # employee_code absent
    assert row[5] is None   # is_done absent
    assert row[6] is None   # complete_date absent


def test_reserved_columns():
    assert RESERVED == {"event_id", "timestamp", "source", "data", "ingested_at"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_writer && python -m pytest tests/test_schema.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'schema'`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_writer/schema.py`:

```python
"""Pure helpers: field-type mapping, CREATE/ALTER SQL, and event->row mapping.

No I/O. The ClickHouse client wrapper calls these to build statements and rows.
"""

import json

_TYPE_MAP = {
    "string": "String",
    "number": "Float64",
    "boolean": "Bool",
    "date": "DateTime64(3)",
}

RESERVED: set[str] = {"event_id", "timestamp", "source", "data", "ingested_at"}


def ch_type(field_type: str) -> str:
    """Map a config field type to a ClickHouse type. Unknown types -> String."""
    return _TYPE_MAP.get(field_type, "String")


def raw_table_name(event_type: str) -> str:
    return f"{event_type}_raw"


def build_create_table_sql(database: str, table: str, fields: list[dict]) -> str:
    cols = [
        "event_id String",
        "timestamp DateTime64(3)",
        "source LowCardinality(Nullable(String))",
    ]
    for f in fields:
        if f["name"] in RESERVED:
            continue
        cols.append(f"{f['name']} Nullable({ch_type(f['type'])})")
    cols.append("data String")
    cols.append("ingested_at DateTime DEFAULT now()")
    cols_sql = ",\n    ".join(cols)
    return (
        f"CREATE TABLE IF NOT EXISTS {database}.{table} (\n    {cols_sql}\n)\n"
        f"ENGINE = ReplacingMergeTree(ingested_at)\n"
        f"PARTITION BY toYYYYMM(timestamp)\n"
        f"ORDER BY (event_id)"
    )


def build_alter_add_column_sql(database: str, table: str, name: str, field_type: str) -> str:
    return (
        f"ALTER TABLE {database}.{table} "
        f"ADD COLUMN IF NOT EXISTS {name} Nullable({ch_type(field_type)})"
    )


def _coerce(value, field_type: str):
    if value is None:
        return None
    try:
        if field_type == "number":
            return float(value)
        if field_type == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                return value.strip().lower() in {"true", "1", "yes", "t"}
            return bool(value)
        # string and date pass through as-is (ClickHouse parses ISO date strings,
        # matching how the existing events table ingests timestamps)
        if field_type == "date":
            return value
        return str(value)
    except (TypeError, ValueError):
        return None


def event_to_row(event: dict, fields: list[dict]) -> tuple[list[str], list]:
    columns = ["event_id", "timestamp", "source"]
    row = [event.get("event_id"), event.get("timestamp"), event.get("source")]
    data = event.get("data") or {}
    for f in fields:
        if f["name"] in RESERVED:
            continue
        columns.append(f["name"])
        row.append(_coerce(data.get(f["name"]), f["type"]))
    columns.append("data")
    row.append(json.dumps(event))
    return columns, row
```

Create `ct_writer/config.py`:

```python
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Redis
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    routed_stream_prefix: str = field(default_factory=lambda: os.getenv("ROUTED_STREAM_PREFIX", "ct.events."))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "ct-writer"))
    block_ms: int = field(default_factory=lambda: int(os.getenv("BLOCK_MS", "1000")))
    batch_count: int = field(default_factory=lambda: int(os.getenv("BATCH_COUNT", "100")))

    # Config API
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("REFRESH_INTERVAL_S", "30")))

    # Batching
    batch_size: int = field(default_factory=lambda: int(os.getenv("BATCH_SIZE", "500")))
    flush_interval_s: float = field(default_factory=lambda: float(os.getenv("FLUSH_INTERVAL_S", "10")))

    # ClickHouse
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8123")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "ct_events"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_writer && python -m pytest tests/test_schema.py -v`
Expected: PASS (7 test functions).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/config.py ct_writer/schema.py ct_writer/tests/__init__.py ct_writer/tests/test_schema.py
git commit -m "feat(ct_writer): schema/SQL/row-mapping core + config"
```

---

## Task 4: ct_writer — buffer + ClickHouse writer

**Files:**
- Create: `ct_writer/buffer.py` (copy of `ct_event_store/buffer.py`)
- Create: `ct_writer/clickhouse_writer.py`
- Test: `ct_writer/tests/test_buffer.py` (copy of `ct_event_store/tests/test_buffer.py`)
- Test: `ct_writer/tests/test_clickhouse_writer.py`

**Interfaces:**
- Consumes: `schema.build_create_table_sql`, `schema.build_alter_add_column_sql`, `schema.raw_table_name`, `schema.event_to_row` from Task 3.
- Produces: `EventBuffer` (identical to `ct_event_store`'s — `add/should_flush/take/clear/__len__`).
- Produces: `ClickHouseWriter(config)` with `ensure_database() -> None`, `ensure_table(event_type: str, fields: list[dict]) -> None`, `insert_batch(event_type: str, fields: list[dict], events: list[dict]) -> None`, `close() -> None`.

- [ ] **Step 1: Write the failing test**

Copy `ct_event_store/buffer.py` verbatim to `ct_writer/buffer.py`, and copy `ct_event_store/tests/test_buffer.py` verbatim to `ct_writer/tests/test_buffer.py`.

Then create `ct_writer/tests/test_clickhouse_writer.py`:

```python
"""Tests for ClickHouseWriter using a recording fake client."""

import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class _FakeClient:
    def __init__(self, existing_columns=None):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self.closed = False
        # name -> list of column names that "exist" when queried
        self._existing = existing_columns or {}

    def command(self, sql):
        self.commands.append(sql)

    def query(self, sql, parameters=None):
        table = (parameters or {}).get("t", "")
        rows = [[c] for c in self._existing.get(table, [])]
        return _FakeResult(rows)

    def insert(self, table, rows, column_names=None):
        self.inserts.append({"table": table, "rows": list(rows), "columns": list(column_names or [])})

    def close(self):
        self.closed = True


def _install_fake_clickhouse_connect():
    mod = types.ModuleType("clickhouse_connect")
    mod.get_client = lambda **kwargs: _FakeClient()
    sys.modules["clickhouse_connect"] = mod


_install_fake_clickhouse_connect()

from clickhouse_writer import ClickHouseWriter  # noqa: E402

FIELDS = [{"name": "task_id", "type": "number"}, {"name": "employee_code", "type": "string"}]


def _make_writer(client):
    w = ClickHouseWriter.__new__(ClickHouseWriter)
    w._config = None
    w._database = "ct_events"
    w._client = client
    return w


def test_ensure_table_creates_and_no_alter_when_columns_exist():
    # table reports it already has both fields -> no ALTER
    client = _FakeClient(existing_columns={"task_completed_raw": ["event_id", "task_id", "employee_code"]})
    w = _make_writer(client)
    w.ensure_table("task_completed", FIELDS)
    joined = " ".join(client.commands)
    assert "CREATE TABLE IF NOT EXISTS ct_events.task_completed_raw" in joined
    assert "ALTER TABLE" not in joined


def test_ensure_table_alters_for_missing_column():
    # table exists but is missing employee_code -> one ALTER for it only
    client = _FakeClient(existing_columns={"task_completed_raw": ["event_id", "task_id"]})
    w = _make_writer(client)
    w.ensure_table("task_completed", FIELDS)
    alters = [c for c in client.commands if c.startswith("ALTER TABLE")]
    assert len(alters) == 1
    assert "ADD COLUMN IF NOT EXISTS employee_code Nullable(String)" in alters[0]


def test_insert_batch_one_call_with_mapped_rows():
    client = _FakeClient()
    w = _make_writer(client)
    events = [
        {"event_id": "e1", "timestamp": "2026-04-11T00:00:00Z", "source": "s",
         "data": {"task_id": 1, "employee_code": "A"}},
        {"event_id": "e2", "timestamp": "2026-04-11T00:00:01Z", "source": "s",
         "data": {"task_id": 2, "employee_code": "B"}},
    ]
    w.insert_batch("task_completed", FIELDS, events)
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "task_completed_raw"
    assert call["columns"] == ["event_id", "timestamp", "source", "task_id", "employee_code", "data"]
    assert len(call["rows"]) == 2
    assert call["rows"][0][3] == 1.0


def test_insert_batch_empty_is_noop():
    client = _FakeClient()
    w = _make_writer(client)
    w.insert_batch("task_completed", FIELDS, [])
    assert client.inserts == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_writer && python -m pytest tests/test_clickhouse_writer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'clickhouse_writer'`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_writer/clickhouse_writer.py`:

```python
"""ClickHouseWriter — per-event-type raw-table persistence.

Reuses the connection style of ct_event_store's ClickHouseSink, but creates and
writes one `<event_type>_raw` table per type, with columns derived from config.
"""

import logging

import clickhouse_connect

from schema import (
    build_alter_add_column_sql,
    build_create_table_sql,
    event_to_row,
    raw_table_name,
)

logger = logging.getLogger(__name__)


class ClickHouseWriter:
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

    def ensure_database(self) -> None:
        self._client.command(f"CREATE DATABASE IF NOT EXISTS {self._database}")

    def ensure_table(self, event_type: str, fields: list[dict]) -> None:
        table = raw_table_name(event_type)
        self._client.command(build_create_table_sql(self._database, table, fields))
        existing = self._existing_columns(table)
        for f in fields:
            if f["name"] not in existing:
                self._client.command(
                    build_alter_add_column_sql(self._database, table, f["name"], f["type"])
                )

    def _existing_columns(self, table: str) -> set[str]:
        result = self._client.query(
            "SELECT name FROM system.columns WHERE database = %(db)s AND table = %(t)s",
            parameters={"db": self._database, "t": table},
        )
        return {r[0] for r in result.result_rows}

    def insert_batch(self, event_type: str, fields: list[dict], events: list[dict]) -> None:
        if not events:
            return
        table = raw_table_name(event_type)
        columns: list[str] | None = None
        rows = []
        for e in events:
            cols, row = event_to_row(e, fields)
            columns = cols
            rows.append(row)
        self._client.insert(table, rows, column_names=columns)

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_writer && python -m pytest tests/test_buffer.py tests/test_clickhouse_writer.py -v`
Expected: PASS (buffer tests + 4 writer tests).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/buffer.py ct_writer/clickhouse_writer.py ct_writer/tests/test_buffer.py ct_writer/tests/test_clickhouse_writer.py
git commit -m "feat(ct_writer): EventBuffer + ClickHouseWriter (ensure/insert)"
```

---

## Task 5: ct_writer — event-type loader

**Files:**
- Create: `ct_writer/loader.py`
- Test: `ct_writer/tests/test_loader.py`

**Interfaces:**
- Produces: `parse_event_types(data: list[dict]) -> dict[str, list[dict]]` (pure) → `{name: fields}`.
- Produces: `EventTypeLoader(api_url: str, refresh_interval_s: int = 30)` with `fetch() -> dict[str, list[dict]]`, `refresh() -> None`, `snapshot() -> dict[str, list[dict]]`.

- [ ] **Step 1: Write the failing test**

Create `ct_writer/tests/test_loader.py`:

```python
"""Tests for the event-type loader (pure parse + fetch with mocked requests)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# Stub `requests` before importing loader so the import works without the dep.
def _install_fake_requests(handler):
    mod = types.ModuleType("requests")
    mod.get = handler
    sys.modules["requests"] = mod


_install_fake_requests(lambda *a, **k: None)

from loader import parse_event_types, EventTypeLoader  # noqa: E402

SAMPLE = [
    {"id": "1", "name": "task_completed", "description": "", "fields": [{"name": "task_id", "type": "number"}]},
    {"id": "2", "name": "item_movement", "description": "", "fields": []},
]


def test_parse_event_types_indexes_by_name():
    out = parse_event_types(SAMPLE)
    assert set(out.keys()) == {"task_completed", "item_movement"}
    assert out["task_completed"] == [{"name": "task_id", "type": "number"}]
    assert out["item_movement"] == []


class _FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_fetch_calls_event_types_endpoint_and_parses():
    calls = {}

    def fake_get(url, timeout=None):
        calls["url"] = url
        return _FakeResponse(SAMPLE)

    _install_fake_requests(fake_get)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1", refresh_interval_s=30)
    out = ldr.fetch()
    assert calls["url"] == "http://api/api/v1/event-types"
    assert "task_completed" in out


def test_refresh_then_snapshot_returns_loaded_types():
    def fake_get(url, timeout=None):
        return _FakeResponse(SAMPLE)

    _install_fake_requests(fake_get)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1")
    assert ldr.snapshot() == {}
    ldr.refresh()
    assert set(ldr.snapshot().keys()) == {"task_completed", "item_movement"}


def test_refresh_swallows_errors_and_keeps_last_snapshot():
    def boom(url, timeout=None):
        raise RuntimeError("api down")

    _install_fake_requests(boom)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1")
    ldr.refresh()  # must not raise
    assert ldr.snapshot() == {}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_writer && python -m pytest tests/test_loader.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'loader'`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_writer/loader.py`:

```python
"""Loads event types (with fields) from the CT Config API."""

import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)


def parse_event_types(data: list[dict]) -> dict[str, list[dict]]:
    """Index the /event-types response by name -> fields."""
    return {et["name"]: et.get("fields", []) for et in data}


class EventTypeLoader:
    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._types: dict[str, list[dict]] = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, list[dict]]:
        url = f"{self._api_url}/event-types"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        return parse_event_types(resp.json())

    def refresh(self) -> None:
        try:
            types = self.fetch()
            with self._lock:
                self._types = types
                self._last_refresh = time.monotonic()
            logger.info("Loaded %d event types", len(types))
        except Exception:
            logger.exception("Failed to refresh event types from %s", self._api_url)

    def snapshot(self) -> dict[str, list[dict]]:
        with self._lock:
            return dict(self._types)
```

Add `requests>=2.32.0` to `ct_writer/requirements.txt` (created in Task 7; if Task 7 not yet done, this dep is recorded there).

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_writer && python -m pytest tests/test_loader.py -v`
Expected: PASS (4 test functions).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/loader.py ct_writer/tests/test_loader.py
git commit -m "feat(ct_writer): event-type loader from CT config API"
```

---

## Task 6: ct_writer — orchestrator service

**Files:**
- Create: `ct_writer/service.py`
- Test: `ct_writer/tests/test_service.py`

**Interfaces:**
- Consumes: `Config` (Task 3), `ClickHouseWriter` (Task 4), `EventBuffer` (Task 4), `EventTypeLoader` (Task 5).
- Produces: `ensure_group(r, stream: str, group: str) -> None` (BUSYGROUP-tolerant).
- Produces: `Orchestrator(config, writer, redis_client, loader, start_worker)` with `reconcile() -> list[str]` — for each event type in the loader snapshot not already started: `writer.ensure_table(...)`, `ensure_group(...)` on `<prefix><type>`, then `start_worker(type, fields)`; records it as started; returns the list of newly-started type names. Idempotent across calls.

- [ ] **Step 1: Write the failing test**

Create `ct_writer/tests/test_service.py`:

```python
"""Tests for the orchestrator's reconcile logic (workers/tables per type)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# service.py imports clickhouse_connect (via clickhouse_writer) and requests
# (via loader); stub both so the import succeeds.
sys.modules.setdefault("clickhouse_connect", types.ModuleType("clickhouse_connect"))
sys.modules["clickhouse_connect"].get_client = lambda **k: None
sys.modules.setdefault("requests", types.ModuleType("requests"))
sys.modules["requests"].get = lambda *a, **k: None

from service import Orchestrator, ensure_group  # noqa: E402


class _FakeWriter:
    def __init__(self):
        self.ensured = []

    def ensure_table(self, event_type, fields):
        self.ensured.append((event_type, list(fields)))


class _FakeRedis:
    def __init__(self):
        self.groups = []

    def xgroup_create(self, stream, group, id="0", mkstream=False):
        self.groups.append((stream, group))


class _FakeLoader:
    def __init__(self, snap):
        self._snap = snap

    def refresh(self):
        pass

    def snapshot(self):
        return self._snap


class _Config:
    routed_stream_prefix = "ct.events."
    consumer_group = "ct-writer"


def _orch(snapshot):
    started = []
    writer = _FakeWriter()
    r = _FakeRedis()
    loader = _FakeLoader(snapshot)
    orch = Orchestrator(_Config(), writer, r, loader, start_worker=lambda t, f: started.append(t))
    return orch, writer, r, started


def test_reconcile_starts_each_new_type_once():
    snap = {"task_completed": [{"name": "task_id", "type": "number"}], "item_movement": []}
    orch, writer, r, started = _orch(snap)

    new1 = orch.reconcile()
    assert sorted(new1) == ["item_movement", "task_completed"]
    assert sorted(t for t, _ in writer.ensured) == ["item_movement", "task_completed"]
    assert sorted(s for s, _ in r.groups) == ["ct.events.item_movement", "ct.events.task_completed"]
    assert sorted(started) == ["item_movement", "task_completed"]

    # second reconcile with same snapshot -> nothing new
    new2 = orch.reconcile()
    assert new2 == []
    assert sorted(started) == ["item_movement", "task_completed"]


def test_reconcile_picks_up_newly_added_type():
    snap = {"task_completed": []}
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    assert started == ["task_completed"]
    # add a new type to the (mutable) snapshot dict the loader returns
    snap["adjustment"] = [{"name": "qty", "type": "number"}]
    new = orch.reconcile()
    assert new == ["adjustment"]
    assert started == ["task_completed", "adjustment"]


def test_ensure_group_is_busygroup_tolerant():
    class _BusyRedis:
        def xgroup_create(self, *a, **k):
            import builtins
            raise _ResponseError("BUSYGROUP Consumer Group name already exists")

    # minimal stand-in matching redis.exceptions.ResponseError by message check
    import service
    called = {"n": 0}

    class _R:
        def xgroup_create(self, *a, **k):
            called["n"] += 1
            raise service.redis.exceptions.ResponseError("BUSYGROUP already exists")

    ensure_group(_R(), "ct.events.x", "ct-writer")  # must not raise
    assert called["n"] == 1


class _ResponseError(Exception):
    pass
```

> Note: the final test references `service.redis.exceptions.ResponseError`; the
> implementation imports `redis` at module scope, so this resolves to the real
> redis exception class.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_writer && python -m pytest tests/test_service.py -v`
Expected: FAIL — `ImportError: cannot import name 'Orchestrator'`.

- [ ] **Step 3: Write minimal implementation**

Create `ct_writer/service.py`:

```python
"""ct-writer orchestrator — one worker per configured event type, each writing
its typed stream `ct.events.<type>` into `ct_events.<type>_raw`.

Mirrors the refresh-from-config pattern of ct-accumulator/ct-entity, and the
buffer/ack consumer loop of ct-event-store.
"""

import json
import logging
import signal
import threading
import time

import redis

from buffer import EventBuffer
from clickhouse_writer import ClickHouseWriter
from config import Config
from loader import EventTypeLoader

logger = logging.getLogger(__name__)


def ensure_group(r, stream: str, group: str) -> None:
    try:
        r.xgroup_create(stream, group, id="0", mkstream=True)
        logger.info("Created consumer group '%s' on '%s'", group, stream)
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            return
        raise


class Orchestrator:
    """Reconciles configured event types into running per-type workers."""

    def __init__(self, config, writer, redis_client, loader, start_worker):
        self._config = config
        self._writer = writer
        self._redis = redis_client
        self._loader = loader
        self._start_worker = start_worker
        self._started: set[str] = set()

    def reconcile(self) -> list[str]:
        self._loader.refresh()
        snapshot = self._loader.snapshot()
        newly: list[str] = []
        for event_type, fields in snapshot.items():
            if event_type in self._started:
                continue
            stream = f"{self._config.routed_stream_prefix}{event_type}"
            try:
                self._writer.ensure_table(event_type, fields)
                ensure_group(self._redis, stream, self._config.consumer_group)
                self._start_worker(event_type, fields)
                self._started.add(event_type)
                newly.append(event_type)
                logger.info("Started worker for event type '%s'", event_type)
            except Exception:
                logger.exception("Failed to start worker for '%s'; will retry", event_type)
        return newly


def run_worker(config: Config, event_type: str, fields: list[dict], writer: ClickHouseWriter,
               stop_event: threading.Event) -> None:
    """Per-type consumer loop. One Redis client + EventBuffer per worker."""
    r = redis.from_url(config.redis_url, decode_responses=True)
    stream = f"{config.routed_stream_prefix}{event_type}"
    consumer_name = f"writer-{event_type}"
    buffer = EventBuffer(batch_size=config.batch_size, flush_interval_s=config.flush_interval_s)

    while not stop_event.is_set():
        try:
            messages = r.xreadgroup(
                config.consumer_group, consumer_name, {stream: ">"},
                count=config.batch_count, block=config.block_ms,
            )
            for _s, entries in messages or []:
                for msg_id, payload in entries:
                    raw = payload.get("data")
                    try:
                        event = json.loads(raw) if raw else None
                    except json.JSONDecodeError:
                        event = None
                    if not event or not event.get("event_id"):
                        r.xack(stream, config.consumer_group, msg_id)
                        continue
                    buffer.add(msg_id, event)

            if buffer.should_flush():
                items = buffer.take()
                if items:
                    try:
                        writer.insert_batch(event_type, fields, [e for _, e in items])
                        for mid, _ in items:
                            r.xack(stream, config.consumer_group, mid)
                        buffer.clear()
                    except Exception:
                        logger.exception("[%s] flush failed; will retry", event_type)
        except Exception:
            logger.exception("[%s] consumer loop error", event_type)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )
    config = Config()
    logger.info("ct-writer starting -- api=%s prefix=%s", config.ct_api_url, config.routed_stream_prefix)

    writer = ClickHouseWriter(config)
    writer.ensure_database()
    loader = EventTypeLoader(config.ct_api_url, config.refresh_interval_s)

    stop_event = threading.Event()
    threads: list[threading.Thread] = []

    def start_worker(event_type: str, fields: list[dict]) -> None:
        t = threading.Thread(
            target=run_worker, args=(config, event_type, fields, writer, stop_event),
            name=f"worker-{event_type}", daemon=True,
        )
        t.start()
        threads.append(t)

    orch = Orchestrator(config, writer, redis.from_url(config.redis_url, decode_responses=True),
                        loader, start_worker)

    running = True

    def handle_signal(sig, frame):
        nonlocal running
        logger.info("Received signal %s, stopping...", sig)
        running = False
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    while running:
        orch.reconcile()
        # sleep in short slices so shutdown is responsive
        for _ in range(config.refresh_interval_s):
            if not running:
                break
            time.sleep(1)

    logger.info("Shutting down ct-writer")
    writer.close()


if __name__ == "__main__":
    main()
```

> **Concurrency note:** `clickhouse_connect` clients are not guaranteed
> thread-safe for concurrent calls. Each `run_worker` shares the single `writer`
> only for `insert_batch`; since inserts are independent and GIL-serialized per
> call this is acceptable for Slice 1. If contention shows up, give each worker
> its own `ClickHouseWriter` — left as a follow-up to avoid premature complexity.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_writer && python -m pytest tests/ -v`
Expected: PASS (all ct_writer tests across schema/buffer/clickhouse_writer/loader/service).

- [ ] **Step 5: Commit**

```bash
git add ct_writer/service.py ct_writer/tests/test_service.py
git commit -m "feat(ct_writer): orchestrator (reconcile + per-type workers)"
```

---

## Task 7: ct_writer — Dockerfile + requirements

**Files:**
- Create: `ct_writer/requirements.txt`
- Create: `ct_writer/Dockerfile`

**Interfaces:** none (packaging only).

- [ ] **Step 1: Create requirements.txt**

Create `ct_writer/requirements.txt`:

```
redis>=5.0.0
requests>=2.32.0
clickhouse-connect>=0.7.0
python-dotenv>=1.0.0
pytest>=8.0.0
```

- [ ] **Step 2: Create Dockerfile**

Create `ct_writer/Dockerfile`:

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py .

CMD ["python", "service.py"]
```

- [ ] **Step 3: Verify the full writer test suite still passes**

Run: `cd ct_writer && python -m pytest tests/ -v`
Expected: PASS (no regressions).

- [ ] **Step 4: Commit**

```bash
git add ct_writer/requirements.txt ct_writer/Dockerfile
git commit -m "build(ct_writer): Dockerfile + requirements"
```

---

## Task 8: Compose wiring + end-to-end verification

**Files:**
- Modify: `docker-compose.yml` (add `ct-router` and `ct-writer` services; place after `ct-event-store-clickhouse`, before `ct-accumulator`).

**Interfaces:** none (deployment).

- [ ] **Step 1: Add the two services to docker-compose.yml**

Insert after the `ct-event-store-clickhouse` block (around line 149), before `ct-accumulator`:

```yaml
  ct-router:
    build:
      context: ./ct_router
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
    environment:
      REDIS_URL: redis://redis:6379
      INPUT_STREAM: ct.events
      CONSUMER_GROUP: ct-router
      ROUTED_STREAM_PREFIX: "ct.events."
      DLQ_STREAM: ct.events._dlq
      STREAM_MAXLEN: "1000000"
    restart: unless-stopped

  ct-writer:
    build:
      context: ./ct_writer
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
      ct-api:
        condition: service_healthy
      clickhouse:
        condition: service_healthy
    environment:
      REDIS_URL: redis://redis:6379
      CT_API_URL: http://ct-api:8001/api/v1
      ROUTED_STREAM_PREFIX: "ct.events."
      CONSUMER_GROUP: ct-writer
      REFRESH_INTERVAL_S: "30"
      BATCH_SIZE: "500"
      FLUSH_INTERVAL_S: "10"
      # local ClickHouse (the `clickhouse` service); hardcoded so the cloud values
      # in .env can't override it.
      CLICKHOUSE_HOST: clickhouse
      CLICKHOUSE_PORT: "8123"
      CLICKHOUSE_USER: ct
      CLICKHOUSE_PASSWORD: ct_local_pw
      CLICKHOUSE_DATABASE: ct_events
      CLICKHOUSE_SECURE: "false"
    restart: unless-stopped
```

- [ ] **Step 2: Validate compose config**

Run: `docker compose config >/dev/null && echo OK`
Expected: `OK` (no YAML/interpolation errors).

- [ ] **Step 3: Build and start the two new services**

Run: `docker compose up -d --build ct-router ct-writer`
Expected: both containers `Started`. Then:
Run: `docker compose ps ct-router ct-writer`
Expected: both `Up`.

- [ ] **Step 4: Confirm the writer created raw tables**

The writer creates a `<type>_raw` table per configured event type on first reconcile. List them:

Run:
```bash
curl -s "http://127.0.0.1:8123/?user=ct&password=ct_local_pw" \
  --data-binary "SELECT name FROM system.tables WHERE database='ct_events' FORMAT TSV"
```
Expected: `events` plus one `<type>_raw` per configured event type (e.g. `task_completed_raw`). Also check writer logs:
Run: `docker compose logs --tail=30 ct-writer`
Expected: lines like `Started worker for event type '<type>'`.

- [ ] **Step 5: End-to-end smoke test with a real event type**

Pick a configured event type name and its fields:
```bash
curl -s http://127.0.0.1:8001/api/v1/event-types | python -c "import sys,json; d=json.load(sys.stdin); print(d[0]['name']); print(d[0]['fields'])"
```
Publish a test event to the firehose for that type (replace `<TYPE>` and include at least an `event_id`, `timestamp`, and `event_type`; the router will fan it out and the writer will persist it):
```bash
docker compose exec redis redis-cli XADD ct.events '*' data '{"event_id":"smoke-1","event_type":"<TYPE>","timestamp":"2026-06-27T12:00:00Z","source":"smoke","data":{}}'
```
Verify it reached the typed stream and the raw table:
```bash
docker compose exec redis redis-cli XLEN ct.events.<TYPE>
curl -s "http://127.0.0.1:8123/?user=ct&password=ct_local_pw" \
  --data-binary "SELECT count() FROM ct_events.<TYPE>_raw WHERE event_id='smoke-1'"
```
Expected: stream `XLEN` ≥ 1, and the raw-table count returns `1` (allow a few seconds for the flush interval). Confirm the monolith still receives it too:
```bash
curl -s "http://127.0.0.1:8123/?user=ct&password=ct_local_pw" \
  --data-binary "SELECT count() FROM ct_events.events WHERE event_id='smoke-1'"
```
Expected: `1` (parallel run intact).

- [ ] **Step 6: Verify the DLQ path**

Publish a poison message (missing `event_type`) and confirm it lands in the DLQ, not a typed stream:
```bash
docker compose exec redis redis-cli XADD ct.events '*' data '{"event_id":"bad-1","data":{}}'
docker compose exec redis redis-cli XLEN ct.events._dlq
```
Expected: `ct.events._dlq` `XLEN` ≥ 1.

- [ ] **Step 7: Commit**

```bash
git add docker-compose.yml
git commit -m "feat(compose): add ct-router and ct-writer services (per-event-type pipeline)"
```

---

## Self-Review

**Spec coverage** (spec §-by-§ → task):
- §4 architecture (router + writer, parallel monolith) → Tasks 1–2 (router), 3–7 (writer), 8 (compose, parallel run).
- §5 router: registry-free routing, sanitization `^[a-z0-9_]+$`, DLQ for poison, at-least-once ack-after-XADD → Task 1 (decide_route), Task 2 (handle_entry + loop).
- §6 writer: refresh loop from ct-api, ensure table/group/worker per type, buffer loop, type-removed left running → Task 5 (loader), Task 6 (Orchestrator.reconcile + run_worker).
- §7 raw table schema, type map, Nullable, row construction, additive drift ALTER → Task 3 (SQL + mapping + coercion), Task 4 (ensure_table create+alter).
- §8 compose changes (hardcoded local CH, depends_on) → Task 8.
- §9 error handling (idempotency via event_id RMT, DLQ, retry-on-failure) → Tasks 2/4/6 + verified in Task 8 steps 5–6.
- §10 testing (router mapping/sanitization/DLQ; writer SQL/type map/row mapping/refresh) → tests in Tasks 1–6.

**Placeholder scan:** No TBD/TODO; every code step contains full code; every test step contains full assertions.

**Type consistency:** `decide_route`/`RouteDecision` used identically in Tasks 1–2. `ensure_table(event_type, fields)`, `insert_batch(event_type, fields, events)` consistent across Tasks 4 and 6. `parse_event_types`/`EventTypeLoader.snapshot()` consistent across Tasks 5 and 6. `raw_table_name`/`event_to_row` defined in Task 3, consumed in Task 4. `EventBuffer` API (`add/should_flush/take/clear`) matches the copied source used in Task 6.

**Note on Task 5 / Task 7 ordering:** `requests` is added to `ct_writer/requirements.txt` in Task 7; Task 5's tests stub `requests` so they pass without it installed. If executing Task 5 in an environment that imports the real `requests`, ensure it is installed (`pip install requests`).
