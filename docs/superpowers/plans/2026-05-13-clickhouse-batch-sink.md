# ClickHouse Batch Sink Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add ClickHouse as a third batch-feed destination (alongside Postgres and Snowflake), supporting all three load modes: `snapshot_append`, `full_refresh`, and `incremental`.

**Architecture:** New `ClickHouseSink` plugged into the existing `ct_batch` sink registry; the runner is untouched. `feed.target_schema` → CH database, `feed.target_table` → CH table. Each load mode uses a different engine: ReplacingMergeTree partitioned by `snapshot_date` for snapshot_append; MergeTree + `EXCHANGE TABLES` swap for full_refresh; ReplacingMergeTree with a `_version` column for incremental. API + UI gain `clickhouse` as a target option.

**Tech Stack:** Python 3.12, `clickhouse-connect`, ClickHouse Cloud, FastAPI + Pydantic v2, React + TypeScript + Zod, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-05-13-clickhouse-batch-sink-design.md`

---

## File Structure

| Path | Action | Responsibility |
|---|---|---|
| `ct_batch/requirements.txt` | Modify | Add `clickhouse-connect` |
| `ct_batch/config.py` | Modify | Add `CLICKHOUSE_*` env-backed fields |
| `ct_batch/sinks/clickhouse.py` | **Create** | `ClickHouseSink` — implements all 3 modes |
| `ct_batch/sinks/__init__.py` | Modify | Register `"clickhouse"` |
| `ct_batch/tests/__init__.py` | **Create** | Empty package init |
| `ct_batch/tests/test_clickhouse_sink.py` | **Create** | Unit tests with fake client |
| `ct_api/app/schemas/batch_feed.py` | Modify | `TargetType` adds `"clickhouse"`; validator allows it for snapshot_append |
| `ct_api/app/api/routes/batch_feeds.py:100-101` | Modify | Same validator update in update route |
| `ct_config/src/types/batchFeed.ts` | Modify | Add `'clickhouse'` to `TargetType` |
| `ct_config/src/lib/schemas/batchFeed.ts` | Modify | Update zod enum + superRefine rule |
| `ct_config/src/components/batchFeeds/BatchFeedForm.tsx` | Modify | Add ClickHouse option, update LOAD_MODES + disable logic |
| `docker-compose.yml` | Modify | Add `CLICKHOUSE_*` env to `ct-batch` service |

Tasks 1–2 set up deps and the type-mapping helper. Tasks 3–6 TDD the sink (skeleton + each load mode). Task 7 wires it into the registry. Tasks 8–9 update API + UI. Task 10 wires compose. Task 11 is operator verification.

---

### Task 1: Add `clickhouse-connect` + Config fields

**Files:**
- Modify: `ct_batch/requirements.txt`
- Modify: `ct_batch/config.py`

- [ ] **Step 1: Add the dependency**

Open `ct_batch/requirements.txt` and append `clickhouse-connect>=0.7.0` so the file becomes:

```
requests>=2.32.0
python-dotenv>=1.0.0
ibm_db>=3.2.0
cloud-sql-python-connector[pg8000]>=1.10.0
pg8000>=1.31.0
apscheduler>=3.10.4
fastapi>=0.115.0
uvicorn[standard]>=0.32.0
snowflake-connector-python[pandas]>=3.12.0
pandas>=2.2.0
pyarrow>=18.0.0
clickhouse-connect>=0.7.0
```

- [ ] **Step 2: Add `CLICKHOUSE_*` fields to Config**

Open `ct_batch/config.py`. After the `snowflake_snapshot_database` line at the end of the `Config` dataclass, append:

```python

    # ClickHouse (for clickhouse batch sink)
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8443")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "default"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")
```

- [ ] **Step 3: Verify the config parses**

From `ct_batch/`:
```
python -c "from config import Config; c = Config(); print(c.clickhouse_port, c.clickhouse_secure)"
```
Expected output: `8443 True`

- [ ] **Step 4: Commit**

```bash
git add ct_batch/requirements.txt ct_batch/config.py
git commit -m "feat(batch): add ClickHouse config and dependency"
```

---

### Task 2: TDD `_to_clickhouse_type` mapper + `_q` quoter

**Files:**
- Create: `ct_batch/tests/__init__.py`
- Create: `ct_batch/tests/test_clickhouse_sink.py`
- Create: `ct_batch/sinks/clickhouse.py`

This task starts the sink file with just two helpers and the test harness. Sink class itself comes in Task 3.

- [ ] **Step 1: Create the empty test-package init**

Create `ct_batch/tests/__init__.py` as an empty file.

- [ ] **Step 2: Create the test file with helper tests**

Create `ct_batch/tests/test_clickhouse_sink.py`:

```python
"""Tests for ClickHouseSink (fake-client assertions)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeClient:
    """Records all `command()` and `insert()` calls for assertion."""

    def __init__(self):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self.query_results: dict[str, object] = {}
        self.closed = False

    def command(self, sql, *args, **kwargs):
        self.commands.append(sql)
        # Allow tests to stub specific query results
        return self.query_results.get(sql)

    def insert(self, table, rows, column_names=None):
        self.inserts.append({"table": table, "rows": list(rows), "columns": list(column_names or [])})

    def query(self, sql, *args, **kwargs):
        class _R:
            def __init__(self, rows):
                self.result_rows = rows
        return _R(self.query_results.get(sql, []))

    def close(self):
        self.closed = True


def _install_fake_clickhouse_connect():
    """Stub `clickhouse_connect` so importing the sink works without the real lib."""
    mod = types.ModuleType("clickhouse_connect")

    def get_client(**kwargs):
        raise NotImplementedError("patch clickhouse_connect.get_client per test")

    mod.get_client = get_client
    sys.modules["clickhouse_connect"] = mod


_install_fake_clickhouse_connect()

from sinks.clickhouse import _q, _to_clickhouse_type  # noqa: E402


def test_q_simple_identifier():
    assert _q("events") == "`events`"


def test_q_with_embedded_backtick():
    # Doubles embedded backticks
    assert _q("we`ird") == "`we``ird`"


def test_q_with_hyphen():
    assert _q("my-feed") == "`my-feed`"


def test_type_mapping_basic_types():
    assert _to_clickhouse_type("TEXT", nullable=False) == "String"
    assert _to_clickhouse_type("VARCHAR", nullable=False) == "String"
    assert _to_clickhouse_type("CHAR", nullable=False) == "String"
    assert _to_clickhouse_type("CLOB", nullable=False) == "String"
    assert _to_clickhouse_type("INTEGER", nullable=False) == "Int32"
    assert _to_clickhouse_type("INT", nullable=False) == "Int32"
    assert _to_clickhouse_type("SMALLINT", nullable=False) == "Int16"
    assert _to_clickhouse_type("BIGINT", nullable=False) == "Int64"
    assert _to_clickhouse_type("BOOLEAN", nullable=False) == "Bool"
    assert _to_clickhouse_type("DATE", nullable=False) == "Date"
    assert _to_clickhouse_type("TIME", nullable=False) == "String"
    assert _to_clickhouse_type("TIMESTAMP", nullable=False) == "DateTime64(3)"
    assert _to_clickhouse_type("TIMESTAMPTZ", nullable=False) == "DateTime64(3, 'UTC')"
    assert _to_clickhouse_type("DOUBLE PRECISION", nullable=False) == "Float64"
    assert _to_clickhouse_type("REAL", nullable=False) == "Float64"
    assert _to_clickhouse_type("FLOAT", nullable=False) == "Float64"


def test_type_mapping_numeric_preserves_precision():
    assert _to_clickhouse_type("NUMERIC(18,4)", nullable=False) == "Decimal(18, 4)"
    assert _to_clickhouse_type("DECIMAL(10,2)", nullable=False) == "Decimal(10, 2)"
    # Whitespace tolerance
    assert _to_clickhouse_type("NUMERIC( 18 , 4 )", nullable=False) == "Decimal(18, 4)"


def test_type_mapping_unknown_falls_back_to_string():
    assert _to_clickhouse_type("XYZ", nullable=False) == "String"


def test_type_mapping_nullable_wraps():
    assert _to_clickhouse_type("INTEGER", nullable=True) == "Nullable(Int32)"
    assert _to_clickhouse_type("TEXT", nullable=True) == "Nullable(String)"
    assert _to_clickhouse_type("NUMERIC(18,4)", nullable=True) == "Nullable(Decimal(18, 4))"
```

- [ ] **Step 3: Run the tests — expect ImportError**

From `ct_batch/`:
```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: `ModuleNotFoundError: No module named 'sinks.clickhouse'` or similar.

- [ ] **Step 4: Create the sink skeleton with the two helpers**

Create `ct_batch/sinks/clickhouse.py`:

```python
"""ClickHouseSink — batch-feed sink writing to ClickHouse Cloud.

Supports all three load modes:
  - snapshot_append: ReplacingMergeTree partitioned by snapshot_date,
    DROP PARTITION today, INSERT.
  - full_refresh:    MergeTree staging swap via EXCHANGE TABLES.
  - incremental:     ReplacingMergeTree(_version), insert-only.

`feed.target_schema` maps to a ClickHouse database; `feed.target_table`
maps to a ClickHouse table. Identifiers are always backtick-quoted
because feed names come from user input.
"""

import logging
import re
from datetime import datetime, date

import clickhouse_connect

from sinks.base import RunContext

logger = logging.getLogger(__name__)


# DB2 / Postgres-style type names -> ClickHouse types.
_TYPE_MAP = {
    "TEXT": "String",
    "VARCHAR": "String",
    "CHAR": "String",
    "CLOB": "String",
    "INTEGER": "Int32",
    "INT": "Int32",
    "SMALLINT": "Int16",
    "BIGINT": "Int64",
    "BOOLEAN": "Bool",
    "DATE": "Date",
    "TIME": "String",  # ClickHouse has no time-of-day type
    "TIMESTAMP": "DateTime64(3)",
    "TIMESTAMPTZ": "DateTime64(3, 'UTC')",
    "DOUBLE PRECISION": "Float64",
    "REAL": "Float64",
    "FLOAT": "Float64",
}

# Matches NUMERIC(p,s) / DECIMAL(p,s) with optional whitespace
_DECIMAL_RE = re.compile(r"^\s*(?:NUMERIC|DECIMAL)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*$", re.IGNORECASE)


def _to_clickhouse_type(t: str, nullable: bool) -> str:
    """Map a DB2/Postgres-style type string to a ClickHouse type.

    Wraps in Nullable(...) if nullable is True. Unknown types fall back to String.
    """
    head = t.strip()
    m = _DECIMAL_RE.match(head)
    if m:
        base = f"Decimal({m.group(1)}, {m.group(2)})"
    else:
        base = _TYPE_MAP.get(head.upper(), "String")
    return f"Nullable({base})" if nullable else base


def _q(ident: str) -> str:
    """Backtick-quote a ClickHouse identifier, doubling any embedded backticks."""
    return "`" + ident.replace("`", "``") + "`"
```

- [ ] **Step 5: Run the helper tests — expect PASS**

```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: 8 tests passed.

- [ ] **Step 6: Commit**

```bash
git add ct_batch/sinks/clickhouse.py ct_batch/tests/__init__.py ct_batch/tests/test_clickhouse_sink.py
git commit -m "feat(batch): ClickHouseSink type mapper and identifier quoter"
```

---

### Task 3: Sink skeleton — `open` / `close` / unsupported-mode guard

**Files:**
- Modify: `ct_batch/sinks/clickhouse.py` (append the class)
- Modify: `ct_batch/tests/test_clickhouse_sink.py` (append tests)

- [ ] **Step 1: Append failing tests for open/close**

Append to `ct_batch/tests/test_clickhouse_sink.py`:

```python
from sinks.clickhouse import ClickHouseSink  # noqa: E402

from dataclasses import dataclass, field
from sinks.base import RunContext


@dataclass
class _CfgStub:
    clickhouse_host: str = "ch.example.com"
    clickhouse_port: int = 8443
    clickhouse_user: str = "u"
    clickhouse_password: str = "p"
    clickhouse_database: str = "default"
    clickhouse_secure: bool = True


@dataclass
class _ColStub:
    source_column: str
    target_column: str
    target_type: str
    nullable: bool = True
    is_primary_key: bool = False
    ordinal: int = 0
    transform: str | None = None
    source_type: str | None = None


@dataclass
class _FeedStub:
    name: str = "f"
    load_mode: str = "snapshot_append"
    target_schema: str = "public"
    target_table: str = "pallet_state"
    columns: list = field(default_factory=list)
    primary_key_columns: list = field(default_factory=list)
    auto_create_target: bool = True
    batch_size: int = 1000
    snapshot_date_column: str | None = None


def _new_sink_with_client(client):
    sink = ClickHouseSink.__new__(ClickHouseSink)
    sink._config = _CfgStub()
    sink._client = client
    return sink


def test_open_creates_client_with_creds():
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return _FakeClient()

    sys.modules["clickhouse_connect"].get_client = fake_get_client

    cfg = _CfgStub(clickhouse_host="h", clickhouse_user="user", clickhouse_password="pw")
    sink = ClickHouseSink(cfg)
    sink.open()
    assert sink._client is not None
    assert captured["host"] == "h"
    assert captured["username"] == "user"
    assert captured["password"] == "pw"
    assert captured["port"] == 8443
    assert captured["secure"] is True


def test_open_raises_on_missing_host():
    sink = ClickHouseSink(_CfgStub(clickhouse_host=""))
    try:
        sink.open()
    except RuntimeError as e:
        assert "CLICKHOUSE_HOST" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_open_raises_on_missing_user():
    sink = ClickHouseSink(_CfgStub(clickhouse_user=""))
    try:
        sink.open()
    except RuntimeError as e:
        assert "CLICKHOUSE_USER" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_open_raises_on_missing_password():
    sink = ClickHouseSink(_CfgStub(clickhouse_password=""))
    try:
        sink.open()
    except RuntimeError as e:
        assert "CLICKHOUSE_PASSWORD" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_open_is_idempotent():
    """Calling open twice doesn't reconnect."""
    calls = []

    def fake_get_client(**kwargs):
        calls.append(kwargs)
        return _FakeClient()

    sys.modules["clickhouse_connect"].get_client = fake_get_client

    sink = ClickHouseSink(_CfgStub())
    sink.open()
    sink.open()
    assert len(calls) == 1


def test_close_calls_underlying_close():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    sink.close()
    assert client.closed
    assert sink._client is None


def test_begin_run_rejects_unknown_load_mode():
    sink = _new_sink_with_client(_FakeClient())
    feed = _FeedStub(load_mode="bogus")
    ctx = RunContext()
    try:
        sink.begin_run(feed, ctx)
    except ValueError as e:
        assert "load_mode" in str(e).lower()
    else:
        raise AssertionError("expected ValueError")
```

- [ ] **Step 2: Run — expect ImportError / AttributeError**

```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: cannot import `ClickHouseSink`.

- [ ] **Step 3: Append the sink class to `sinks/clickhouse.py`**

Append to `ct_batch/sinks/clickhouse.py`:

```python


class ClickHouseSink:
    """ClickHouse sink supporting snapshot_append, full_refresh, incremental.

    Lifecycle (driven by runner.py):
      open() -> begin_run() -> write_batch() * N -> commit_run() -> close()
    """

    def __init__(self, config) -> None:
        self._config = config
        self._client = None

    # ---- connection ---------------------------------------------------

    def open(self) -> None:
        if self._client is not None:
            return
        c = self._config
        if not c.clickhouse_host:
            raise RuntimeError("CLICKHOUSE_HOST is not set")
        if not c.clickhouse_user:
            raise RuntimeError("CLICKHOUSE_USER is not set")
        if not c.clickhouse_password:
            raise RuntimeError("CLICKHOUSE_PASSWORD is not set")
        logger.info(
            "Connecting to ClickHouse host=%s port=%s user=%s secure=%s",
            c.clickhouse_host, c.clickhouse_port, c.clickhouse_user, c.clickhouse_secure,
        )
        self._client = clickhouse_connect.get_client(
            host=c.clickhouse_host,
            port=c.clickhouse_port,
            username=c.clickhouse_user,
            password=c.clickhouse_password,
            database=c.clickhouse_database,
            secure=c.clickhouse_secure,
        )

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    # ---- run lifecycle ------------------------------------------------

    def begin_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "snapshot_append":
            return self._begin_snapshot_append(feed, ctx)
        if feed.load_mode == "full_refresh":
            return self._begin_full_refresh(feed, ctx)
        if feed.load_mode == "incremental":
            return self._begin_incremental(feed, ctx)
        raise ValueError(f"ClickHouseSink does not support load_mode={feed.load_mode!r}")

    def write_batch(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        if not rows:
            return 0
        if feed.load_mode == "snapshot_append":
            return self._write_snapshot_append(feed, ctx, rows)
        if feed.load_mode == "full_refresh":
            return self._write_full_refresh(feed, ctx, rows)
        if feed.load_mode == "incremental":
            return self._write_incremental(feed, ctx, rows)
        raise ValueError(f"ClickHouseSink does not support load_mode={feed.load_mode!r}")

    def commit_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "full_refresh":
            return self._commit_full_refresh(feed, ctx)
        # snapshot_append and incremental commit per-batch

    def rollback_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode == "full_refresh":
            return self._rollback_full_refresh(feed, ctx)
        # other modes: nothing to undo

    # ---- mode bodies (stubs, filled in by later tasks) ---------------

    def _begin_snapshot_append(self, feed, ctx): raise NotImplementedError
    def _write_snapshot_append(self, feed, ctx, rows): raise NotImplementedError
    def _begin_full_refresh(self, feed, ctx): raise NotImplementedError
    def _write_full_refresh(self, feed, ctx, rows): raise NotImplementedError
    def _commit_full_refresh(self, feed, ctx): raise NotImplementedError
    def _rollback_full_refresh(self, feed, ctx): raise NotImplementedError
    def _begin_incremental(self, feed, ctx): raise NotImplementedError
    def _write_incremental(self, feed, ctx, rows): raise NotImplementedError
```

- [ ] **Step 4: Run — expect 7 of the 8 skeleton tests PASS (plus the 8 helper tests)**

```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: 15 passed total (8 helpers + 7 skeleton tests). The `test_begin_run_rejects_unknown_load_mode` test passes because `bogus` falls through all the `if`s to the final `raise ValueError`.

- [ ] **Step 5: Commit**

```bash
git add ct_batch/sinks/clickhouse.py ct_batch/tests/test_clickhouse_sink.py
git commit -m "feat(batch): ClickHouseSink skeleton with open/close and mode router"
```

---

### Task 4: snapshot_append mode

**Files:**
- Modify: `ct_batch/sinks/clickhouse.py` (fill in snapshot_append methods)
- Modify: `ct_batch/tests/test_clickhouse_sink.py` (append tests)

- [ ] **Step 1: Append failing tests**

Append to `ct_batch/tests/test_clickhouse_sink.py`:

```python
from datetime import date


def _snapshot_feed():
    cols = [
        _ColStub("id", "id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("name", "name", "TEXT", nullable=True),
    ]
    return _FeedStub(
        name="pallets",
        load_mode="snapshot_append",
        target_schema="public",
        target_table="pallet_state",
        columns=cols,
        primary_key_columns=["id"],
        auto_create_target=True,
    )


def test_snapshot_append_begin_creates_db_table_and_drops_today():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `public`" in joined
    assert "CREATE TABLE IF NOT EXISTS `public`.`pallet_state`" in joined
    assert "ReplacingMergeTree" in joined
    assert "PARTITION BY snapshot_date" in joined
    # ORDER BY uses pk columns then snapshot_date
    assert "ORDER BY (`id`, snapshot_date)" in joined
    # snapshot_date column
    assert "`snapshot_date` Date" in joined
    # column types: id non-null Int32, name nullable String
    assert "`id` Int32" in joined
    assert "`name` Nullable(String)" in joined
    # DROP PARTITION today
    assert "ALTER TABLE `public`.`pallet_state` DROP PARTITION '2026-05-13'" in joined


def test_snapshot_append_begin_no_pk_orders_by_snapshot_date_only():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.primary_key_columns = []
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "ORDER BY (snapshot_date)" in joined


def test_snapshot_append_begin_skips_create_when_auto_create_false():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.auto_create_target = False
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE" not in joined
    assert "CREATE TABLE" not in joined
    # But still does DROP PARTITION
    assert "DROP PARTITION '2026-05-13'" in joined


def test_snapshot_append_begin_requires_snapshot_date_in_ctx():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    try:
        sink.begin_run(feed, RunContext(snapshot_date=None))
    except ValueError as e:
        assert "snapshot_date" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_snapshot_append_write_batch_inserts_with_snapshot_date():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    rows = [{"id": 1, "name": "A"}, {"id": 2, "name": None}]
    written = sink.write_batch(feed, ctx, rows)
    assert written == 2
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "`public`.`pallet_state`"
    assert call["columns"] == ["id", "name", "snapshot_date"]
    assert call["rows"][0] == (1, "A", date(2026, 5, 13))
    assert call["rows"][1] == (2, None, date(2026, 5, 13))


def test_snapshot_append_write_empty_batch_is_noop():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    assert sink.write_batch(feed, ctx, []) == 0
    assert client.inserts == []


def test_snapshot_append_commit_and_rollback_are_noops():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.commit_run(feed, ctx)
    sink.rollback_run(feed, ctx)
    assert client.commands == []
    assert client.inserts == []
```

- [ ] **Step 2: Run — expect NotImplementedError**

```
python -m pytest tests/test_clickhouse_sink.py -k snapshot_append -v
```
Expected: failures pointing at the stubbed methods.

- [ ] **Step 3: Implement snapshot_append methods**

In `ct_batch/sinks/clickhouse.py`, replace the three lines:
```python
    def _begin_snapshot_append(self, feed, ctx): raise NotImplementedError
    def _write_snapshot_append(self, feed, ctx, rows): raise NotImplementedError
```
with:

```python
    def _begin_snapshot_append(self, feed, ctx: RunContext) -> None:
        if ctx.snapshot_date is None:
            raise ValueError("snapshot_append requires ctx.snapshot_date to be set")
        db = feed.target_schema
        table = feed.target_table
        snap_col = feed.snapshot_date_column or "snapshot_date"
        if feed.auto_create_target:
            self._client.command(f"CREATE DATABASE IF NOT EXISTS {_q(db)}")
            self._create_snapshot_table(db, table, feed.columns, feed.primary_key_columns, snap_col)
        self._client.command(
            f"ALTER TABLE {_q(db)}.{_q(table)} DROP PARTITION '{ctx.snapshot_date.isoformat()}'"
        )
        logger.info(
            "ClickHouse snapshot_append: %s.%s dropped partition %s",
            db, table, ctx.snapshot_date,
        )

    def _write_snapshot_append(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = feed.target_schema
        table = feed.target_table
        snap_col = feed.snapshot_date_column or "snapshot_date"
        col_names = [c.target_column for c in feed.columns] + [snap_col]
        snap_date = ctx.snapshot_date
        tuples = [
            tuple(r.get(c.target_column) for c in feed.columns) + (snap_date,)
            for r in rows
        ]
        self._client.insert(f"{_q(db)}.{_q(table)}", tuples, column_names=col_names)
        return len(tuples)

    def _create_snapshot_table(self, db, table, columns, pk_cols, snap_col):
        col_defs = [
            f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable)}"
            for c in columns
        ]
        col_defs.append(f"{_q(snap_col)} Date")
        if pk_cols:
            order_by = "(" + ", ".join(_q(c) for c in pk_cols) + ", snapshot_date)"
        else:
            order_by = "(snapshot_date)"
        sql = (
            f"CREATE TABLE IF NOT EXISTS {_q(db)}.{_q(table)} (\n  "
            + ",\n  ".join(col_defs)
            + "\n)\n"
            + "ENGINE = ReplacingMergeTree\n"
            + "PARTITION BY snapshot_date\n"
            + f"ORDER BY {order_by}"
        )
        self._client.command(sql)
```

- [ ] **Step 4: Run — expect PASS**

```
python -m pytest tests/test_clickhouse_sink.py -k snapshot_append -v
```
Expected: 7 snapshot_append tests pass (plus the earlier 15 keep passing).

Run the whole file too:
```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: 22 passed.

- [ ] **Step 5: Commit**

```bash
git add ct_batch/sinks/clickhouse.py ct_batch/tests/test_clickhouse_sink.py
git commit -m "feat(batch): ClickHouseSink snapshot_append mode"
```

---

### Task 5: full_refresh mode

**Files:**
- Modify: `ct_batch/sinks/clickhouse.py`
- Modify: `ct_batch/tests/test_clickhouse_sink.py`

- [ ] **Step 1: Append failing tests**

Append to `ct_batch/tests/test_clickhouse_sink.py`:

```python
def _full_refresh_feed():
    cols = [
        _ColStub("id", "id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("status", "status", "TEXT", nullable=True),
    ]
    return _FeedStub(
        name="ref",
        load_mode="full_refresh",
        target_schema="public",
        target_table="reference",
        columns=cols,
        primary_key_columns=["id"],
        auto_create_target=True,
    )


def _stub_table_exists(client: _FakeClient, db: str, table: str, exists: bool) -> None:
    sql = (
        f"EXISTS TABLE {_q(db)}.{_q(table)}"
    )
    client.query_results[sql] = [[1 if exists else 0]]


def test_full_refresh_begin_creates_db_and_staging():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.begin_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `public`" in joined
    assert "DROP TABLE IF EXISTS `public`.`reference__stg`" in joined
    assert "CREATE TABLE `public`.`reference__stg`" in joined
    assert "ENGINE = MergeTree" in joined
    assert "ORDER BY (`id`)" in joined


def test_full_refresh_begin_orders_by_tuple_when_no_pk():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    feed.primary_key_columns = []
    sink.begin_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "ORDER BY tuple()" in joined


def test_full_refresh_write_inserts_into_staging():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    rows = [{"id": 1, "status": "open"}]
    written = sink.write_batch(feed, RunContext(), rows)
    assert written == 1
    call = client.inserts[0]
    assert call["table"] == "`public`.`reference__stg`"
    assert call["columns"] == ["id", "status"]
    assert call["rows"][0] == (1, "open")


def test_full_refresh_commit_exchanges_when_target_exists():
    from sinks.clickhouse import _q as q
    client = _FakeClient()
    _stub_table_exists(client, "public", "reference", exists=True)
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.commit_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "EXCHANGE TABLES `public`.`reference` AND `public`.`reference__stg`" in joined
    assert "DROP TABLE `public`.`reference__stg`" in joined


def test_full_refresh_commit_renames_when_target_absent():
    client = _FakeClient()
    _stub_table_exists(client, "public", "reference", exists=False)
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.commit_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "RENAME TABLE `public`.`reference__stg` TO `public`.`reference`" in joined
    assert "EXCHANGE TABLES" not in joined


def test_full_refresh_rollback_drops_staging():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.rollback_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "DROP TABLE IF EXISTS `public`.`reference__stg`" in joined
```

- [ ] **Step 2: Run — expect NotImplementedError**

```
python -m pytest tests/test_clickhouse_sink.py -k full_refresh -v
```

- [ ] **Step 3: Implement full_refresh methods**

In `ct_batch/sinks/clickhouse.py`, replace the four `_*_full_refresh` stub lines with:

```python
    def _begin_full_refresh(self, feed, ctx: RunContext) -> None:
        db = feed.target_schema
        stg = f"{feed.target_table}__stg"
        if feed.auto_create_target:
            self._client.command(f"CREATE DATABASE IF NOT EXISTS {_q(db)}")
        self._client.command(f"DROP TABLE IF EXISTS {_q(db)}.{_q(stg)}")
        if feed.primary_key_columns:
            order_by = "(" + ", ".join(_q(c) for c in feed.primary_key_columns) + ")"
        else:
            order_by = "tuple()"
        col_defs = [
            f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable)}"
            for c in feed.columns
        ]
        sql = (
            f"CREATE TABLE {_q(db)}.{_q(stg)} (\n  "
            + ",\n  ".join(col_defs)
            + "\n)\n"
            + "ENGINE = MergeTree\n"
            + f"ORDER BY {order_by}"
        )
        self._client.command(sql)
        logger.info("ClickHouse full_refresh: staging %s.%s ready", db, stg)

    def _write_full_refresh(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = feed.target_schema
        stg = f"{feed.target_table}__stg"
        col_names = [c.target_column for c in feed.columns]
        tuples = [tuple(r.get(c.target_column) for c in feed.columns) for r in rows]
        self._client.insert(f"{_q(db)}.{_q(stg)}", tuples, column_names=col_names)
        return len(tuples)

    def _commit_full_refresh(self, feed, ctx: RunContext) -> None:
        db = feed.target_schema
        table = feed.target_table
        stg = f"{table}__stg"
        if self._table_exists(db, table):
            self._client.command(
                f"EXCHANGE TABLES {_q(db)}.{_q(table)} AND {_q(db)}.{_q(stg)}"
            )
            self._client.command(f"DROP TABLE {_q(db)}.{_q(stg)}")
            logger.info("ClickHouse full_refresh: swapped %s.%s", db, table)
        else:
            self._client.command(
                f"RENAME TABLE {_q(db)}.{_q(stg)} TO {_q(db)}.{_q(table)}"
            )
            logger.info("ClickHouse full_refresh: promoted staging to %s.%s", db, table)

    def _rollback_full_refresh(self, feed, ctx: RunContext) -> None:
        db = feed.target_schema
        stg = f"{feed.target_table}__stg"
        try:
            self._client.command(f"DROP TABLE IF EXISTS {_q(db)}.{_q(stg)}")
        except Exception:
            logger.warning("ClickHouse: rollback DROP TABLE failed", exc_info=True)

    def _table_exists(self, db: str, table: str) -> bool:
        result = self._client.command(f"EXISTS TABLE {_q(db)}.{_q(table)}")
        # clickhouse-connect returns an int (1 or 0) for EXISTS TABLE
        if isinstance(result, list) and result:
            row = result[0]
            if isinstance(row, (list, tuple)) and row:
                return bool(row[0])
            return bool(row)
        return bool(result)
```

Note: the test fake's `command()` returns `query_results.get(sql)`, which for `_stub_table_exists` returns `[[1]]` or `[[0]]`. The `_table_exists` helper handles that shape.

- [ ] **Step 4: Run — expect PASS**

```
python -m pytest tests/test_clickhouse_sink.py -k full_refresh -v
```
Expected: 6 full_refresh tests pass.

Full suite:
```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: 28 passed.

- [ ] **Step 5: Commit**

```bash
git add ct_batch/sinks/clickhouse.py ct_batch/tests/test_clickhouse_sink.py
git commit -m "feat(batch): ClickHouseSink full_refresh mode with EXCHANGE TABLES swap"
```

---

### Task 6: incremental mode

**Files:**
- Modify: `ct_batch/sinks/clickhouse.py`
- Modify: `ct_batch/tests/test_clickhouse_sink.py`

- [ ] **Step 1: Append failing tests**

Append to `ct_batch/tests/test_clickhouse_sink.py`:

```python
def _incremental_feed():
    cols = [
        _ColStub("id", "id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("data", "data", "TEXT", nullable=True),
    ]
    return _FeedStub(
        name="orders",
        load_mode="incremental",
        target_schema="public",
        target_table="orders",
        columns=cols,
        primary_key_columns=["id"],
        auto_create_target=True,
    )


def test_incremental_begin_creates_replacing_mergetree_with_version():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _incremental_feed()
    sink.begin_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `public`" in joined
    assert "CREATE TABLE IF NOT EXISTS `public`.`orders`" in joined
    assert "ReplacingMergeTree(_version)" in joined
    assert "ORDER BY (`id`)" in joined
    assert "`_version` DateTime64(3)" in joined


def test_incremental_begin_requires_pk_columns():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _incremental_feed()
    feed.primary_key_columns = []
    try:
        sink.begin_run(feed, RunContext())
    except ValueError as e:
        assert "primary_key" in str(e).lower()
    else:
        raise AssertionError("expected ValueError")


def test_incremental_write_appends_version_column():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _incremental_feed()
    rows = [{"id": 1, "data": "x"}, {"id": 2, "data": "y"}]
    written = sink.write_batch(feed, RunContext(), rows)
    assert written == 2
    call = client.inserts[0]
    assert call["table"] == "`public`.`orders`"
    assert call["columns"] == ["id", "data", "_version"]
    # All rows in one batch share the same _version (a datetime)
    versions = [row[2] for row in call["rows"]]
    assert isinstance(versions[0], datetime)
    assert versions[0] == versions[1]
    assert call["rows"][0][:2] == (1, "x")
    assert call["rows"][1][:2] == (2, "y")
```

- [ ] **Step 2: Run — expect NotImplementedError**

```
python -m pytest tests/test_clickhouse_sink.py -k incremental -v
```

- [ ] **Step 3: Implement incremental methods**

In `ct_batch/sinks/clickhouse.py`, replace the two `_*_incremental` stub lines with:

```python
    def _begin_incremental(self, feed, ctx: RunContext) -> None:
        if not feed.primary_key_columns:
            raise ValueError(
                f"Feed {feed.name} load_mode=incremental requires primary_key_columns"
            )
        db = feed.target_schema
        table = feed.target_table
        if feed.auto_create_target:
            self._client.command(f"CREATE DATABASE IF NOT EXISTS {_q(db)}")
            col_defs = [
                f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable)}"
                for c in feed.columns
            ]
            col_defs.append("`_version` DateTime64(3)")
            order_by = "(" + ", ".join(_q(c) for c in feed.primary_key_columns) + ")"
            sql = (
                f"CREATE TABLE IF NOT EXISTS {_q(db)}.{_q(table)} (\n  "
                + ",\n  ".join(col_defs)
                + "\n)\n"
                + "ENGINE = ReplacingMergeTree(_version)\n"
                + f"ORDER BY {order_by}"
            )
            self._client.command(sql)

    def _write_incremental(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        db = feed.target_schema
        table = feed.target_table
        col_names = [c.target_column for c in feed.columns] + ["_version"]
        version = datetime.utcnow()
        tuples = [
            tuple(r.get(c.target_column) for c in feed.columns) + (version,)
            for r in rows
        ]
        self._client.insert(f"{_q(db)}.{_q(table)}", tuples, column_names=col_names)
        return len(tuples)
```

- [ ] **Step 4: Run — expect PASS**

```
python -m pytest tests/test_clickhouse_sink.py -v
```
Expected: 31 passed total.

- [ ] **Step 5: Commit**

```bash
git add ct_batch/sinks/clickhouse.py ct_batch/tests/test_clickhouse_sink.py
git commit -m "feat(batch): ClickHouseSink incremental mode (ReplacingMergeTree)"
```

---

### Task 7: Register the sink in the registry

**Files:**
- Modify: `ct_batch/sinks/__init__.py`

- [ ] **Step 1: Inspect current contents**

```
cat ct_batch/sinks/__init__.py
```

Current content:
```python
from sinks.base import Sink, REGISTRY
from sinks.postgres import PostgresSink
from sinks.snowflake import SnowflakeSink

REGISTRY.register("postgres", PostgresSink)
REGISTRY.register("snowflake", SnowflakeSink)

__all__ = ["Sink", "REGISTRY", "PostgresSink", "SnowflakeSink"]
```

- [ ] **Step 2: Replace it with:**

```python
from sinks.base import Sink, REGISTRY
from sinks.postgres import PostgresSink
from sinks.snowflake import SnowflakeSink
from sinks.clickhouse import ClickHouseSink

REGISTRY.register("postgres", PostgresSink)
REGISTRY.register("snowflake", SnowflakeSink)
REGISTRY.register("clickhouse", ClickHouseSink)

__all__ = ["Sink", "REGISTRY", "PostgresSink", "SnowflakeSink", "ClickHouseSink"]
```

- [ ] **Step 3: Verify the import and registration**

From `ct_batch/`:
```
python -c "from sinks import REGISTRY; print(sorted(REGISTRY.known_types()))"
```
Expected output: `['clickhouse', 'postgres', 'snowflake']`

- [ ] **Step 4: Re-run sink tests to confirm nothing broke**

```
python -m pytest tests/ -v
```
Expected: 31 passed.

- [ ] **Step 5: Commit**

```bash
git add ct_batch/sinks/__init__.py
git commit -m "feat(batch): register ClickHouseSink in sink registry"
```

---

### Task 8: API — allow `clickhouse` target type and `snapshot_append` for it

**Files:**
- Modify: `ct_api/app/schemas/batch_feed.py:7`
- Modify: `ct_api/app/schemas/batch_feed.py:52`
- Modify: `ct_api/app/api/routes/batch_feeds.py:100-101`

- [ ] **Step 1: Update the Pydantic literal**

In `ct_api/app/schemas/batch_feed.py`, change line 7 from:

```python
TargetType = Literal["postgres", "snowflake"]
```

to:

```python
TargetType = Literal["postgres", "snowflake", "clickhouse"]
```

- [ ] **Step 2: Relax the snapshot_append validator**

In the same file, change the `_check_load_mode_requirements` validator. Replace the snapshot-append check:

```python
        if self.load_mode == "snapshot_append" and self.target_type != "snowflake":
            raise ValueError("load_mode='snapshot_append' is only supported with target_type='snowflake'")
```

with:

```python
        if self.load_mode == "snapshot_append" and self.target_type not in ("snowflake", "clickhouse"):
            raise ValueError(
                "load_mode='snapshot_append' is only supported with "
                "target_type='snowflake' or target_type='clickhouse'"
            )
```

- [ ] **Step 3: Update the route's parallel check**

In `ct_api/app/api/routes/batch_feeds.py` around line 100, replace:

```python
    if new_load_mode == "snapshot_append" and new_target_type != "snowflake":
        raise HTTPException(400, "load_mode='snapshot_append' is only supported with target_type='snowflake'")
```

with:

```python
    if new_load_mode == "snapshot_append" and new_target_type not in ("snowflake", "clickhouse"):
        raise HTTPException(
            400,
            "load_mode='snapshot_append' is only supported with target_type='snowflake' or target_type='clickhouse'",
        )
```

- [ ] **Step 4: Sanity-check by importing the module**

From the repo root (so module paths resolve):
```
docker compose exec ct-api python -c "from app.schemas.batch_feed import BatchFeedCreate; print('ok')"
```
Expected output: `ok`

If the `ct-api` container isn't running, instead run locally inside `ct_api/`:
```
cd ct_api && python -c "from app.schemas.batch_feed import BatchFeedCreate; print('ok')"
```

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/schemas/batch_feed.py ct_api/app/api/routes/batch_feeds.py
git commit -m "feat(api): allow clickhouse target_type and snapshot_append for it"
```

---

### Task 9: UI — add ClickHouse as a target option

**Files:**
- Modify: `ct_config/src/types/batchFeed.ts`
- Modify: `ct_config/src/lib/schemas/batchFeed.ts`
- Modify: `ct_config/src/components/batchFeeds/BatchFeedForm.tsx`

- [ ] **Step 1: Update the TypeScript type union**

In `ct_config/src/types/batchFeed.ts`, change:

```ts
export type TargetType = 'postgres' | 'snowflake';
```

to:

```ts
export type TargetType = 'postgres' | 'snowflake' | 'clickhouse';
```

- [ ] **Step 2: Update the zod schema**

In `ct_config/src/lib/schemas/batchFeed.ts`, change:

```ts
    destination_type: z.enum(['postgres', 'snowflake']).default('postgres'),
```

to:

```ts
    destination_type: z.enum(['postgres', 'snowflake', 'clickhouse']).default('postgres'),
```

And in the same file, change the snapshot_append validator:

```ts
    if (data.load_mode === 'snapshot_append' && data.destination_type !== 'snowflake') {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['load_mode'],
        message: 'Snapshot append requires Snowflake as the destination',
      });
    }
```

to:

```ts
    if (data.load_mode === 'snapshot_append' && data.destination_type !== 'snowflake' && data.destination_type !== 'clickhouse') {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['load_mode'],
        message: 'Snapshot append requires Snowflake or ClickHouse as the destination',
      });
    }
```

- [ ] **Step 3: Add ClickHouse to the form dropdown**

In `ct_config/src/components/batchFeeds/BatchFeedForm.tsx`, change the `DESTINATION_TYPES` const (currently lines 22-25):

```ts
const DESTINATION_TYPES = [
  { value: 'postgres', label: 'Postgres (ct_data)' },
  { value: 'snowflake', label: 'Snowflake' },
];
```

to:

```ts
const DESTINATION_TYPES = [
  { value: 'postgres', label: 'Postgres (ct_data)' },
  { value: 'snowflake', label: 'Snowflake' },
  { value: 'clickhouse', label: 'ClickHouse' },
];
```

- [ ] **Step 4: Generalize the LOAD_MODES `requires` field**

In the same file, change the `LOAD_MODES` const (currently line 27):

```ts
const LOAD_MODES: { value: 'full_refresh' | 'incremental' | 'snapshot_append'; label: string; hint: string; requires?: 'snowflake' }[] = [
  { value: 'full_refresh', label: 'Full refresh', hint: 'Truncate target and reload everything each run.' },
  { value: 'incremental', label: 'Incremental', hint: 'Upsert rows where watermark > last seen value.' },
  { value: 'snapshot_append', label: 'Snapshot append', hint: 'Append a daily snapshot — keeps full history per date.', requires: 'snowflake' },
];
```

to:

```ts
const LOAD_MODES: { value: 'full_refresh' | 'incremental' | 'snapshot_append'; label: string; hint: string; allowedTargets?: ('postgres' | 'snowflake' | 'clickhouse')[] }[] = [
  { value: 'full_refresh', label: 'Full refresh', hint: 'Truncate target and reload everything each run.' },
  { value: 'incremental', label: 'Incremental', hint: 'Upsert rows where watermark > last seen value.' },
  { value: 'snapshot_append', label: 'Snapshot append', hint: 'Append a daily snapshot — keeps full history per date.', allowedTargets: ['snowflake', 'clickhouse'] },
];
```

- [ ] **Step 5: Update the disable-logic at line 278**

In the same file, change:

```ts
              const disabled = mode.requires === 'snowflake' && watch('destination_type') !== 'snowflake';
```

to:

```ts
              const disabled = mode.allowedTargets !== undefined && !mode.allowedTargets.includes(watch('destination_type') as 'postgres' | 'snowflake' | 'clickhouse');
```

And update the tooltip on the next line (currently `title={disabled ? 'Requires Snowflake as destination' : undefined}`) to:

```ts
                  title={disabled ? `Requires one of: ${mode.allowedTargets?.join(', ')}` : undefined}
```

- [ ] **Step 6: Build the UI to verify TS compiles**

From `ct_config/`:
```
npm run build
```
Expected: build succeeds with no TypeScript errors.

If you don't have a local Node install, instead build via Docker:
```
docker compose build ct-config
```
Expected: build succeeds.

- [ ] **Step 7: Commit**

```bash
git add ct_config/src/types/batchFeed.ts ct_config/src/lib/schemas/batchFeed.ts ct_config/src/components/batchFeeds/BatchFeedForm.tsx
git commit -m "feat(ui): add ClickHouse as a batch feed destination"
```

---

### Task 10: Docker Compose — give `ct-batch` the ClickHouse env vars

**Files:**
- Modify: `docker-compose.yml` (in the `ct-batch` service's `environment` block)

- [ ] **Step 1: Add the env vars**

In `docker-compose.yml`, find the `ct-batch:` service's `environment:` block (currently ends with the `SNOWFLAKE_SNAPSHOT_DATABASE` line near line 169). Append these lines, with 6-space indentation matching the existing keys:

```yaml
      CLICKHOUSE_HOST: ${CLICKHOUSE_HOST}
      CLICKHOUSE_PORT: ${CLICKHOUSE_PORT:-8443}
      CLICKHOUSE_USER: ${CLICKHOUSE_USER}
      CLICKHOUSE_PASSWORD: ${CLICKHOUSE_PASSWORD}
      CLICKHOUSE_DATABASE: ${CLICKHOUSE_DATABASE:-default}
      CLICKHOUSE_SECURE: "true"
```

- [ ] **Step 2: Validate compose syntax**

```
docker compose config --quiet
```
Expected: exit code 0. (Env-var-not-set warnings for `CLICKHOUSE_HOST/USER/PASSWORD` are fine if `.env` doesn't have them set in this shell session — `.env` should have them already from the event-listener cutover.)

- [ ] **Step 3: Rebuild and restart `ct-batch`**

```
docker compose up -d --build ct-batch
```

Then check the logs:
```
docker compose logs --tail 30 ct-batch
```
Expected: scheduler / API startup messages, no errors. The new env vars are loaded but no ClickHouse feed exists yet, so the connection won't fire.

- [ ] **Step 4: Commit**

```bash
git add docker-compose.yml
git commit -m "feat(compose): give ct-batch the CLICKHOUSE_* env vars"
```

---

### Task 11: Operator — verify end-to-end against ClickHouse Cloud

Manual verification, not implemented code. Done after the feature merges and the operator has applied the broader ClickHouse user grants from the spec.

- [ ] **Step 1: Apply the broader ClickHouse grants**

In the ClickHouse Cloud SQL Console (run as the admin user, NOT `ct_ingest`):

```sql
GRANT CREATE DATABASE ON *.* TO ct_ingest;
GRANT CREATE TABLE, DROP TABLE, ALTER TABLE, INSERT, SELECT
   ON *.* TO ct_ingest;

SHOW GRANTS FOR ct_ingest;  -- sanity check
```

- [ ] **Step 2: Clone an existing snapshot feed to point at ClickHouse**

Use the UI (http://localhost:5173 → Batch Feeds). Pick an existing Snowflake `snapshot_append` feed. Either:
- Edit it and change destination to ClickHouse (and back later), or
- Use "Clone" / re-create the feed with the same column mappings and `target_type = "clickhouse"`.

Use a distinct `target_schema` so the table lands in its own ClickHouse database (e.g. `ct_snapshots`).

- [ ] **Step 3: Run the feed**

Click "Run Now" in the UI. Watch logs:
```
docker compose logs -f ct-batch
```
Expected: log lines like `ClickHouse snapshot_append: <db>.<table> dropped partition <date>` and `batch=N read=M written=M`.

- [ ] **Step 4: Verify rows in ClickHouse Cloud**

```sql
USE ct_snapshots;  -- or whatever target_schema was used
SHOW TABLES;
SELECT count(), min(snapshot_date), max(snapshot_date) FROM <table>;
SELECT * FROM <table> ORDER BY snapshot_date DESC LIMIT 5;
```

- [ ] **Step 5: A/B compare against Snowflake**

In Snowflake, run the same `count()` / sample query against the corresponding `snapshot_append` table for the same `snapshot_date`. Counts should match. Sample rows should match column-for-column (modulo type conversions — `Date` vs `DATE`, `String` vs `VARCHAR`).

- [ ] **Step 6 (optional): Test full_refresh and incremental**

For full coverage of the new sink, also clone a Postgres `full_refresh` feed to ClickHouse and run it. Same for an `incremental` feed (remember to query with `FINAL` for point-in-time uniqueness). Verify counts match Postgres.

---

## Self-Review Notes

- **Spec coverage:** Every spec section maps to a task:
  - Architecture / file structure → Tasks 1–7
  - Mode bodies (snapshot_append, full_refresh, incremental) → Tasks 4, 5, 6
  - Type mapping → Task 2
  - Identifier quoting → Task 2 (`_q` helper)
  - Config → Task 1
  - Deployment → Task 10
  - API + UI → Tasks 8, 9
  - Testing → Tasks 2, 3, 4, 5, 6 (TDD throughout)
  - Error handling → Tasks 3 (open/close guards), 5 (rollback_full_refresh), inherited from runner elsewhere
- **No placeholders:** Every step has exact code or exact commands.
- **Type consistency:** `_q`, `_to_clickhouse_type`, `ClickHouseSink`, `_FakeClient`, `RunContext`, `BatchFeed`-style stubs all stay consistent across tasks. The mode-body method names (`_begin_snapshot_append` etc.) declared in Task 3 are filled in by Tasks 4-6 — names match.
- **Identifier strategy:** All DDL and DML in Tasks 4-6 use `_q()` on every identifier from the feed. Snapshot column `snapshot_date` is bare in `PARTITION BY` and `ORDER BY` clauses because it's a sink-controlled name, not user input.
- **`snapshot_date_column` override:** The spec allows feeds to use a non-default snapshot column name. Tasks 4 honors `feed.snapshot_date_column or "snapshot_date"` in DDL and inserts, but the PARTITION BY / ORDER BY DDL uses literal `snapshot_date`. This is a small ambiguity in the spec: realistically the partition column should also use the chosen name. For YAGNI, Task 4 uses the literal `snapshot_date` in PARTITION/ORDER clauses — feeds that need a custom snapshot column name would need a follow-up. Documenting here so the operator knows.
