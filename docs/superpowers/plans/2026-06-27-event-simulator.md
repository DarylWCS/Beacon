# Event Simulator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a standalone Python CLI in `simulate/` that replays raw WMS table exports (CSV/XLSX) as business events onto the Redis `ct.events` stream, to exercise ClickHouse inserts and metric/alert calculations.

**Architecture:** Flat-module Python package (matching sibling services like `ct_writer`/`ct_router`). A YAML mapping declares per-table how rows become business events. The pipeline is: read files → build events (pure) → merge+sort by timestamp → optional shift-to-now → pace (bulk/paced) → `XADD ct.events`. The downstream router → writer → ClickHouse and accumulator/entity are unchanged and do the rest.

**Tech Stack:** Python 3.12, `redis`, `pandas` (CSV/XLSX reading), `openpyxl` (xlsx engine), `pyyaml`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-06-27-event-simulator-design.md`

## Global Constraints

- Python 3.12+; modern type hints (`str | None`, not `Optional[str]`).
- Flat module layout (no intra-package relative imports). Modules import each other by bare name (e.g. `from mapping import load_mapping`), matching `ct_writer`/`ct_router`.
- Tests live in `simulate/tests/`, start with `sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))` so they import the flat modules — exactly like `ct_writer/tests/test_schema.py`.
- Entry point: `simulate/main.py`, run as `cd simulate && python main.py …`.
- Target Redis publish shape is **identical** to `ct_csnx/service.py::_process_cd_row`: `XADD <stream> * data <json-string>`, where the JSON is `{event_type, event_id, timestamp, source, data}`.
- `data` keys (event field names) are kept verbatim from the mapping (NOT slugged) — `ct_writer/schema.py::event_to_row` reads `data[field_name]` by the original key.
- Default Redis URL `redis://localhost:6379`, default stream `ct.events`.
- All event timestamps are tz-aware UTC internally; serialized to ISO8601 with a `Z` suffix (e.g. `2026-04-11T13:24:55.000000Z`) at emit time.
- Deterministic event id: `uuid.uuid5(SIM_NAMESPACE, "{event_type}|{key1}|{key2}|…")` where `SIM_NAMESPACE = uuid.UUID("a3f1c2d4-5e6f-7081-9234-56789abcdef0")`.

---

### Task 1: Scaffold + mapping loader

**Files:**
- Create: `simulate/requirements.txt`
- Create: `simulate/mapping.py`
- Create: `simulate/tests/__init__.py` (empty)
- Test: `simulate/tests/test_mapping.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `@dataclass TableMapping` with fields: `name: str`, `file: str`, `event_type: str`, `source: str`, `timestamp_column: str`, `event_id_keys: list[str]`, `fields: dict[str, str]`, `row_filter: str | None = None`.
  - `@dataclass SimMapping` with `tables: list[TableMapping]`.
  - `load_mapping(path: str) -> SimMapping` — parses YAML, validates, raises `ValueError` with a clear message on missing/empty required keys.

- [ ] **Step 1: Create `simulate/requirements.txt`**

```text
redis>=5.0.0
pandas>=2.2.0
openpyxl>=3.1.0
pyyaml>=6.0
pytest>=8.0.0
```

- [ ] **Step 2: Create `simulate/tests/__init__.py`**

Empty file (makes `tests` importable; matches sibling services).

- [ ] **Step 3: Write the failing test** in `simulate/tests/test_mapping.py`

```python
"""Tests for the YAML mapping loader."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from mapping import load_mapping, SimMapping, TableMapping


def _write(tmp_path, text):
    p = tmp_path / "mapping.yaml"
    p.write_text(text, encoding="utf-8")
    return str(p)


VALID = """
tables:
  - name: scwt_task
    file: SCWT_TASK.csv
    event_type: task_completed
    source: csnx.scwt_task
    timestamp_column: COMPLETE_DATE
    event_id_keys: [TASK_ID]
    row_filter: "STATUS == 'C'"
    fields:
      task_id: TASK_ID
      employee_code: EMPLOYEE_CODE
      complete_date: COMPLETE_DATE
"""


def test_load_valid_mapping(tmp_path):
    m = load_mapping(_write(tmp_path, VALID))
    assert isinstance(m, SimMapping)
    assert len(m.tables) == 1
    t = m.tables[0]
    assert isinstance(t, TableMapping)
    assert t.name == "scwt_task"
    assert t.file == "SCWT_TASK.csv"
    assert t.event_type == "task_completed"
    assert t.source == "csnx.scwt_task"
    assert t.timestamp_column == "COMPLETE_DATE"
    assert t.event_id_keys == ["TASK_ID"]
    assert t.row_filter == "STATUS == 'C'"
    assert t.fields == {"task_id": "TASK_ID", "employee_code": "EMPLOYEE_CODE", "complete_date": "COMPLETE_DATE"}


def test_row_filter_defaults_to_none(tmp_path):
    text = VALID.replace('    row_filter: "STATUS == \'C\'"\n', "")
    m = load_mapping(_write(tmp_path, text))
    assert m.tables[0].row_filter is None


def test_missing_tables_key_raises(tmp_path):
    with pytest.raises(ValueError, match="tables"):
        load_mapping(_write(tmp_path, "other: 1\n"))


def test_missing_required_field_raises(tmp_path):
    text = VALID.replace("    event_type: task_completed\n", "")
    with pytest.raises(ValueError, match="event_type"):
        load_mapping(_write(tmp_path, text))


def test_empty_event_id_keys_raises(tmp_path):
    text = VALID.replace("    event_id_keys: [TASK_ID]\n", "    event_id_keys: []\n")
    with pytest.raises(ValueError, match="event_id_keys"):
        load_mapping(_write(tmp_path, text))
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_mapping.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mapping'`.

- [ ] **Step 5: Implement `simulate/mapping.py`**

```python
"""Load and validate the simulator's YAML mapping config."""
from dataclasses import dataclass, field

import yaml

_REQUIRED = ("name", "file", "event_type", "source", "timestamp_column", "event_id_keys", "fields")


@dataclass
class TableMapping:
    name: str
    file: str
    event_type: str
    source: str
    timestamp_column: str
    event_id_keys: list[str]
    fields: dict[str, str]
    row_filter: str | None = None


@dataclass
class SimMapping:
    tables: list[TableMapping] = field(default_factory=list)


def _parse_table(raw: dict, idx: int) -> TableMapping:
    for key in _REQUIRED:
        if key not in raw or raw[key] in (None, "", [], {}):
            raise ValueError(f"tables[{idx}]: missing or empty required key '{key}'")
    if not isinstance(raw["event_id_keys"], list) or not raw["event_id_keys"]:
        raise ValueError(f"tables[{idx}]: 'event_id_keys' must be a non-empty list")
    if not isinstance(raw["fields"], dict):
        raise ValueError(f"tables[{idx}]: 'fields' must be a mapping")
    return TableMapping(
        name=str(raw["name"]),
        file=str(raw["file"]),
        event_type=str(raw["event_type"]),
        source=str(raw["source"]),
        timestamp_column=str(raw["timestamp_column"]),
        event_id_keys=[str(k) for k in raw["event_id_keys"]],
        fields={str(k): str(v) for k, v in raw["fields"].items()},
        row_filter=(str(raw["row_filter"]) if raw.get("row_filter") else None),
    )


def load_mapping(path: str) -> SimMapping:
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    tables = doc.get("tables")
    if not tables or not isinstance(tables, list):
        raise ValueError("mapping must contain a non-empty 'tables' list")
    return SimMapping(tables=[_parse_table(t, i) for i, t in enumerate(tables)])
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_mapping.py -v`
Expected: PASS (5 passed).

- [ ] **Step 7: Commit**

```bash
git add simulate/requirements.txt simulate/mapping.py simulate/tests/__init__.py simulate/tests/test_mapping.py
git commit -m "feat(simulate): mapping config loader + scaffold"
```

---

### Task 2: File readers (CSV + XLSX)

**Files:**
- Create: `simulate/readers.py`
- Test: `simulate/tests/test_readers.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `read_rows(path: str) -> list[dict]` — dispatches by extension (`.csv`, `.xlsx`/`.xls`). Every value is a `str` or `None` (empty/NaN → `None`). Raises `ValueError` for unsupported extensions.

- [ ] **Step 1: Write the failing test** in `simulate/tests/test_readers.py`

```python
"""Tests for CSV/XLSX readers — values come back as str or None."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import pandas as pd
from readers import read_rows


def test_read_csv(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("TASK_ID,EMPLOYEE_CODE,QTY\n1,DJF,5\n2,,\n", encoding="utf-8")
    rows = read_rows(str(p))
    assert rows == [
        {"TASK_ID": "1", "EMPLOYEE_CODE": "DJF", "QTY": "5"},
        {"TASK_ID": "2", "EMPLOYEE_CODE": None, "QTY": None},
    ]


def test_read_xlsx(tmp_path):
    p = tmp_path / "t.xlsx"
    pd.DataFrame({"TASK_ID": [1, 2], "EMPLOYEE_CODE": ["DJF", None]}).to_excel(p, index=False)
    rows = read_rows(str(p))
    assert rows[0]["TASK_ID"] == "1"
    assert rows[0]["EMPLOYEE_CODE"] == "DJF"
    assert rows[1]["EMPLOYEE_CODE"] is None


def test_unsupported_extension_raises(tmp_path):
    p = tmp_path / "t.parquet"
    p.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        read_rows(str(p))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_readers.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'readers'`.

- [ ] **Step 3: Implement `simulate/readers.py`**

```python
"""Read CSV/XLSX exports into lists of string-valued row dicts.

All values are read as strings (no type inference); coercion happens later in
the builder per the mapping. Empty cells / NaN become None.
"""
import os

import pandas as pd


def _df_to_rows(df: pd.DataFrame) -> list[dict]:
    df = df.astype(object).where(pd.notnull(df), None)
    rows: list[dict] = []
    for rec in df.to_dict(orient="records"):
        row = {}
        for k, v in rec.items():
            row[str(k)] = None if v is None else str(v)
        rows.append(row)
    return rows


def read_rows(path: str) -> list[dict]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    elif ext in (".xlsx", ".xls"):
        df = pd.read_excel(path, dtype=str)
    else:
        raise ValueError(f"Unsupported file extension '{ext}' for {path}")
    return _df_to_rows(df)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_readers.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add simulate/readers.py simulate/tests/test_readers.py
git commit -m "feat(simulate): CSV/XLSX readers"
```

---

### Task 3: Timestamp parsing + shift

**Files:**
- Create: `simulate/timeshift.py`
- Test: `simulate/tests/test_timeshift.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `parse_ts(value: str | None) -> datetime | None` — returns a tz-aware UTC `datetime`, or `None` if value is empty/unparseable.
  - `compute_shift(timestamps: list[datetime], now: datetime) -> timedelta` — `now - max(timestamps)`; raises `ValueError` on empty list.
  - `iso_z(dt: datetime) -> str` — formats a tz-aware datetime as UTC ISO8601 with `Z` (`%Y-%m-%dT%H:%M:%S.%fZ`).

- [ ] **Step 1: Write the failing test** in `simulate/tests/test_timeshift.py`

```python
"""Tests for timestamp parsing, global shift, and ISO formatting."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timedelta, timezone
import pytest
from timeshift import parse_ts, compute_shift, iso_z


def test_parse_ts_iso():
    dt = parse_ts("2026-04-11T13:24:55Z")
    assert dt == datetime(2026, 4, 11, 13, 24, 55, tzinfo=timezone.utc)


def test_parse_ts_date_only():
    dt = parse_ts("2026-04-11")
    assert dt == datetime(2026, 4, 11, 0, 0, 0, tzinfo=timezone.utc)


def test_parse_ts_none_and_garbage():
    assert parse_ts(None) is None
    assert parse_ts("") is None
    assert parse_ts("not-a-date") is None


def test_compute_shift():
    a = datetime(2026, 1, 1, tzinfo=timezone.utc)
    b = datetime(2026, 1, 3, tzinfo=timezone.utc)
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    delta = compute_shift([a, b], now)
    assert delta == now - b           # anchored to the latest timestamp


def test_compute_shift_empty_raises():
    with pytest.raises(ValueError):
        compute_shift([], datetime(2026, 6, 27, tzinfo=timezone.utc))


def test_iso_z():
    dt = datetime(2026, 4, 11, 13, 24, 55, tzinfo=timezone.utc)
    assert iso_z(dt) == "2026-04-11T13:24:55.000000Z"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_timeshift.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'timeshift'`.

- [ ] **Step 3: Implement `simulate/timeshift.py`**

```python
"""Timestamp parsing, global shift computation, and ISO8601-Z formatting."""
from datetime import datetime, timedelta, timezone

import pandas as pd


def parse_ts(value: str | None) -> datetime | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        ts = pd.to_datetime(value, utc=True)
    except (ValueError, TypeError, pd.errors.ParserError):
        return None
    if ts is None or pd.isna(ts):
        return None
    return ts.to_pydatetime()


def compute_shift(timestamps: list[datetime], now: datetime) -> timedelta:
    if not timestamps:
        raise ValueError("compute_shift requires at least one timestamp")
    return now - max(timestamps)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_timeshift.py -v`
Expected: PASS (6 passed).

- [ ] **Step 5: Commit**

```bash
git add simulate/timeshift.py simulate/tests/test_timeshift.py
git commit -m "feat(simulate): timestamp parse, shift, ISO formatting"
```

---

### Task 4: Event builder (pure row → event)

**Files:**
- Create: `simulate/builder.py`
- Test: `simulate/tests/test_builder.py`

**Interfaces:**
- Consumes: `TableMapping` (Task 1), `parse_ts` (Task 3).
- Produces:
  - `SIM_NAMESPACE: uuid.UUID` constant.
  - `make_event_id(event_type: str, key_values: list[str]) -> str`.
  - `passes_filter(expr: str | None, row: dict) -> bool` — `True` when `expr` is None; else evaluates `expr` against the row (restricted eval, no builtins). Unparseable/erroring expr → `False`.
  - `build_event(row: dict, tm: TableMapping) -> dict | None` — returns `{"event_type", "event_id", "timestamp" (datetime), "source", "data" (dict)}`, or `None` when the row is filtered out or its timestamp column is missing/unparseable.

- [ ] **Step 1: Write the failing test** in `simulate/tests/test_builder.py`

```python
"""Tests for the pure row->event builder."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone
from mapping import TableMapping
from builder import make_event_id, passes_filter, build_event


TM = TableMapping(
    name="scwt_task", file="SCWT_TASK.csv", event_type="task_completed",
    source="csnx.scwt_task", timestamp_column="COMPLETE_DATE",
    event_id_keys=["TASK_ID"],
    fields={"task_id": "TASK_ID", "employee_code": "EMPLOYEE_CODE", "complete_date": "COMPLETE_DATE"},
    row_filter=None,
)


def test_make_event_id_is_deterministic():
    a = make_event_id("task_completed", ["110"])
    b = make_event_id("task_completed", ["110"])
    c = make_event_id("task_completed", ["111"])
    assert a == b
    assert a != c
    assert len(a) == 36   # uuid string


def test_passes_filter_none_is_true():
    assert passes_filter(None, {"STATUS": "C"}) is True


def test_passes_filter_expression():
    assert passes_filter("STATUS == 'C'", {"STATUS": "C"}) is True
    assert passes_filter("STATUS == 'C'", {"STATUS": "X"}) is False


def test_passes_filter_bad_expr_is_false():
    assert passes_filter("STATUS ==", {"STATUS": "C"}) is False
    assert passes_filter("MISSING == 'C'", {"STATUS": "C"}) is False


def test_build_event_maps_fields_and_envelope():
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "2026-04-11"}
    ev = build_event(row, TM)
    assert ev["event_type"] == "task_completed"
    assert ev["source"] == "csnx.scwt_task"
    assert ev["timestamp"] == datetime(2026, 4, 11, tzinfo=timezone.utc)
    assert ev["data"] == {"task_id": "110", "employee_code": "DJF", "complete_date": "2026-04-11"}
    assert ev["event_id"] == make_event_id("task_completed", ["110"])


def test_build_event_filtered_out_returns_none():
    tm = TableMapping(**{**TM.__dict__, "row_filter": "EMPLOYEE_CODE == 'XXX'"})
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "2026-04-11"}
    assert build_event(row, tm) is None


def test_build_event_unparseable_timestamp_returns_none():
    row = {"TASK_ID": "110", "EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "nope"}
    assert build_event(row, TM) is None


def test_build_event_missing_id_key_uses_empty_string():
    row = {"EMPLOYEE_CODE": "DJF", "COMPLETE_DATE": "2026-04-11"}  # no TASK_ID
    ev = build_event(row, TM)
    assert ev["event_id"] == make_event_id("task_completed", [""])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_builder.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'builder'`.

- [ ] **Step 3: Implement `simulate/builder.py`**

```python
"""Pure transform: a raw export row + its TableMapping -> a business event.

No I/O. The returned event carries a tz-aware datetime in 'timestamp'; it is
serialized to an ISO string by the emitter at publish time.
"""
import uuid

from mapping import TableMapping
from timeshift import parse_ts

SIM_NAMESPACE = uuid.UUID("a3f1c2d4-5e6f-7081-9234-56789abcdef0")


def make_event_id(event_type: str, key_values: list[str]) -> str:
    name = event_type + "|" + "|".join(key_values)
    return str(uuid.uuid5(SIM_NAMESPACE, name))


def passes_filter(expr: str | None, row: dict) -> bool:
    if expr is None:
        return True
    try:
        return bool(eval(expr, {"__builtins__": {}}, dict(row)))  # noqa: S307 - dev tool, restricted globals
    except Exception:
        return False


def build_event(row: dict, tm: TableMapping) -> dict | None:
    if not passes_filter(tm.row_filter, row):
        return None
    ts = parse_ts(row.get(tm.timestamp_column))
    if ts is None:
        return None
    key_values = [str(row.get(k, "")) if row.get(k) is not None else "" for k in tm.event_id_keys]
    data = {field_name: row.get(col) for field_name, col in tm.fields.items()}
    return {
        "event_type": tm.event_type,
        "event_id": make_event_id(tm.event_type, key_values),
        "timestamp": ts,
        "source": tm.source,
        "data": data,
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_builder.py -v`
Expected: PASS (8 passed).

- [ ] **Step 5: Commit**

```bash
git add simulate/builder.py simulate/tests/test_builder.py
git commit -m "feat(simulate): pure row->event builder"
```

---

### Task 5: Pacer (ordering + delays)

**Files:**
- Create: `simulate/pacer.py`
- Test: `simulate/tests/test_pacer.py`

**Interfaces:**
- Consumes: events with a `"timestamp"` datetime key (Task 4).
- Produces:
  - `order_events(events: list[dict]) -> list[dict]` — stable sort ascending by `timestamp`.
  - `compute_delays(events: list[dict], mode: str, speed: float) -> list[float]` — per-event seconds to sleep *before* emitting. Element 0 is always `0.0`. `mode="bulk"` → all `0.0`. `mode="paced"` → `(t[i] - t[i-1]).total_seconds() / speed`, clamped to `>= 0`. Assumes input already ordered. Raises `ValueError` on unknown mode or `speed <= 0`.

- [ ] **Step 1: Write the failing test** in `simulate/tests/test_pacer.py`

```python
"""Tests for event ordering and pacing delays."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone
import pytest
from pacer import order_events, compute_delays


def _ev(sec):
    return {"timestamp": datetime(2026, 1, 1, 0, 0, sec, tzinfo=timezone.utc)}


def test_order_events_sorts_ascending():
    evs = [_ev(30), _ev(10), _ev(20)]
    out = order_events(evs)
    assert [e["timestamp"].second for e in out] == [10, 20, 30]


def test_bulk_delays_all_zero():
    evs = order_events([_ev(0), _ev(10), _ev(40)])
    assert compute_delays(evs, "bulk", 1.0) == [0.0, 0.0, 0.0]


def test_paced_delays_are_gaps():
    evs = order_events([_ev(0), _ev(10), _ev(40)])
    assert compute_delays(evs, "paced", 1.0) == [0.0, 10.0, 30.0]


def test_paced_delays_scaled_by_speed():
    evs = order_events([_ev(0), _ev(10), _ev(40)])
    assert compute_delays(evs, "paced", 10.0) == [0.0, 1.0, 3.0]


def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        compute_delays([_ev(0)], "warp", 1.0)


def test_bad_speed_raises():
    with pytest.raises(ValueError):
        compute_delays([_ev(0)], "paced", 0.0)


def test_empty_events_returns_empty():
    assert compute_delays([], "bulk", 1.0) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_pacer.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'pacer'`.

- [ ] **Step 3: Implement `simulate/pacer.py`**

```python
"""Order events by timestamp and compute per-event pacing delays.

Pure: returns the delay schedule; main.py does the actual sleeping.
"""

VALID_MODES = ("bulk", "paced")


def order_events(events: list[dict]) -> list[dict]:
    return sorted(events, key=lambda e: e["timestamp"])


def compute_delays(events: list[dict], mode: str, speed: float) -> list[float]:
    if mode not in VALID_MODES:
        raise ValueError(f"unknown mode '{mode}' (expected one of {VALID_MODES})")
    if speed <= 0:
        raise ValueError("speed must be > 0")
    if not events:
        return []
    if mode == "bulk":
        return [0.0] * len(events)
    delays = [0.0]
    for prev, cur in zip(events, events[1:]):
        gap = (cur["timestamp"] - prev["timestamp"]).total_seconds() / speed
        delays.append(gap if gap > 0 else 0.0)
    return delays
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_pacer.py -v`
Expected: PASS (7 passed).

- [ ] **Step 5: Commit**

```bash
git add simulate/pacer.py simulate/tests/test_pacer.py
git commit -m "feat(simulate): event ordering + pacing delays"
```

---

### Task 6: Emitter (serialize + Redis XADD)

**Files:**
- Create: `simulate/emitter.py`
- Test: `simulate/tests/test_emitter.py`

**Interfaces:**
- Consumes: events with datetime `"timestamp"` (Task 4); `iso_z` (Task 3).
- Produces:
  - `serialize_event(event: dict) -> dict` — returns a JSON-safe copy where `timestamp` is the `iso_z` string; other keys unchanged.
  - `class Emitter`:
    - `__init__(self, client, stream: str, dry_run: bool = False)` — `client` is any object with `xadd(stream, fields)`.
    - `emit(self, event: dict) -> None` — serialize, `json.dumps`, `client.xadd(stream, {"data": payload})` unless `dry_run`. Increments `self.count`.
    - `count: int` attribute tracking emitted (or would-be-emitted) events.

- [ ] **Step 1: Write the failing test** in `simulate/tests/test_emitter.py`

```python
"""Tests for event serialization and the Redis emitter (fake client)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from datetime import datetime, timezone
from emitter import serialize_event, Emitter


class FakeRedis:
    def __init__(self):
        self.adds = []

    def xadd(self, stream, fields):
        self.adds.append((stream, fields))
        return b"1-1"


def _event():
    return {
        "event_type": "task_completed",
        "event_id": "abc",
        "timestamp": datetime(2026, 4, 11, 13, 24, 55, tzinfo=timezone.utc),
        "source": "csnx.scwt_task",
        "data": {"task_id": "110"},
    }


def test_serialize_event_stringifies_timestamp():
    out = serialize_event(_event())
    assert out["timestamp"] == "2026-04-11T13:24:55.000000Z"
    assert out["event_id"] == "abc"
    assert out["data"] == {"task_id": "110"}


def test_emit_writes_data_json_to_stream():
    fake = FakeRedis()
    em = Emitter(fake, "ct.events")
    em.emit(_event())
    assert em.count == 1
    assert len(fake.adds) == 1
    stream, fields = fake.adds[0]
    assert stream == "ct.events"
    payload = json.loads(fields["data"])
    assert payload["event_type"] == "task_completed"
    assert payload["timestamp"] == "2026-04-11T13:24:55.000000Z"


def test_dry_run_does_not_write_but_counts():
    fake = FakeRedis()
    em = Emitter(fake, "ct.events", dry_run=True)
    em.emit(_event())
    assert em.count == 1
    assert fake.adds == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_emitter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'emitter'`.

- [ ] **Step 3: Implement `simulate/emitter.py`**

```python
"""Serialize events and publish them to a Redis stream as `data=<json>`.

Matches ct_csnx/service.py: XADD <stream> * data <json-string>.
"""
import json

from timeshift import iso_z


def serialize_event(event: dict) -> dict:
    out = dict(event)
    out["timestamp"] = iso_z(event["timestamp"])
    return out


class Emitter:
    def __init__(self, client, stream: str, dry_run: bool = False):
        self._client = client
        self._stream = stream
        self._dry_run = dry_run
        self.count = 0

    def emit(self, event: dict) -> None:
        payload = json.dumps(serialize_event(event))
        if not self._dry_run:
            self._client.xadd(self._stream, {"data": payload})
        self.count += 1
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_emitter.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add simulate/emitter.py simulate/tests/test_emitter.py
git commit -m "feat(simulate): event serialize + Redis emitter"
```

---

### Task 7: CLI orchestrator + example config + README

**Files:**
- Create: `simulate/main.py`
- Create: `simulate/config/mapping.example.yaml`
- Create: `simulate/README.md`
- Test: `simulate/tests/test_main.py`

**Interfaces:**
- Consumes: `load_mapping` (T1), `read_rows` (T2), `compute_shift` (T3), `build_event` (T4), `order_events`/`compute_delays` (T5), `Emitter` (T6).
- Produces:
  - `build_all_events(mapping: SimMapping, exports_dir: str, limit: int | None = None) -> list[dict]` — read each table's file, build events, skip `None`, return the combined list (unordered). Missing files log a warning and are skipped.
  - `run(args, redis_client, now) -> int` — orchestrates ordering, optional shift, delay computation, emit (sleeping per delay unless `dry_run`); returns emitted count. `now` and `redis_client` are injected for testability.
  - `main()` — argparse + wiring; the script entry point.

- [ ] **Step 1: Write the failing test** in `simulate/tests/test_main.py`

```python
"""Tests for the CLI orchestrator (no real Redis; injected fake + fixed now)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from datetime import datetime, timezone
from types import SimpleNamespace

from main import build_all_events, run
from mapping import SimMapping, TableMapping


class FakeRedis:
    def __init__(self):
        self.adds = []

    def xadd(self, stream, fields):
        self.adds.append((stream, fields))
        return b"1-1"


def _mapping():
    return SimMapping(tables=[TableMapping(
        name="scwt_task", file="SCWT_TASK.csv", event_type="task_completed",
        source="csnx.scwt_task", timestamp_column="COMPLETE_DATE",
        event_id_keys=["TASK_ID"],
        fields={"task_id": "TASK_ID", "complete_date": "COMPLETE_DATE"},
        row_filter=None,
    )])


def _write_csv(d):
    p = os.path.join(d, "SCWT_TASK.csv")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("TASK_ID,COMPLETE_DATE\n1,2026-01-02\n2,2026-01-01\n")
    return p


def test_build_all_events_reads_and_builds(tmp_path):
    _write_csv(str(tmp_path))
    events = build_all_events(_mapping(), str(tmp_path))
    assert len(events) == 2
    assert {e["data"]["task_id"] for e in events} == {"1", "2"}


def test_build_all_events_missing_file_skipped(tmp_path):
    events = build_all_events(_mapping(), str(tmp_path))   # no file written
    assert events == []


def test_build_all_events_limit(tmp_path):
    _write_csv(str(tmp_path))
    events = build_all_events(_mapping(), str(tmp_path), limit=1)
    assert len(events) == 1


def test_run_bulk_emits_in_timestamp_order(tmp_path, monkeypatch):
    _write_csv(str(tmp_path))
    fake = FakeRedis()
    monkeypatch.setattr("main.load_mapping", lambda _p: _mapping())
    args = SimpleNamespace(
        mapping="ignored", exports=str(tmp_path), mode="bulk", speed=1.0,
        shift_to_now=False, stream="ct.events", limit=None, dry_run=False,
    )
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    count = run(args, fake, now)
    assert count == 2
    # earliest timestamp (task 2 @ 2026-01-01) emitted first
    first = json.loads(fake.adds[0][1]["data"])
    assert first["data"]["task_id"] == "2"


def test_run_shift_to_now_moves_latest_to_now(tmp_path, monkeypatch):
    _write_csv(str(tmp_path))
    fake = FakeRedis()
    monkeypatch.setattr("main.load_mapping", lambda _p: _mapping())
    args = SimpleNamespace(
        mapping="ignored", exports=str(tmp_path), mode="bulk", speed=1.0,
        shift_to_now=True, stream="ct.events", limit=None, dry_run=False,
    )
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    run(args, fake, now)
    # latest source row (task 1 @ 2026-01-02) should now be exactly `now`
    stamps = sorted(json.loads(a[1]["data"])["timestamp"] for a in fake.adds)
    assert stamps[-1] == "2026-06-27T00:00:00.000000Z"


def test_run_dry_run_emits_nothing(tmp_path, monkeypatch):
    _write_csv(str(tmp_path))
    fake = FakeRedis()
    monkeypatch.setattr("main.load_mapping", lambda _p: _mapping())
    args = SimpleNamespace(
        mapping="ignored", exports=str(tmp_path), mode="bulk", speed=1.0,
        shift_to_now=False, stream="ct.events", limit=None, dry_run=True,
    )
    now = datetime(2026, 6, 27, tzinfo=timezone.utc)
    count = run(args, fake, now)
    assert count == 2
    assert fake.adds == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd simulate && python -m pytest tests/test_main.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'main'`.

- [ ] **Step 3: Implement `simulate/main.py`**

```python
"""CLI orchestrator: replay WMS table exports as business events to Redis.

Run from the simulate/ directory:
    python main.py --mapping config/mapping.yaml --exports ./data
"""
import argparse
import logging
import os
import time
from datetime import datetime, timezone

import redis

from builder import build_event
from emitter import Emitter
from mapping import SimMapping, load_mapping
from pacer import compute_delays, order_events
from readers import read_rows
from timeshift import compute_shift

logger = logging.getLogger(__name__)


def build_all_events(mapping: SimMapping, exports_dir: str, limit: int | None = None) -> list[dict]:
    events: list[dict] = []
    for tm in mapping.tables:
        path = os.path.join(exports_dir, tm.file)
        if not os.path.exists(path):
            logger.warning("[%s] export file not found, skipping: %s", tm.name, path)
            continue
        rows = read_rows(path)
        built = 0
        for row in rows:
            ev = build_event(row, tm)
            if ev is not None:
                events.append(ev)
                built += 1
                if limit is not None and len(events) >= limit:
                    logger.info("[%s] reached limit %d", tm.name, limit)
                    return events
        logger.info("[%s] %d rows read, %d events built", tm.name, len(rows), built)
    return events


def run(args, redis_client, now: datetime) -> int:
    mapping = load_mapping(args.mapping)
    events = build_all_events(mapping, args.exports, args.limit)
    if not events:
        logger.warning("No events built; nothing to emit.")
        return 0

    events = order_events(events)

    if args.shift_to_now:
        delta = compute_shift([e["timestamp"] for e in events], now)
        for e in events:
            e["timestamp"] = e["timestamp"] + delta
        logger.info("Shift-to-now applied: delta=%s", delta)

    delays = compute_delays(events, args.mode, args.speed)
    emitter = Emitter(redis_client, args.stream, dry_run=args.dry_run)

    lo = events[0]["timestamp"]
    hi = events[-1]["timestamp"]
    logger.info("Emitting %d events (mode=%s speed=%s) range %s .. %s%s",
                len(events), args.mode, args.speed, lo, hi,
                " [DRY RUN]" if args.dry_run else "")

    for delay, event in zip(delays, events):
        if delay > 0 and not args.dry_run:
            time.sleep(delay)
        emitter.emit(event)

    logger.info("Done. Emitted %d events to %s.", emitter.count, args.stream)
    return emitter.count


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s")
    parser = argparse.ArgumentParser(description="Replay WMS table exports as business events to Redis.")
    parser.add_argument("--mapping", required=True, help="Path to mapping YAML")
    parser.add_argument("--exports", default=".", help="Directory containing export files")
    parser.add_argument("--mode", choices=["bulk", "paced"], default="bulk")
    parser.add_argument("--speed", type=float, default=1.0, help="Acceleration factor in paced mode")
    parser.add_argument("--shift-to-now", action="store_true", dest="shift_to_now",
                        help="Shift timestamps so the latest event lands at ~now")
    parser.add_argument("--redis", default="redis://localhost:6379", help="Redis URL")
    parser.add_argument("--stream", default="ct.events", help="Target stream")
    parser.add_argument("--limit", type=int, default=None, help="Cap total events")
    parser.add_argument("--dry-run", action="store_true", dest="dry_run",
                        help="Build and count only; do not write to Redis")
    args = parser.parse_args()

    client = redis.from_url(args.redis, decode_responses=True)
    now = datetime.now(timezone.utc)
    run(args, client, now)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd simulate && python -m pytest tests/test_main.py -v`
Expected: PASS (6 passed).

- [ ] **Step 5: Create `simulate/config/mapping.example.yaml`**

```yaml
# Event Simulator mapping config.
#
# Each entry under `tables` declares how rows in one WMS export file become
# business events on the Redis `ct.events` stream.
#
# IMPORTANT: the keys under `fields` (left side) become the event `data` keys.
# For them to land in TYPED ClickHouse columns, they must match the field names
# configured for that event type in ct-api. Unmatched keys still survive inside
# the raw `data` JSON blob, just without their own column.
#
# Exports are point-in-time snapshots (state, not transitions). Production CDC
# `trigger_from/to` transitions are NOT reproducible here; use `row_filter` to
# emit only rows already in the intended terminal state.
#
# Fill in the real column names once you have the customer export. The values
# below are placeholders based on the monitored tables in CLAUDE.md.

tables:
  - name: scwt_task
    file: SCWT_TASK.csv                 # file within --exports dir (.csv or .xlsx)
    event_type: task_completed          # must exist as an event type in ct-api
    source: csnx.scwt_task              # 'source' field on each event
    timestamp_column: COMPLETE_DATE     # source column used as the event timestamp
    event_id_keys: [TASK_ID]            # columns forming the deterministic event_id
    row_filter: "STATUS == 'C'"         # optional; omit to emit every row
    fields:
      task_id: TASK_ID
      employee_code: EMPLOYEE_CODE
      complete_date: COMPLETE_DATE

  - name: scwt_item_movement
    file: SCWT_ITEM_MOVEMENT.csv
    event_type: item_moved
    source: csnx.scwt_item_movement
    timestamp_column: MOVE_DATE
    event_id_keys: [MOVEMENT_ID]
    fields:
      movement_id: MOVEMENT_ID
      item_code: ITEM_CODE
      quantity: QTY
      move_date: MOVE_DATE
```

- [ ] **Step 6: Create `simulate/README.md`**

```markdown
# Event Simulator

Replays raw WMS table exports (CSV/XLSX) as business events onto the Redis
`ct.events` stream, to test ClickHouse inserts and metric/alert calculations.
See `docs/superpowers/specs/2026-06-27-event-simulator-design.md` for the design.

## Install

```bash
cd simulate
python -m venv .venv && .venv/Scripts/activate   # Windows; use bin/activate on *nix
pip install -r requirements.txt
```

## Use

1. Copy `config/mapping.example.yaml` to `config/mapping.yaml` and edit it to
   match your export's real column names. The `fields` keys should match the
   event type's configured fields in ct-api so they land in typed ClickHouse
   columns.
2. Put the export files in a directory (e.g. `./data/SCWT_TASK.csv`).
3. Run (needs the compose stack up: `redis`, `clickhouse`, `ct-api`,
   `ct-router`, `ct-writer`):

```bash
# Bulk load, keeping the original timestamps:
python main.py --mapping config/mapping.yaml --exports ./data

# Shift so the newest event ≈ now (lights up last-hour/day metric windows):
python main.py --mapping config/mapping.yaml --exports ./data --shift-to-now

# Paced replay at 10× real time (watch alerts fire live):
python main.py --mapping config/mapping.yaml --exports ./data --mode paced --speed 10

# Preview without writing to Redis:
python main.py --mapping config/mapping.yaml --exports ./data --dry-run
```

Re-running the same export is safe: event ids are deterministic, so ClickHouse
(`ReplacingMergeTree`) dedups rather than duplicating.

## Test

```bash
cd simulate && python -m pytest -v
```
```

- [ ] **Step 7: Run the full suite**

Run: `cd simulate && python -m pytest -v`
Expected: PASS (all tests across the 7 test files).

- [ ] **Step 8: Commit**

```bash
git add simulate/main.py simulate/config/mapping.example.yaml simulate/README.md simulate/tests/test_main.py
git commit -m "feat(simulate): CLI orchestrator, example config, README"
```

---

### Task 8: Integration smoke test (manual)

**Files:** none (manual verification against the running stack).

**Interfaces:** Consumes the whole simulator + the compose pipeline.

- [ ] **Step 1: Bring up the pipeline**

Run: `docker compose up -d redis clickhouse ct-api ct-router ct-writer`
Expected: all containers healthy (`docker compose ps`).

- [ ] **Step 2: Ensure the event type exists in ct-api**

The `task_completed` event type (with fields matching your mapping's `fields`
keys) must exist via the Config UI/API, so `ct-writer` creates
`ct_events.task_completed_raw`. Confirm:
Run: `curl -s http://localhost:8001/api/v1/event-types`
Expected: JSON including your event type and its fields.

- [ ] **Step 3: Create a tiny sample export**

Create `simulate/data/SCWT_TASK.csv`:

```text
TASK_ID,EMPLOYEE_CODE,COMPLETE_DATE,STATUS
1001,DJF,2026-06-26,C
1002,ABC,2026-06-27,C
1003,XYZ,2026-06-27,P
```

(With the example `row_filter: "STATUS == 'C'"`, row 1003 is skipped → 2 events.)

- [ ] **Step 4: Dry-run first**

Run: `cd simulate && python main.py --mapping config/mapping.example.yaml --exports ./data --dry-run`
Expected: log shows "2 events built" and "Emitted 2 events" with no Redis writes.

- [ ] **Step 5: Real run with shift-to-now**

Run: `cd simulate && python main.py --mapping config/mapping.example.yaml --exports ./data --shift-to-now`
Expected: "Emitted 2 events to ct.events."

- [ ] **Step 6: Verify Redis received them**

Run: `docker compose exec redis redis-cli XLEN ct.events`
Expected: count increased by 2.

- [ ] **Step 7: Verify ClickHouse rows**

Run: `docker compose exec clickhouse clickhouse client -q "SELECT count() FROM ct_events.task_completed_raw"`
Expected: 2 rows (wait a few seconds for `ct-writer`'s flush interval).

- [ ] **Step 8: Verify dedup on re-run**

Run the Step 5 command again, then re-run Step 7's query.
Expected: still 2 rows after merge (deterministic event_id + ReplacingMergeTree) — confirms safe re-run. (Run `OPTIMIZE TABLE ct_events.task_completed_raw FINAL` if you want to force the merge immediately.)

- [ ] **Step 9: Commit the sample data (optional)**

```bash
git add simulate/data/SCWT_TASK.csv
git commit -m "test(simulate): sample export for smoke test"
```

---

## Self-Review

**Spec coverage:**
- Standalone host CLI in `simulate/` → Tasks 1–7. ✓
- CSV + XLSX readers → Task 2. ✓
- Simulator-owned YAML mapping (table→event_type, columns→fields, row_filter, event_id keys, timestamp column) → Tasks 1, 7 (example). ✓
- Emit to `ct.events` in the exact `data=<json>` shape → Task 6, constraint. ✓
- Source-column timestamps + optional shift-to-now → Tasks 3, 7. ✓
- Bulk + paced (speed) emission → Tasks 5, 7. ✓
- Deterministic event_id for dedup → Task 4, smoke Step 8. ✓
- Global time ordering across tables → Tasks 5, 7. ✓
- Field-alignment note + snapshot/trigger limitation → example config (Task 7), README. ✓
- Replay-only (no synthetic) → nothing builds synthetic generation. ✓
- Unit tests per module + integration smoke → Tasks 1–7 (unit), Task 8 (smoke). ✓
- CLI flags (`--mapping/--exports/--mode/--speed/--shift-to-now/--redis/--stream/--limit/--dry-run`) → Task 7. ✓

**Placeholder scan:** No TBD/TODO; every code step has full code. The `mapping.example.yaml` column names are intentionally illustrative (the spec says the user fills real names on export arrival) and that's documented in-file.

**Type consistency:** `TableMapping`/`SimMapping` (T1) used consistently in T4/T7. `build_event` returns event dict with datetime `timestamp` (T4) consumed by `order_events`/`compute_delays` (T5), `serialize_event`/`Emitter.emit` (T6), and `run` (T7). `iso_z`/`compute_shift`/`parse_ts` (T3) signatures match call sites. `Emitter(client, stream, dry_run)` matches T6 tests and T7 wiring. CLI `dest` names (`shift_to_now`, `dry_run`) match the `args` attributes used in `run`.

**Deviation from spec:** entry point is `python main.py` (run from `simulate/`) rather than `python -m simulate`, to match the flat-script convention of sibling services. Documented in Global Constraints + README.
