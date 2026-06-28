# Metrics Serving Layer + First Live KPI Card — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A KPI card in `ct_ui` displays a real, live number computed query-time from ClickHouse `_raw`, defined by a user-editable metric formula over accumulators, served by a new `ct-api` `/values` endpoint.

**Architecture:** A new `GET /api/v1/values?metric=&window=&bucket=` endpoint in `ct-api` loads the `Metric` (formula) + referenced `Accumulator` definitions from Cloud SQL, compiles each accumulator to a `SELECT … FROM <slug>_raw FINAL` query, runs them against ClickHouse (current window, previous window, and a bucketed series), evaluates the formula, and returns `{value, delta, spark[]}`. The UI binds one KPI card to a metric and renders the live result; all other cards are untouched.

**Tech Stack:** Python 3.12, FastAPI, async SQLAlchemy (Cloud SQL), `clickhouse-connect` (sync, run via `asyncio.to_thread`), pytest/pytest-asyncio; React 19 + TypeScript + TanStack Query + Vitest.

## Global Constraints

- Python 3.12 modern type hints (`str | None`, not `Optional[str]`); Pydantic v2.
- **No shared code across services** — `ct-api` gets its own `slug()` copy (the router and writer each have their own). The slug rule is exactly: `re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")`.
- **Query-time only this slice** — no new ClickHouse tables, MVs, or `_agg` objects.
- Always read `_raw` with `FINAL` (RMT dedup on `event_id` is eventual).
- ClickHouse field column name = `slug(field_name)`; raw table name = `slug(event_type) + "_raw"`; ClickHouse database = `ct_events`.
- **Formula safety:** parse with `ast` in eval mode and walk a node whitelist; never `eval()` a raw string.
- ClickHouse client is synchronous; the endpoint must call it via `asyncio.to_thread` so the async event loop is not blocked.
- ClickHouse connection in compose is **hardcoded** to the local `clickhouse` service (not `${...}`), matching `ct-writer`, so `.env` cloud values cannot override it.
- HTTP status contract: unknown metric → 404; unparseable/invalid `window`/`bucket` → 422; formula references a non-existent accumulator → 500; ClickHouse unreachable → 503.
- KPI response→`KpiData` mapping: `good` defaults to `'up'` (no per-metric direction this slice); `foot` ← metric `display_name`; null `delta` → `0`; null spark points → `0`.

---

### Task 1: Window math (`app/metrics/window.py`)

Pure duration/window/series-shaping helpers. No I/O.

**Files:**
- Create: `ct_api/app/metrics/__init__.py` (empty)
- Create: `ct_api/app/metrics/window.py`
- Test: `ct_api/tests/test_metric_window.py`

**Interfaces:**
- Produces:
  - `parse_duration(s: str) -> datetime.timedelta` — raises `WindowError` on bad input
  - `bucket_count(window: timedelta, bucket: timedelta) -> int` — raises `WindowError` unless `window` is a positive integer multiple of `bucket`
  - `window_bounds(now: datetime, window: timedelta) -> tuple[datetime, datetime, datetime]` — returns `(prev_start, cur_start, now)` where `cur_start = now - window`, `prev_start = now - 2*window`
  - `to_spark(rows: list[tuple], n: int) -> list[float]` — value column (index 1) of each row coerced to float (None→0.0); left-padded with 0.0 / truncated to the most recent `n`
  - `pct_change(cur: float | None, prev: float | None) -> float | None`
  - `first_scalar(rows: list[tuple], default: float = 0.0) -> float` — `rows[0][0]` as float, or `default` when empty/None
  - `class WindowError(ValueError)`

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_metric_window.py
from datetime import datetime, timedelta, timezone
import pytest
from app.metrics.window import (
    parse_duration, bucket_count, window_bounds, to_spark, pct_change,
    first_scalar, WindowError,
)


def test_parse_duration_units():
    assert parse_duration("30s") == timedelta(seconds=30)
    assert parse_duration("15m") == timedelta(minutes=15)
    assert parse_duration("24h") == timedelta(hours=24)
    assert parse_duration("7d") == timedelta(days=7)
    assert parse_duration("2w") == timedelta(weeks=2)


@pytest.mark.parametrize("bad", ["", "h", "10", "10x", "-5h", "1.5h", "h10"])
def test_parse_duration_rejects_bad(bad):
    with pytest.raises(WindowError):
        parse_duration(bad)


def test_bucket_count_exact_multiple():
    assert bucket_count(timedelta(hours=24), timedelta(hours=1)) == 24
    assert bucket_count(timedelta(days=7), timedelta(days=1)) == 7


def test_bucket_count_rejects_non_multiple_or_zero():
    with pytest.raises(WindowError):
        bucket_count(timedelta(hours=24), timedelta(hours=5))
    with pytest.raises(WindowError):
        bucket_count(timedelta(hours=1), timedelta(0))


def test_window_bounds():
    now = datetime(2026, 6, 28, 12, 0, tzinfo=timezone.utc)
    prev_start, cur_start, end = window_bounds(now, timedelta(hours=24))
    assert end == now
    assert cur_start == now - timedelta(hours=24)
    assert prev_start == now - timedelta(hours=48)


def test_to_spark_pads_and_truncates():
    # value is the 2nd column; None -> 0.0
    rows = [("b1", 5), ("b2", None), ("b3", 7)]
    assert to_spark(rows, 5) == [0.0, 0.0, 5.0, 0.0, 7.0]
    assert to_spark(rows, 2) == [0.0, 7.0]


def test_pct_change():
    assert pct_change(110, 100) == 10.0
    assert pct_change(90, 100) == -10.0
    assert pct_change(100, 0) is None
    assert pct_change(100, None) is None
    assert pct_change(None, 100) is None


def test_first_scalar():
    assert first_scalar([(42,)]) == 42.0
    assert first_scalar([]) == 0.0
    assert first_scalar([(None,)], default=3.0) == 3.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_metric_window.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.metrics'`

- [ ] **Step 3: Create the package and implement**

```python
# ct_api/app/metrics/__init__.py
```
(empty file)

```python
# ct_api/app/metrics/window.py
"""Pure duration parsing and window/series-shaping helpers. No I/O."""

import re
from datetime import datetime, timedelta

_DURATION_RE = re.compile(r"^(\d+)([smhdw])$")
_UNIT = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


class WindowError(ValueError):
    """Raised for unparseable or inconsistent window/bucket inputs."""


def parse_duration(s: str) -> timedelta:
    m = _DURATION_RE.match(s or "")
    if not m:
        raise WindowError(f"invalid duration: {s!r}")
    qty, unit = int(m.group(1)), m.group(2)
    return timedelta(**{_UNIT[unit]: qty})


def bucket_count(window: timedelta, bucket: timedelta) -> int:
    w, b = window.total_seconds(), bucket.total_seconds()
    if b <= 0:
        raise WindowError("bucket must be positive")
    if w <= 0 or w % b != 0:
        raise WindowError("window must be a positive integer multiple of bucket")
    return int(w // b)


def window_bounds(now: datetime, window: timedelta) -> tuple[datetime, datetime, datetime]:
    cur_start = now - window
    prev_start = now - 2 * window
    return prev_start, cur_start, now


def to_spark(rows: list[tuple], n: int) -> list[float]:
    vals = [float(r[1]) if len(r) > 1 and r[1] is not None else 0.0 for r in rows]
    if len(vals) >= n:
        return vals[-n:]
    return [0.0] * (n - len(vals)) + vals


def pct_change(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or prev == 0:
        return None
    return round((cur - prev) / prev * 100, 1)


def first_scalar(rows: list[tuple], default: float = 0.0) -> float:
    if rows and rows[0] and rows[0][0] is not None:
        return float(rows[0][0])
    return default
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_metric_window.py -v`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/metrics/__init__.py ct_api/app/metrics/window.py ct_api/tests/test_metric_window.py
git commit -m "feat(ct-api): window/duration math for metric evaluation"
```

---

### Task 2: Safe formula parser/evaluator (`app/metrics/formula.py`)

**Files:**
- Create: `ct_api/app/metrics/formula.py`
- Test: `ct_api/tests/test_metric_formula.py`

**Interfaces:**
- Produces:
  - `referenced_accumulator_ids(formula: str) -> set[str]` — the `Name` identifiers in the formula; raises `FormulaError` if the formula contains a disallowed node
  - `evaluate(formula: str, values: dict[str, float | None]) -> float | None` — arithmetic over the supplied accumulator values; returns `None` if any operand is `None` or a division by zero occurs; raises `FormulaError` for a referenced id missing from `values` or a disallowed node
  - `class FormulaError(ValueError)`

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_metric_formula.py
import pytest
from app.metrics.formula import referenced_accumulator_ids, evaluate, FormulaError


def test_referenced_ids():
    assert referenced_accumulator_ids("picks / labor_hours") == {"picks", "labor_hours"}
    assert referenced_accumulator_ids("a + b * (c - d)") == {"a", "b", "c", "d"}
    assert referenced_accumulator_ids("42") == set()


def test_evaluate_arithmetic():
    assert evaluate("a + b", {"a": 2, "b": 3}) == 5
    assert evaluate("a / b", {"a": 10, "b": 4}) == 2.5
    assert evaluate("a * 60", {"a": 2}) == 120
    assert evaluate("-a + b", {"a": 1, "b": 5}) == 4


def test_evaluate_div_by_zero_is_none():
    assert evaluate("a / b", {"a": 1, "b": 0}) is None


def test_evaluate_none_operand_propagates():
    assert evaluate("a / b", {"a": None, "b": 2}) is None


def test_evaluate_missing_id_raises():
    with pytest.raises(FormulaError):
        evaluate("a + b", {"a": 1})


@pytest.mark.parametrize("bad", [
    "__import__('os')",
    "a.b",
    "f(a)",
    "a ** b",
    "[a]",
    "a if b else c",
    "'string'",
])
def test_rejects_unsafe_nodes(bad):
    with pytest.raises(FormulaError):
        referenced_accumulator_ids(bad)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_metric_formula.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.metrics.formula'`

- [ ] **Step 3: Implement**

```python
# ct_api/app/metrics/formula.py
"""Safe arithmetic-over-accumulators formula evaluation.

Parses with ast in eval mode and walks a strict node whitelist; raw strings are
never eval()'d.
"""

import ast


class FormulaError(ValueError):
    """Raised for an unsafe/unparseable formula or an unknown referenced id."""


_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd,
)


def _parse(formula: str) -> ast.Expression:
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"invalid formula: {formula!r}") from e
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise FormulaError(f"disallowed expression element: {type(node).__name__}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            raise FormulaError("only numeric literals are allowed")
    return tree


def referenced_accumulator_ids(formula: str) -> set[str]:
    tree = _parse(formula)
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}


def _eval(node: ast.AST, values: dict[str, float | None]) -> float | None:
    if isinstance(node, ast.Expression):
        return _eval(node.body, values)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in values:
            raise FormulaError(f"unknown accumulator id: {node.id}")
        v = values[node.id]
        return None if v is None else float(v)
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, values)
        if operand is None:
            return None
        return -operand if isinstance(node.op, ast.USub) else +operand
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, values), _eval(node.right, values)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return None if right == 0 else left / right
    raise FormulaError(f"disallowed expression element: {type(node).__name__}")


def evaluate(formula: str, values: dict[str, float | None]) -> float | None:
    return _eval(_parse(formula), values)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_metric_formula.py -v`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/metrics/formula.py ct_api/tests/test_metric_formula.py
git commit -m "feat(ct-api): safe formula parser/evaluator for metrics"
```

---

### Task 3: Accumulator → ClickHouse SQL builder (`app/metrics/sql.py`)

**Files:**
- Create: `ct_api/app/metrics/sql.py`
- Test: `ct_api/tests/test_metric_sql.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `slug(name: str) -> str`
  - `build_total_sql(acc_type: str, event_sources: list[dict], database: str, start: datetime, end: datetime) -> tuple[str, dict]`
  - `build_series_sql(acc_type: str, event_sources: list[dict], database: str, start: datetime, end: datetime, bucket_seconds: int) -> tuple[str, dict]`
  - `class MetricSqlError(ValueError)`
  - Each builder returns `(sql, params)` where `params = {"start": start, "end": end}`; SQL uses clickhouse-connect `{start:DateTime64(3)}` / `{end:DateTime64(3)}` server-side bindings. `event_sources` items are `{"event_type": str, "field": str}` (field unused for COUNT).

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_metric_sql.py
from datetime import datetime, timezone
import pytest
from app.metrics.sql import build_total_sql, build_series_sql, slug, MetricSqlError

START = datetime(2026, 6, 28, 0, 0, tzinfo=timezone.utc)
END = datetime(2026, 6, 29, 0, 0, tzinfo=timezone.utc)
SRC = [{"event_type": "Perform a Pick", "field": "Pick Qty"}]


def test_slug():
    assert slug("Perform a Pick") == "perform_a_pick"
    assert slug("Pick Qty") == "pick_qty"


def test_total_sum_uses_final_and_slugged_table_and_column():
    sql, params = build_total_sql("SUM", SRC, "ct_events", START, END)
    assert "FROM ct_events.perform_a_pick_raw FINAL" in sql
    assert "pick_qty AS val" in sql
    assert "sum(val) AS v" in sql
    assert "{start:DateTime64(3)}" in sql and "{end:DateTime64(3)}" in sql
    assert params == {"start": START, "end": END}


def test_total_count_ignores_field():
    sql, _ = build_total_sql("COUNT", [{"event_type": "Perform a Pick", "field": ""}], "ct_events", START, END)
    assert "count() AS v" in sql
    assert " AS val" not in sql  # COUNT selects no value column


def test_total_last_uses_argmax():
    sql, _ = build_total_sql("LAST", SRC, "ct_events", START, END)
    assert "argMax(val, timestamp) AS v" in sql


def test_total_distinct_uses_uniqexact():
    sql, _ = build_total_sql("DISTINCT", SRC, "ct_events", START, END)
    assert "uniqExact(val) AS v" in sql


def test_multi_source_unions():
    src = [
        {"event_type": "Perform a Pick", "field": "Pick Qty"},
        {"event_type": "Item Movement", "field": "Qty"},
    ]
    sql, _ = build_total_sql("SUM", src, "ct_events", START, END)
    assert "UNION ALL" in sql
    assert "ct_events.perform_a_pick_raw FINAL" in sql
    assert "ct_events.item_movement_raw FINAL" in sql


def test_series_adds_bucket_and_with_fill():
    sql, params = build_series_sql("COUNT", SRC, "ct_events", START, END, 3600)
    assert "toStartOfInterval(timestamp, INTERVAL 3600 SECOND) AS bucket" in sql
    assert "GROUP BY bucket" in sql
    assert "ORDER BY bucket WITH FILL" in sql
    assert "STEP 3600" in sql
    assert params == {"start": START, "end": END}


def test_unknown_type_raises():
    with pytest.raises(MetricSqlError):
        build_total_sql("MEDIAN", SRC, "ct_events", START, END)


def test_empty_sources_raises():
    with pytest.raises(MetricSqlError):
        build_total_sql("SUM", [], "ct_events", START, END)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_metric_sql.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.metrics.sql'`

- [ ] **Step 3: Implement**

```python
# ct_api/app/metrics/sql.py
"""Compile an accumulator definition into ClickHouse SQL over <slug>_raw tables.

Pure string building. Time predicates use clickhouse-connect server-side bindings
({start:DateTime64(3)} / {end:DateTime64(3)}); all other interpolated values are
slugged identifiers ([a-z0-9_]) or validated integers, so they are injection-safe.
"""

import re
from datetime import datetime

_SLUG_RE = re.compile(r"[^a-z0-9]+")

# COUNT is handled specially (no value column). The rest aggregate over `val`.
_VALUE_AGG = {
    "SUM": "sum(val)",
    "AVG": "avg(val)",
    "MIN": "min(val)",
    "MAX": "max(val)",
    "LAST": "argMax(val, timestamp)",
    "DISTINCT": "uniqExact(val)",
}


class MetricSqlError(ValueError):
    """Raised for an unsupported accumulator type or empty sources."""


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def _agg_expr(acc_type: str) -> str:
    if acc_type == "COUNT":
        return "count()"
    if acc_type in _VALUE_AGG:
        return _VALUE_AGG[acc_type]
    raise MetricSqlError(f"unsupported accumulator type: {acc_type}")


def _union(acc_type: str, event_sources: list[dict], database: str) -> str:
    if not event_sources:
        raise MetricSqlError("accumulator has no event_sources")
    where = "WHERE timestamp >= {start:DateTime64(3)} AND timestamp < {end:DateTime64(3)}"
    parts = []
    for src in event_sources:
        table = f"{database}.{slug(src['event_type'])}_raw"
        if acc_type == "COUNT":
            select = "SELECT timestamp"
        else:
            select = f"SELECT {slug(src['field'])} AS val, timestamp"
        parts.append(f"{select} FROM {table} FINAL {where}")
    return "\n    UNION ALL\n    ".join(parts)


def build_total_sql(acc_type: str, event_sources: list[dict], database: str,
                    start: datetime, end: datetime) -> tuple[str, dict]:
    agg = _agg_expr(acc_type)
    inner = _union(acc_type, event_sources, database)
    sql = f"SELECT {agg} AS v FROM (\n    {inner}\n)"
    return sql, {"start": start, "end": end}


def build_series_sql(acc_type: str, event_sources: list[dict], database: str,
                     start: datetime, end: datetime, bucket_seconds: int) -> tuple[str, dict]:
    agg = _agg_expr(acc_type)
    inner = _union(acc_type, event_sources, database)
    n = int(bucket_seconds)
    sql = (
        f"SELECT toStartOfInterval(timestamp, INTERVAL {n} SECOND) AS bucket, {agg} AS v\n"
        f"FROM (\n    {inner}\n)\n"
        f"GROUP BY bucket\n"
        f"ORDER BY bucket WITH FILL\n"
        f"  FROM toStartOfInterval({{start:DateTime64(3)}}, INTERVAL {n} SECOND)\n"
        f"  TO {{end:DateTime64(3)}} STEP {n}"
    )
    return sql, {"start": start, "end": end}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_metric_sql.py -v`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/metrics/sql.py ct_api/tests/test_metric_sql.py
git commit -m "feat(ct-api): accumulator->ClickHouse SQL builder"
```

---

### Task 4: ClickHouse client wrapper + dependency (`app/clickhouse.py`)

Adds the `clickhouse-connect` dependency, a thin sync query wrapper, an overridable FastAPI dependency, and the compose env wiring.

**Files:**
- Create: `ct_api/app/clickhouse.py`
- Modify: `ct_api/requirements.txt` (add `clickhouse-connect`)
- Modify: `docker-compose.yml` (add `CLICKHOUSE_*` env to the `ct-api` service)
- Test: `ct_api/tests/test_clickhouse.py`

**Interfaces:**
- Produces:
  - `ch_query(sql: str, params: dict) -> list[tuple]` — runs the query and returns `result_rows`
  - `get_ch_query()` — FastAPI dependency returning the `ch_query` callable (overridable in tests)
  - `_get_client()` — internal, returns a cached `clickhouse_connect` client (monkeypatched in tests)

- [ ] **Step 1: Write the failing test**

```python
# ct_api/tests/test_clickhouse.py
import app.clickhouse as ch


def test_ch_query_passes_sql_and_params_and_returns_rows(monkeypatch):
    seen = {}

    class FakeResult:
        result_rows = [(7,)]

    class FakeClient:
        def query(self, sql, parameters=None):
            seen["sql"] = sql
            seen["params"] = parameters
            return FakeResult()

    monkeypatch.setattr(ch, "_get_client", lambda: FakeClient())
    rows = ch.ch_query("SELECT 1", {"a": 1})

    assert rows == [(7,)]
    assert seen["sql"] == "SELECT 1"
    assert seen["params"] == {"a": 1}


def test_get_ch_query_returns_callable():
    assert ch.get_ch_query() is ch.ch_query
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_clickhouse.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.clickhouse'`

- [ ] **Step 3: Implement and wire dependencies**

```python
# ct_api/app/clickhouse.py
"""Thin synchronous ClickHouse query wrapper.

The endpoint calls ch_query via asyncio.to_thread so the async loop is not
blocked. _get_client is module-level (not inlined) so tests can monkeypatch it.
"""

import os
from functools import lru_cache

import clickhouse_connect


@lru_cache(maxsize=1)
def _get_client():
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "clickhouse"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "ct"),
        password=os.getenv("CLICKHOUSE_PASSWORD", ""),
        database=os.getenv("CLICKHOUSE_DATABASE", "ct_events"),
        secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
    )


def ch_query(sql: str, params: dict) -> list[tuple]:
    return _get_client().query(sql, parameters=params).result_rows


def get_ch_query():
    """FastAPI dependency; overridable in tests via app.dependency_overrides."""
    return ch_query
```

Add to `ct_api/requirements.txt` (append after the last line):

```
clickhouse-connect>=0.8.0
```

In `docker-compose.yml`, add to the `ct-api` service `environment:` block (after `GOOGLE_APPLICATION_CREDENTIALS: /app/credentials.json`, keeping the existing keys):

```yaml
      # local ClickHouse (the `clickhouse` service); hardcoded so the cloud values
      # in .env can't override it. Used by the /values metric-serving endpoint.
      CLICKHOUSE_HOST: clickhouse
      CLICKHOUSE_PORT: "8123"
      CLICKHOUSE_USER: ct
      CLICKHOUSE_PASSWORD: ct_local_pw
      CLICKHOUSE_DATABASE: ct_events
      CLICKHOUSE_SECURE: "false"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_clickhouse.py -v`
Expected: PASS (both)

> If `clickhouse_connect` is not installed in the dev venv, install it first: `cd ct_api && pip install clickhouse-connect`.

- [ ] **Step 5: Commit**

```bash
git add ct_api/app/clickhouse.py ct_api/requirements.txt ct_api/tests/test_clickhouse.py docker-compose.yml
git commit -m "feat(ct-api): ClickHouse client wrapper + compose wiring"
```

---

### Task 5: `/values` endpoint (`app/api/routes/values.py`)

Wires config + engine + ClickHouse into the HTTP contract.

**Files:**
- Create: `ct_api/app/api/routes/values.py`
- Modify: `ct_api/app/main.py` (import + register the router)
- Modify: `ct_api/tests/conftest.py` (add `metrics` and `accumulators` to the created tables)
- Test: `ct_api/tests/test_values.py`

**Interfaces:**
- Consumes: `app.metrics.window` (Task 1), `app.metrics.formula` (Task 2), `app.metrics.sql` (Task 3), `app.clickhouse.get_ch_query` (Task 4), `app.models.metric.Metric`, `app.models.accumulator.Accumulator`, `app.db.get_db`.
- Produces: `GET /api/v1/values` returning
  `{"metric", "display_name", "unit", "value", "delta", "delta_label", "spark"}`.

- [ ] **Step 1: Update conftest to create the config tables**

In `ct_api/tests/conftest.py`, change the `wanted` filter (line ~24-27) to also include the two config tables:

```python
        wanted = [
            t for name, t in Base.metadata.tables.items()
            if name.startswith("atlas_")
            or name in ("event_types", "event_fields", "metrics", "accumulators")
        ]
```

- [ ] **Step 2: Write the failing tests**

```python
# ct_api/tests/test_values.py
import pytest
from app.main import app
from app.clickhouse import get_ch_query
from app.models.metric import Metric
from app.models.accumulator import Accumulator


def _fake_ch(rows_for_total, series_rows):
    """Return total rows for total queries, series rows for series queries."""
    def run(sql, params):
        return series_rows if "toStartOfInterval" in sql else rows_for_total
    return run


@pytest.mark.asyncio
async def test_values_returns_value_delta_spark(client, db_session):
    db_session.add(Accumulator(
        id="picks", display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}],
        filter="", group_by=[],
    ))
    db_session.add(Metric(id="pick_count", display_name="Pick count", formula="picks", unit=""))
    await db_session.commit()

    # total query -> 120; series -> 3 buckets
    app.dependency_overrides[get_ch_query] = lambda: _fake_ch([(120,)], [("b1", 40), ("b2", 30), ("b3", 50)])
    try:
        resp = await client.get("/api/v1/values?metric=pick_count&window=3h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["metric"] == "pick_count"
    assert body["display_name"] == "Pick count"
    assert body["value"] == 120.0
    assert body["delta"] == 0.0  # current total == prev total (fake returns same)
    assert body["delta_label"] == "vs prev 3h"
    assert body["spark"] == [40.0, 30.0, 50.0]


@pytest.mark.asyncio
async def test_values_unknown_metric_404(client):
    resp = await client.get("/api/v1/values?metric=nope&window=24h&bucket=1h")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_values_bad_window_422(client, db_session):
    db_session.add(Metric(id="m", display_name="M", formula="x", unit=""))
    await db_session.commit()
    resp = await client.get("/api/v1/values?metric=m&window=banana&bucket=1h")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_values_missing_accumulator_500(client, db_session):
    db_session.add(Metric(id="m2", display_name="M2", formula="ghost", unit=""))
    await db_session.commit()
    app.dependency_overrides[get_ch_query] = lambda: _fake_ch([(1,)], [])
    try:
        resp = await client.get("/api/v1/values?metric=m2&window=24h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    assert resp.status_code == 500
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_values.py -v`
Expected: FAIL (404 route not found / import error for the not-yet-registered router)

- [ ] **Step 4: Implement the endpoint**

```python
# ct_api/app/api/routes/values.py
"""GET /values — evaluate a metric formula over accumulators, query-time from
ClickHouse _raw, and return value + delta + sparkline for a card."""

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.clickhouse import get_ch_query
from app.models.metric import Metric
from app.models.accumulator import Accumulator
from app.metrics.window import (
    parse_duration, bucket_count, window_bounds, to_spark, pct_change,
    first_scalar, WindowError,
)
from app.metrics.formula import referenced_accumulator_ids, evaluate, FormulaError
from app.metrics.sql import build_total_sql, build_series_sql, MetricSqlError

router = APIRouter(prefix="/values", tags=["values"])

CH_DATABASE = "ct_events"


@router.get("")
async def get_values(
    metric: str,
    window: str,
    bucket: str,
    db: AsyncSession = Depends(get_db),
    ch=Depends(get_ch_query),
):
    # 1. parse + validate window/bucket
    try:
        w = parse_duration(window)
        b = parse_duration(bucket)
        n = bucket_count(w, b)
    except WindowError as e:
        raise HTTPException(422, str(e))

    # 2. load the metric
    m = (await db.execute(select(Metric).where(Metric.id == metric))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")

    # 3. parse the formula -> referenced accumulator ids
    try:
        ids = referenced_accumulator_ids(m.formula)
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    # 4. load the accumulators; every referenced id must exist
    accs = (await db.execute(select(Accumulator).where(Accumulator.id.in_(ids)))).scalars().all()
    by_id = {a.id: a for a in accs}
    missing = ids - by_id.keys()
    if missing:
        raise HTTPException(500, f"Metric references unknown accumulators: {sorted(missing)}")

    now = datetime.now(timezone.utc)
    prev_start, cur_start, cur_end = window_bounds(now, w)
    bucket_seconds = int(b.total_seconds())

    # 5. query ClickHouse per accumulator (current total, prev total, series)
    cur_vals: dict[str, float | None] = {}
    prev_vals: dict[str, float | None] = {}
    series: dict[str, list[float]] = {}
    try:
        for aid, acc in by_id.items():
            sql_c, p_c = build_total_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end)
            sql_p, p_p = build_total_sql(acc.type, acc.event_sources, CH_DATABASE, prev_start, cur_start)
            sql_s, p_s = build_series_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end, bucket_seconds)
            cur_vals[aid] = first_scalar(await asyncio.to_thread(ch, sql_c, p_c))
            prev_vals[aid] = first_scalar(await asyncio.to_thread(ch, sql_p, p_p))
            series[aid] = to_spark(await asyncio.to_thread(ch, sql_s, p_s), n)
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:  # ClickHouse unreachable / query error
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    # 6. evaluate the formula for value, previous value, and each bucket
    try:
        value = evaluate(m.formula, cur_vals)
        value_prev = evaluate(m.formula, prev_vals)
        spark = [evaluate(m.formula, {aid: series[aid][i] for aid in by_id}) for i in range(n)]
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    return {
        "metric": m.id,
        "display_name": m.display_name,
        "unit": m.unit,
        "value": value,
        "delta": pct_change(value, value_prev) or 0.0,
        "delta_label": f"vs prev {window}",
        "spark": [s if s is not None else 0.0 for s in spark],
    }
```

In `ct_api/app/main.py`, add `values` to the route imports (line 6-10 block) and register it. Change the import block to include `values`:

```python
from app.api.routes import (
    event_types, accumulators, metrics, tags,
    cdc_mappings, entity_trackers, entities, batch_feeds,
    atlas_boards, atlas_alerts, atlas_prefs, atlas_assistant, atlas_groups,
    values,
)
```

And add the registration after the `metrics` router line (line 48):

```python
app.include_router(values.router, prefix="/api/v1")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_values.py -v`
Expected: PASS (all 4)

- [ ] **Step 6: Run the full ct-api suite (no regressions)**

Run: `cd ct_api && python -m pytest -q`
Expected: PASS (existing tests + the new metric tests)

- [ ] **Step 7: Commit**

```bash
git add ct_api/app/api/routes/values.py ct_api/app/main.py ct_api/tests/conftest.py ct_api/tests/test_values.py
git commit -m "feat(ct-api): /values metric-serving endpoint"
```

---

### Task 6: Card → metric binding (atlas backend)

Persist an optional `metric_binding` on a card so the UI can render it live, and allow setting it via `PATCH /cards/{id}` (no UI editor this slice).

**Files:**
- Modify: `ct_api/app/models/atlas.py` (add `metric_binding` column to `Card`)
- Modify: `ct_api/app/schemas/atlas.py` (`CardResponse` + `CardUpdate`)
- Modify: `ct_api/app/main.py` (idempotent `ADD COLUMN` in lifespan)
- Modify: `ct_api/app/api/routes/atlas_boards.py` (apply `metric_binding` in the card update handler)
- Test: `ct_api/tests/test_atlas_card_binding.py`

**Interfaces:**
- Consumes: existing atlas board/card CRUD.
- Produces: `Card.metric_binding: dict | None`; `CardResponse.metric_binding`; `CardUpdate.metric_binding`. Binding shape: `{"metric_id": str, "window": str, "bucket": str}`.

- [ ] **Step 1: Write the failing tests**

```python
# ct_api/tests/test_atlas_card_binding.py
import pytest
from app.models.atlas import Board, Card


async def _seed_board_with_kpi(db_session):
    board = Board(id="b1", name="Ops", owner="maya")
    db_session.add(board)
    db_session.add(Card(id="c1", board_id="b1", key="otd", type="kpi",
                        title="On-time", span=1, position=0, data={"value": "1"}))
    await db_session.commit()


@pytest.mark.asyncio
async def test_card_binding_defaults_null(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.get("/api/v1/boards")
    assert resp.status_code == 200, resp.text
    card = resp.json()[0]["cards"][0]
    assert card["metric_binding"] is None


@pytest.mark.asyncio
async def test_patch_card_sets_binding_and_roundtrips(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"] == binding

    again = await client.get("/api/v1/boards")
    assert again.json()[0]["cards"][0]["metric_binding"] == binding
```

> Note: `current_user` defaults the owner to `"maya"` (see `app/atlas/deps.py`); the seeded board uses that owner so the boards query returns it.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py -v`
Expected: FAIL (`KeyError`/attribute error: `metric_binding` not present)

- [ ] **Step 3: Implement**

In `ct_api/app/models/atlas.py`, add to the `Card` class after the `data` column (line 51):

```python
    metric_binding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
```

In `ct_api/app/schemas/atlas.py`, add a binding model and the field on `CardResponse` (after `data: dict[str, Any]`, line 15):

```python
class MetricBinding(BaseModel):
    metric_id: str
    window: str
    bucket: str
```
```python
    metric_binding: MetricBinding | None = None
```

Find the `CardUpdate` schema in `ct_api/app/schemas/atlas.py` and add the optional field:

```python
    metric_binding: MetricBinding | None = None
```

In `ct_api/app/main.py` lifespan, add a second idempotent ALTER next to the existing `atlas_boards.group_id` one (inside the same `try`/after it):

```python
        try:
            await conn.exec_driver_sql(
                "ALTER TABLE atlas_cards ADD COLUMN IF NOT EXISTS metric_binding JSON")
        except Exception:
            pass
```

In `ct_api/app/api/routes/atlas_boards.py`, locate the card update handler (`PATCH /cards/{card_id}`, which currently handles `refresh`/`CardUpdate`). Where it applies update fields, add handling so a provided `metric_binding` is written to the card. Add this near where other `CardUpdate` fields are applied:

```python
    if data.metric_binding is not None:
        card.metric_binding = data.metric_binding.model_dump()
```

> Read the existing handler first to match its structure (it loads the card, applies fields, commits, returns `CardResponse`). The `metric_binding` line follows the same pattern as the other optional fields.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py -v`
Expected: PASS (both)

- [ ] **Step 5: Run the full ct-api suite**

Run: `cd ct_api && python -m pytest -q`
Expected: PASS (no regressions in atlas tests)

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/models/atlas.py ct_api/app/schemas/atlas.py ct_api/app/main.py ct_api/app/api/routes/atlas_boards.py ct_api/tests/test_atlas_card_binding.py
git commit -m "feat(ct-api): optional metric_binding on atlas cards"
```

---

### Task 7: UI — types, API client, hook, KPI mapper

**Files:**
- Modify: `ct_ui/src/types/card.ts` (add `MetricBinding`, `MetricValue`, `Card.metric_binding`)
- Create: `ct_ui/src/api/metrics.ts` (`getMetricValue`)
- Create: `ct_ui/src/hooks/useMetricValue.ts`
- Create: `ct_ui/src/lib/metricCard.ts` (`metricValueToKpi`)
- Test: `ct_ui/src/lib/metricCard.test.ts`

**Interfaces:**
- Produces:
  - `interface MetricBinding { metric_id: string; window: string; bucket: string }`
  - `interface MetricValue { metric: string; display_name: string; unit: string; value: number | null; delta: number; delta_label: string; spark: number[] }`
  - `getMetricValue(b: MetricBinding): Promise<MetricValue>`
  - `useMetricValue(b: MetricBinding)` — TanStack Query result of `MetricValue`
  - `metricValueToKpi(mv: MetricValue): KpiData`

- [ ] **Step 1: Write the failing test**

```ts
// ct_ui/src/lib/metricCard.test.ts
import { describe, it, expect } from 'vitest'
import { metricValueToKpi } from './metricCard'
import type { MetricValue } from '../types/card'

const mv: MetricValue = {
  metric: 'pick_count', display_name: 'Pick count', unit: '/hr',
  value: 142.5, delta: 8.3, delta_label: 'vs prev 24h',
  spark: [120, 131, 142],
}

describe('metricValueToKpi', () => {
  it('maps fields into KpiData', () => {
    const k = metricValueToKpi(mv)
    expect(k.value).toBe('142.5')
    expect(k.unit).toBe('/hr')
    expect(k.delta).toBe(8.3)
    expect(k.deltaLabel).toBe('vs prev 24h')
    expect(k.spark).toEqual([120, 131, 142])
    expect(k.good).toBe('up')
    expect(k.foot).toBe('Pick count')
  })

  it('renders null value as a dash', () => {
    const k = metricValueToKpi({ ...mv, value: null })
    expect(k.value).toBe('–')
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_ui && npx vitest run src/lib/metricCard.test.ts`
Expected: FAIL (cannot find module `./metricCard`)

- [ ] **Step 3: Implement**

In `ct_ui/src/types/card.ts`, add the two interfaces (after the existing data interfaces, before `Card`) and the optional field on `Card`:

```ts
export interface MetricBinding { metric_id: string; window: string; bucket: string }
export interface MetricValue {
  metric: string; display_name: string; unit: string
  value: number | null; delta: number; delta_label: string; spark: number[]
}
```

Add to the `Card` interface (after `data: CardData`):

```ts
  metric_binding?: MetricBinding | null
```

```ts
// ct_ui/src/api/metrics.ts
import { apiClient } from '../lib/api'
import type { MetricBinding, MetricValue } from '../types/card'

export function getMetricValue(b: MetricBinding): Promise<MetricValue> {
  const q = `metric=${encodeURIComponent(b.metric_id)}&window=${encodeURIComponent(b.window)}&bucket=${encodeURIComponent(b.bucket)}`
  return apiClient.get<MetricValue>(`/values?${q}`)
}
```

```ts
// ct_ui/src/hooks/useMetricValue.ts
import { useQuery } from '@tanstack/react-query'
import { getMetricValue } from '../api/metrics'
import type { MetricBinding } from '../types/card'

export function useMetricValue(binding: MetricBinding) {
  return useQuery({
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket],
    queryFn: () => getMetricValue(binding),
    refetchInterval: 15000,
    staleTime: 10000,
  })
}
```

```ts
// ct_ui/src/lib/metricCard.ts
import type { KpiData, MetricValue } from '../types/card'

export function metricValueToKpi(mv: MetricValue): KpiData {
  return {
    value: mv.value === null ? '–' : String(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label,
    spark: mv.spark.map((x) => x ?? 0),
    good: 'up',
    foot: mv.display_name,
  }
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_ui && npx vitest run src/lib/metricCard.test.ts`
Expected: PASS (both)

- [ ] **Step 5: Commit**

```bash
git add ct_ui/src/types/card.ts ct_ui/src/api/metrics.ts ct_ui/src/hooks/useMetricValue.ts ct_ui/src/lib/metricCard.ts ct_ui/src/lib/metricCard.test.ts
git commit -m "feat(ct-ui): metric value types, api client, hook, KPI mapper"
```

---

### Task 8: UI — `KpiCardLive` + `CardBody` branch

Render a bound KPI card live; leave unbound cards exactly as today.

**Files:**
- Create: `ct_ui/src/components/cards/KpiCardLive.tsx`
- Modify: `ct_ui/src/components/cards/CardBody.tsx` (branch on `metric_binding` for `kpi`)
- Test: `ct_ui/src/components/cards/KpiCardLive.test.tsx`

**Interfaces:**
- Consumes: `useMetricValue` (Task 7), `metricValueToKpi` (Task 7), `KpiCard` (existing), `MetricBinding`/`KpiData` types.
- Produces: `KpiCardLive({ binding, fallback }: { binding: MetricBinding; fallback: KpiData })`.

- [ ] **Step 1: Write the failing test**

```tsx
// ct_ui/src/components/cards/KpiCardLive.test.tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { KpiCardLive } from './KpiCardLive'
import type { KpiData, MetricBinding } from '../../types/card'
import * as hook from '../../hooks/useMetricValue'

const binding: MetricBinding = { metric_id: 'pick_count', window: '24h', bucket: '1h' }
const fallback: KpiData = { value: '0', unit: '', delta: 0, deltaLabel: '', spark: [0], good: 'up', foot: '' }

beforeEach(() => vi.restoreAllMocks())

describe('KpiCardLive', () => {
  it('shows the live value when loaded', () => {
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: { metric: 'pick_count', display_name: 'Pick count', unit: '/hr',
              value: 142, delta: 8.3, delta_label: 'vs prev 24h', spark: [1, 2, 3] },
      isLoading: false, isError: false,
    } as ReturnType<typeof hook.useMetricValue>)
    render(<KpiCardLive binding={binding} fallback={fallback} />)
    expect(screen.getByText('142')).toBeInTheDocument()
  })

  it('shows a loading state', () => {
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: undefined, isLoading: true, isError: false,
    } as ReturnType<typeof hook.useMetricValue>)
    render(<KpiCardLive binding={binding} fallback={fallback} />)
    expect(screen.getByTestId('kpi-loading')).toBeInTheDocument()
  })

  it('shows an error state', () => {
    vi.spyOn(hook, 'useMetricValue').mockReturnValue({
      data: undefined, isLoading: false, isError: true,
    } as ReturnType<typeof hook.useMetricValue>)
    render(<KpiCardLive binding={binding} fallback={fallback} />)
    expect(screen.getByTestId('kpi-error')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/cards/KpiCardLive.test.tsx`
Expected: FAIL (cannot find module `./KpiCardLive`)

- [ ] **Step 3: Implement**

```tsx
// ct_ui/src/components/cards/KpiCardLive.tsx
import { KpiCard } from './KpiCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { metricValueToKpi } from '../../lib/metricCard'
import type { KpiData, MetricBinding } from '../../types/card'

export function KpiCardLive({ binding, fallback }: { binding: MetricBinding; fallback: KpiData }) {
  const { data, isLoading, isError } = useMetricValue(binding)

  if (isLoading) {
    return <div data-testid="kpi-loading" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  }
  if (isError || !data) {
    return <div data-testid="kpi-error" style={{ height: '100%', display: 'flex',
      alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  }
  return <KpiCard data={metricValueToKpi(data)} />
}
```

In `ct_ui/src/components/cards/CardBody.tsx`, import `KpiCardLive` and `KpiData`/binding, then branch the `kpi` case:

```tsx
import { KpiCard } from './KpiCard'
import { KpiCardLive } from './KpiCardLive'
import { LineCard } from './LineCard'
import { BarCard } from './BarCard'
import { DonutCard } from './DonutCard'
import { TableCard } from './TableCard'
import { FormCard } from './FormCard'
import type { Card, KpiData, LineData, BarData, DonutData, TableData, FormData } from '../../types/card'

export function CardBody({ card }: { card: Card }) {
  switch (card.type) {
    case 'kpi':
      return card.metric_binding
        ? <KpiCardLive binding={card.metric_binding} fallback={card.data as KpiData} />
        : <KpiCard data={card.data as KpiData} />
    case 'line': return <LineCard data={card.data as LineData} />
    case 'bar': return <BarCard data={card.data as BarData} />
    case 'donut': return <DonutCard data={card.data as DonutData} />
    case 'table': return <TableCard data={card.data as TableData} />
    case 'form': return <FormCard data={card.data as FormData} />
    default: return null
  }
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/cards/KpiCardLive.test.tsx`
Expected: PASS (all 3)

- [ ] **Step 5: Run the full UI suite (no regressions)**

Run: `cd ct_ui && npx vitest run`
Expected: PASS (existing card/board tests unaffected — unbound cards still render `KpiCard`)

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/cards/KpiCardLive.tsx ct_ui/src/components/cards/CardBody.tsx ct_ui/src/components/cards/KpiCardLive.test.tsx
git commit -m "feat(ct-ui): live KPI card bound to a metric"
```

---

### Task 9: End-to-end smoke test (manual)

Verify the full path against the running stack with real `_raw` data. Not automated (requires live ClickHouse + DB2-fed events).

**Files:** none (manual verification + notes).

- [ ] **Step 1: Rebuild and start the stack**

```bash
cd "C:/Users/Daryl Fisher/develop/ct"
docker compose up -d --build ct-api ct-ui clickhouse
```

- [ ] **Step 2: Confirm a `_raw` table with data exists**

```bash
docker compose exec clickhouse clickhouse client --query \
  "SELECT name FROM system.tables WHERE database='ct_events' AND name LIKE '%_raw'"
docker compose exec clickhouse clickhouse client --query \
  "SELECT count() FROM ct_events.perform_a_pick_raw FINAL"
```
Expected: at least one `*_raw` table and a non-zero count. If `perform_a_pick_raw` is absent, pick another `*_raw` table that has rows and a numeric/identifier field, and substitute its event type/field below.

- [ ] **Step 3: Create an accumulator + metric via the API**

```bash
curl -s -X POST http://localhost:8001/api/v1/accumulators -H 'Content-Type: application/json' -d '{
  "id": "pick_count", "display_name": "Pick count", "type": "COUNT",
  "event_sources": [{"event_type": "Perform a Pick", "field": ""}],
  "filter": "", "group_by": []
}'
curl -s -X POST http://localhost:8001/api/v1/metrics -H 'Content-Type: application/json' -d '{
  "id": "picks_per_hr", "display_name": "Picks / hr", "formula": "pick_count", "unit": "/hr"
}'
```

- [ ] **Step 4: Hit the values endpoint directly**

```bash
curl -s "http://localhost:8001/api/v1/values?metric=picks_per_hr&window=24h&bucket=1h"
```
Expected: JSON with a numeric `value`, a `delta`, and a `spark` array of length 24.

- [ ] **Step 5: Bind a KPI card and view it in the UI**

Get a board id and a KPI card id, then bind it:

```bash
curl -s http://localhost:8001/api/v1/boards   # find a board + a kpi card id
curl -s -X PATCH http://localhost:8001/api/v1/cards/<CARD_ID> -H 'Content-Type: application/json' -d '{
  "metric_binding": {"metric_id": "picks_per_hr", "window": "24h", "bucket": "1h"}
}'
```

Open http://localhost:5174, navigate to that board, and confirm the bound KPI card shows the live value/delta/sparkline (matching the curl output in Step 4), while every other card renders unchanged.

- [ ] **Step 6: Record the result**

Note in the PR/commit description: the metric/accumulator used, the observed value, and confirmation the card rendered live. No commit needed unless seed data was added.

---

## Self-Review

**1. Spec coverage**

- §5 architecture / §6 contract → Task 5 (endpoint returns `metric, display_name, unit, value, delta, delta_label, spark`). ✓
- §6a params + 404/422 → Task 5 tests. ✓
- §6b window/delta/spark semantics → Tasks 1 (math) + 5 (wiring). ✓
- §7a accumulator→SQL (all agg types, FINAL, multi-source UNION ALL, slug) → Task 3. ✓
- §7a `group_by` empty / promoted-column field / filter+RATE out of scope → not implemented (correct); `group_by` simply unused. ✓
- §7b safe formula → Task 2. ✓
- §8 module layout + clickhouse-connect dep + compose env → Tasks 1-5. ✓ (Note: window.py holds the result-shaping helpers `align`/`pct`/`scalar` named in the spec as `to_spark`/`pct_change`/`first_scalar` — consolidated into one pure module rather than a separate `compute.py`; same responsibilities, fewer files.)
- §9 UI binding + hook + container + CardBody branch → Tasks 6-8. ✓
- §9 seed → realized as `PATCH /cards/{id}` binding + manual smoke (Task 9) rather than a hardcoded seed, since the demo metric depends on whichever `_raw` table has live data. ✓
- §10 error handling (404/422/500/503, div-by-zero→null) → Tasks 2, 5. ✓
- §12 testing (pure + endpoint with fake CH; UI mapper/hook/container) → Tasks 1-3, 5, 7, 8. ✓

**2. Placeholder scan:** No TBD/TODO; every code step contains complete code; every test step has real assertions. ✓

**3. Type consistency:** `to_spark`/`pct_change`/`first_scalar`/`window_bounds`/`bucket_count`/`parse_duration` (Task 1) are imported with identical names in Task 5. `build_total_sql`/`build_series_sql` signatures (Task 3) match their Task 5 call sites. `MetricBinding` shape `{metric_id, window, bucket}` is identical across backend (Task 6) and UI (Task 7). `MetricValue` fields (Task 7) match the endpoint response keys (Task 5): `metric, display_name, unit, value, delta, delta_label, spark`. `metricValueToKpi` output matches `KpiData` (existing `types/card.ts`). ✓

One deviation from the spec worth flagging to the reviewer: the spec's §8 names result-shaping helpers in a way that implies they may live beside the window math; this plan puts them all in `app/metrics/window.py` (one pure module). Functionally equivalent, fewer files.
