# Dimensional Metrics + Live Line/Bar/Donut Cards — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make line, bar, and donut cards render real metric data — line from the existing per-bucket series, bar/donut from a new `group_by` path.

**Architecture:** `GET /values` gains an optional `group_by` param and returns one of two mutually exclusive payloads: series/scalar (now also `bucket_labels[]` for line) or grouped (`groups:{labels,values}` for bar/donut). A new pure `build_grouped_sql` builder groups each accumulator by the dimension; the endpoint evaluates the metric formula per category (mirroring per-bucket spark) and returns the top 12. The UI adds three live wrappers + a dimension picker in the bind dialog whose options resolve from the selected metric's event-type fields.

**Tech Stack:** FastAPI + async SQLAlchemy + Pydantic v2 (ct_api); React 19 + TypeScript + TanStack Query + Vitest (ct_ui).

## Global Constraints

- Python 3.12 modern type hints; Pydantic v2; async SQLAlchemy. React 19 + TS.
- Query-time only; read `_raw` with `FINAL`; slug rule `re.sub(r"[^a-z0-9]+","_",name.lower()).strip("_")`; ClickHouse db `ct_events`.
- Two `/values` modes are **mutually exclusive**: `group_by` present → grouped payload (`groups`); absent → scalar/series payload (incl. `bucket_labels`).
- Single grouping dimension (composite later). The `group_by` value is a human field name; the SQL builder slugs it to the `_raw` column.
- **Top-12 grouping is done in Python after per-category formula evaluation** (NOT a SQL `LIMIT`), so multi-accumulator ratio metrics rank correctly. `build_grouped_sql` returns all groups ordered by value desc. (This refines the spec's §3a example, which showed `LIMIT 12` in SQL — that would mis-rank ratios.)
- `bucket_labels[]` is aligned 1:1 with `spark[]`.
- Empty/blank `group_by` → 422. A non-existent `group_by` column is NOT pre-validated server-side; the ClickHouse query fails → surfaced as 503. (The UI dimension dropdown prevents this in normal use.)
- Division-by-zero for a group → that category dropped from `groups`.
- Binding wire shape snake_case; `metric_binding` gains optional `group_by: str | None` (set only for bar/donut). No camelCase aliases.
- Follow existing patterns (ct_api route/schema style; ct_ui `apiClient`, TanStack Query hooks, card-wrapper style from `KpiCardLive`).

---

### Task 1: Backend — `build_grouped_sql` + `to_labels`

Pure additions: the grouped SQL builder and a series→bucket-labels helper.

**Files:**
- Modify: `ct_api/app/metrics/sql.py`
- Modify: `ct_api/app/metrics/window.py`
- Test: `ct_api/tests/test_metric_sql.py`, `ct_api/tests/test_metric_window.py`

**Interfaces:**
- Produces:
  - `build_grouped_sql(acc_type: str, event_sources: list[dict], database: str, start: datetime, end: datetime, group_by: str) -> tuple[str, dict]` — groups by `slug(group_by) AS g`, aggregates `AS v`, `GROUP BY g ORDER BY v DESC` (no LIMIT). `params = {"start","end"}`.
  - `to_labels(rows: list[tuple], n: int) -> list[str]` — ISO/string of each row's first column (the bucket), front-padded with `""` / truncated to the most recent `n` (mirrors `to_spark` alignment).

- [ ] **Step 1: Write the failing tests**

Append to `ct_api/tests/test_metric_sql.py`:

```python
def test_grouped_sum_groups_and_orders():
    sql, params = build_grouped_sql("SUM", SRC, "ct_events", START, END, "Warehouse")
    assert "warehouse AS g" in sql
    assert "pick_qty AS val" in sql
    assert "sum(val) AS v" in sql
    assert "FROM ct_events.perform_a_pick_raw FINAL" in sql
    assert "GROUP BY g" in sql
    assert "ORDER BY v DESC" in sql
    assert "LIMIT" not in sql            # top-N is done in Python for ratio correctness
    assert params == {"start": START, "end": END}


def test_grouped_count_keeps_group_omits_val():
    sql, _ = build_grouped_sql("COUNT", [{"event_type": "Perform a Pick", "field": ""}], "ct_events", START, END, "Warehouse")
    assert "warehouse AS g" in sql
    assert "count() AS v" in sql
    assert " AS val" not in sql


def test_grouped_multi_source_unions():
    src = [
        {"event_type": "Perform a Pick", "field": "Pick Qty"},
        {"event_type": "Item Movement", "field": "Qty"},
    ]
    sql, _ = build_grouped_sql("SUM", src, "ct_events", START, END, "Warehouse")
    assert "UNION ALL" in sql
    assert "ct_events.perform_a_pick_raw FINAL" in sql
    assert "ct_events.item_movement_raw FINAL" in sql


def test_grouped_unknown_type_raises():
    with pytest.raises(MetricSqlError):
        build_grouped_sql("MEDIAN", SRC, "ct_events", START, END, "Warehouse")
```

(`SRC`, `START`, `END`, `MetricSqlError`, `build_grouped_sql` import already exist / extend the existing import line: `from app.metrics.sql import build_total_sql, build_series_sql, build_grouped_sql, slug, MetricSqlError`.)

Append to `ct_api/tests/test_metric_window.py`:

```python
from datetime import datetime as _dt

def test_to_labels_iso_and_truncate():
    from app.metrics.window import to_labels
    rows = [(_dt(2026, 6, 28, 10, 0), 1), (_dt(2026, 6, 28, 11, 0), 2), (_dt(2026, 6, 28, 12, 0), 3)]
    out = to_labels(rows, 3)
    assert out == ["2026-06-28T10:00:00", "2026-06-28T11:00:00", "2026-06-28T12:00:00"]
    assert to_labels(rows, 2) == ["2026-06-28T11:00:00", "2026-06-28T12:00:00"]

def test_to_labels_pads_front_when_short():
    from app.metrics.window import to_labels
    rows = [("b1", 1)]
    assert to_labels(rows, 3) == ["", "", "b1"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_metric_sql.py tests/test_metric_window.py -v`
Expected: FAIL — `build_grouped_sql` / `to_labels` not defined.

- [ ] **Step 3: Implement `build_grouped_sql`**

In `ct_api/app/metrics/sql.py`, add after `build_series_sql`:

```python
def _grouped_union(acc_type: str, event_sources: list[dict], database: str, group_by: str) -> str:
    if not event_sources:
        raise MetricSqlError("accumulator has no event_sources")
    g = slug(group_by)
    where = "WHERE timestamp >= {start:DateTime64(3)} AND timestamp < {end:DateTime64(3)}"
    parts = []
    for src in event_sources:
        table = f"{slug(database)}.{slug(src['event_type'])}_raw"
        if acc_type == "COUNT":
            select = f"SELECT {g} AS g, timestamp"
        else:
            select = f"SELECT {slug(src['field'])} AS val, {g} AS g, timestamp"
        parts.append(f"{select} FROM {table} FINAL {where}")
    return "\n    UNION ALL\n    ".join(parts)


def build_grouped_sql(acc_type: str, event_sources: list[dict], database: str,
                      start: datetime, end: datetime, group_by: str) -> tuple[str, dict]:
    agg = _agg_expr(acc_type)
    inner = _grouped_union(acc_type, event_sources, database, group_by)
    sql = (
        f"SELECT g, {agg} AS v FROM (\n    {inner}\n)\n"
        f"GROUP BY g\n"
        f"ORDER BY v DESC"
    )
    return sql, {"start": start, "end": end}
```

- [ ] **Step 4: Implement `to_labels`**

In `ct_api/app/metrics/window.py`, add after `to_spark`:

```python
def to_labels(rows: list[tuple], n: int) -> list[str]:
    labels = [r[0].isoformat() if hasattr(r[0], "isoformat") else str(r[0]) for r in rows]
    if len(labels) >= n:
        return labels[-n:]
    return [""] * (n - len(labels)) + labels
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_metric_sql.py tests/test_metric_window.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/metrics/sql.py ct_api/app/metrics/window.py ct_api/tests/test_metric_sql.py ct_api/tests/test_metric_window.py
git commit -m "feat(ct-api): grouped SQL builder + series bucket-labels helper"
```

---

### Task 2: Backend — `/values` group_by mode + `bucket_labels`

**Files:**
- Modify: `ct_api/app/api/routes/values.py`
- Test: `ct_api/tests/test_values.py`

**Interfaces:**
- Consumes: `build_grouped_sql`, `to_labels` (Task 1); existing `build_series_sql`/`build_total_sql`, formula eval, window helpers.
- Produces: `GET /values` accepts optional `group_by`. Grouped mode → `{metric, display_name, unit, groups:{labels,values}}`. Series mode → existing fields + `bucket_labels`.

- [ ] **Step 1: Write the failing tests**

Append to `ct_api/tests/test_values.py`:

```python
@pytest.mark.asyncio
async def test_values_series_includes_bucket_labels(client, db_session):
    from datetime import datetime
    db_session.add(Accumulator(
        id="bl_picks", display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}], filter="", group_by=[]))
    db_session.add(Metric(id="bl_m", display_name="Picks", formula="bl_picks", unit=""))
    await db_session.commit()

    def run(sql, params):
        if "toStartOfInterval" in sql:
            return [(datetime(2026, 6, 28, 10), 5), (datetime(2026, 6, 28, 11), 7)]
        return [(12,)]

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=bl_m&window=2h&bucket=1h")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    body = resp.json()
    assert resp.status_code == 200, resp.text
    assert body["bucket_labels"] == ["2026-06-28T10:00:00", "2026-06-28T11:00:00"]
    assert len(body["bucket_labels"]) == len(body["spark"])


@pytest.mark.asyncio
async def test_values_grouped_single_accumulator(client, db_session):
    db_session.add(Accumulator(
        id="g_picks", display_name="Picks", type="SUM",
        event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"}], filter="", group_by=[]))
    db_session.add(Metric(id="g_m", display_name="Picks by WH", formula="g_picks", unit=""))
    await db_session.commit()

    def run(sql, params):
        assert "GROUP BY g" in sql  # grouped mode only
        return [("WH-A", 30), ("WH-B", 50), ("WH-C", 10)]

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=g_m&window=24h&bucket=1h&group_by=Warehouse")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    body = resp.json()
    assert resp.status_code == 200, resp.text
    assert body["groups"]["labels"] == ["WH-B", "WH-A", "WH-C"]  # sorted by value desc
    assert body["groups"]["values"] == [50.0, 30.0, 10.0]
    assert "spark" not in body  # grouped mode omits the scalar/series block


@pytest.mark.asyncio
async def test_values_grouped_ratio_per_category(client, db_session):
    db_session.add(Accumulator(id="g_num", display_name="N", type="SUM",
        event_sources=[{"event_type": "Picks", "field": "n"}], filter="", group_by=[]))
    db_session.add(Accumulator(id="g_den", display_name="D", type="SUM",
        event_sources=[{"event_type": "Hours", "field": "h"}], filter="", group_by=[]))
    db_session.add(Metric(id="g_ratio", display_name="Ratio", formula="g_num / g_den", unit=""))
    await db_session.commit()

    def run(sql, params):
        if "picks_raw" in sql:
            return [("WH-A", 100), ("WH-B", 40)]
        if "hours_raw" in sql:
            return [("WH-A", 4), ("WH-B", 8)]
        return []

    app.dependency_overrides[get_ch_query] = lambda: run
    try:
        resp = await client.get("/api/v1/values?metric=g_ratio&window=24h&bucket=1h&group_by=Warehouse")
    finally:
        app.dependency_overrides.pop(get_ch_query, None)
    body = resp.json()
    assert resp.status_code == 200, resp.text
    # WH-A = 100/4 = 25, WH-B = 40/8 = 5  -> sorted desc
    assert body["groups"]["labels"] == ["WH-A", "WH-B"]
    assert body["groups"]["values"] == [25.0, 5.0]


@pytest.mark.asyncio
async def test_values_grouped_empty_group_by_422(client, db_session):
    db_session.add(Metric(id="g_e", display_name="E", formula="x", unit=""))
    await db_session.commit()
    resp = await client.get("/api/v1/values?metric=g_e&window=24h&bucket=1h&group_by=")
    assert resp.status_code == 422
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_api && python -m pytest tests/test_values.py -v`
Expected: FAIL — no `bucket_labels`/`groups`; `group_by` param unknown.

- [ ] **Step 3: Implement the two modes**

Replace `ct_api/app/api/routes/values.py` entirely with:

```python
"""GET /values — evaluate a metric formula over accumulators, query-time from
ClickHouse _raw. Two modes: series/scalar (kpi, line) or grouped (bar, donut)."""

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
    parse_duration, bucket_count, window_bounds, to_spark, to_labels, pct_change,
    first_scalar, WindowError,
)
from app.metrics.formula import referenced_accumulator_ids, evaluate, FormulaError
from app.metrics.sql import build_total_sql, build_series_sql, build_grouped_sql, MetricSqlError

router = APIRouter(prefix="/values", tags=["values"])

CH_DATABASE = "ct_events"
TOP_N = 12


@router.get("")
async def get_values(
    metric: str,
    window: str,
    bucket: str,
    group_by: str | None = None,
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

    if group_by is not None and not group_by.strip():
        raise HTTPException(422, "group_by must be a non-empty field name")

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

    if group_by is not None:
        return await _grouped(m, by_id, ch, cur_start, cur_end, group_by)
    return await _series(m, by_id, ch, prev_start, cur_start, cur_end, n, int(b.total_seconds()), window)


async def _grouped(m, by_id, ch, cur_start, cur_end, group_by):
    per_acc: dict[str, dict[str, float | None]] = {}
    try:
        for aid, acc in by_id.items():
            sql_g, p_g = build_grouped_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end, group_by)
            rows = await asyncio.to_thread(ch, sql_g, p_g)
            per_acc[aid] = {str(r[0]): r[1] for r in rows if r[0] is not None}
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:  # ClickHouse unreachable / bad group_by column
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    categories: set[str] = set()
    for d in per_acc.values():
        categories |= d.keys()

    scored: list[tuple[str, float]] = []
    try:
        for cat in categories:
            vals = {aid: per_acc[aid].get(cat) for aid in by_id}
            r = evaluate(m.formula, vals)
            if r is not None:
                scored.append((cat, r))
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    scored.sort(key=lambda x: x[1], reverse=True)
    top = scored[:TOP_N]
    return {
        "metric": m.id, "display_name": m.display_name, "unit": m.unit,
        "groups": {"labels": [c for c, _ in top], "values": [v for _, v in top]},
    }


async def _series(m, by_id, ch, prev_start, cur_start, cur_end, n, bucket_seconds, window):
    cur_vals: dict[str, float | None] = {}
    prev_vals: dict[str, float | None] = {}
    series: dict[str, list[float]] = {}
    series_rows = None
    try:
        for aid, acc in by_id.items():
            sql_c, p_c = build_total_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end)
            sql_p, p_p = build_total_sql(acc.type, acc.event_sources, CH_DATABASE, prev_start, cur_start)
            sql_s, p_s = build_series_sql(acc.type, acc.event_sources, CH_DATABASE, cur_start, cur_end, bucket_seconds)
            cur_vals[aid] = first_scalar(await asyncio.to_thread(ch, sql_c, p_c))
            prev_vals[aid] = first_scalar(await asyncio.to_thread(ch, sql_p, p_p))
            rows_s = await asyncio.to_thread(ch, sql_s, p_s)
            series[aid] = to_spark(rows_s, n)
            if series_rows is None:
                series_rows = rows_s
    # MetricSqlError MUST precede Exception: it is an Exception subclass and the broad clause maps to 503
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:  # ClickHouse unreachable / query error
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    try:
        value = evaluate(m.formula, cur_vals)
        value_prev = evaluate(m.formula, prev_vals)
        spark = [evaluate(m.formula, {aid: series[aid][i] for aid in by_id}) for i in range(n)]
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    delta = pct_change(value, value_prev)
    delta = 0.0 if delta is None else delta

    return {
        "metric": m.id,
        "display_name": m.display_name,
        "unit": m.unit,
        "value": value,
        "delta": delta,
        "delta_label": f"vs prev {window}",
        "spark": [s if s is not None else 0.0 for s in spark],
        "bucket_labels": to_labels(series_rows, n) if series_rows is not None else [],
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd ct_api && python -m pytest tests/test_values.py -v`
Expected: PASS (existing value-mode tests still pass — they assert individual keys, unaffected by the added `bucket_labels`; new grouped + bucket_labels tests pass)

- [ ] **Step 5: Run the full ct-api suite**

Run: `cd ct_api && python -m pytest -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/api/routes/values.py ct_api/tests/test_values.py
git commit -m "feat(ct-api): /values group_by grouped mode + bucket_labels for line"
```

---

### Task 3: Backend — `MetricBinding.group_by`

**Files:**
- Modify: `ct_api/app/schemas/atlas.py` (`MetricBinding`)
- Test: `ct_api/tests/test_atlas_card_binding.py`

**Interfaces:**
- Produces: `MetricBinding` gains `group_by: str | None = None`; round-trips through `PATCH /cards/{id}`.

- [ ] **Step 1: Write the failing test**

Append to `ct_api/tests/test_atlas_card_binding.py`:

```python
@pytest.mark.asyncio
async def test_binding_group_by_roundtrips(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "m", "window": "24h", "bucket": "1h", "good": "up", "group_by": "Warehouse"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"]["group_by"] == "Warehouse"


@pytest.mark.asyncio
async def test_binding_group_by_defaults_none(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "m", "window": "24h", "bucket": "1h"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.json()["metric_binding"]["group_by"] is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py -v`
Expected: FAIL — `group_by` absent from the binding model/response.

- [ ] **Step 3: Add the field**

In `ct_api/app/schemas/atlas.py`, extend `MetricBinding`:

```python
class MetricBinding(BaseModel):
    metric_id: str
    window: str
    bucket: str
    good: Literal["up", "down"] = "up"
    group_by: str | None = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ct_api && python -m pytest tests/test_atlas_card_binding.py -v`
Expected: PASS

- [ ] **Step 5: Run the full ct-api suite**

Run: `cd ct_api && python -m pytest -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/schemas/atlas.py ct_api/tests/test_atlas_card_binding.py
git commit -m "feat(ct-api): metric_binding gains group_by dimension"
```

---

### Task 4: UI — types, response shape, hook, mappers, accumulator/event-type plumbing

**Files:**
- Modify: `ct_ui/src/types/card.ts` (`MetricBinding`, `MetricValue`)
- Modify: `ct_ui/src/api/metrics.ts` (thread `group_by`)
- Modify: `ct_ui/src/api/accumulators.ts` (add `event_sources`)
- Create: `ct_ui/src/api/eventTypes.ts`
- Modify: `ct_ui/src/hooks/useMetrics.ts` (group_by in key; `useEventTypes`)
- Modify: `ct_ui/src/lib/metricCard.ts` (`metricValueToLine/Bar/Donut`; harden `metricValueToKpi`)
- Test: `ct_ui/src/lib/metricCard.test.ts`

**Interfaces:**
- Produces:
  - `MetricBinding` gains `group_by?: string`.
  - `MetricValue`: `value?`, `delta?`, `delta_label?`, `spark?` (now optional), plus `bucket_labels?: string[]` and `groups?: { labels: string[]; values: number[] }`.
  - `metricValueToLine(mv): LineData`, `metricValueToBar(mv): BarData`, `metricValueToDonut(mv): DonutData`.
  - `AccumulatorSummary` gains `event_sources: { event_type: string; field: string }[]`.
  - `api/eventTypes.ts`: `EventTypeSummary = { name: string; fields: { name: string; type: string }[] }`, `listEventTypes()`.
  - `useEventTypes()` hook; `getMetricValue` includes `group_by`.

- [ ] **Step 1: Write the failing tests**

Append to `ct_ui/src/lib/metricCard.test.ts`:

```ts
import { metricValueToLine, metricValueToBar, metricValueToDonut } from './metricCard'
import type { MetricValue } from '../types/card'

describe('dimensional mappers', () => {
  it('maps series → LineData', () => {
    const mv = { metric: 'm', display_name: 'Picks', unit: '', spark: [1, 2, 3], bucket_labels: ['a', 'b', 'c'] } as MetricValue
    const d = metricValueToLine(mv)
    expect(d.labels).toEqual(['a', 'b', 'c'])
    expect(d.series).toEqual([{ name: 'Picks', values: [1, 2, 3], accent: true }])
  })

  it('maps groups → BarData', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '', groups: { labels: ['A', 'B'], values: [5, 3] } } as MetricValue
    expect(metricValueToBar(mv)).toEqual({ labels: ['A', 'B'], values: [5, 3] })
  })

  it('maps groups → DonutData segments', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '', groups: { labels: ['A', 'B'], values: [5, 3] } } as MetricValue
    expect(metricValueToDonut(mv)).toEqual({ segments: [{ name: 'A', value: 5 }, { name: 'B', value: 3 }] })
  })

  it('mappers tolerate missing data', () => {
    const mv = { metric: 'm', display_name: 'x', unit: '' } as MetricValue
    expect(metricValueToLine(mv).labels).toEqual([])
    expect(metricValueToBar(mv).values).toEqual([])
    expect(metricValueToDonut(mv).segments).toEqual([])
  })
})
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/lib/metricCard.test.ts`
Expected: FAIL — mappers not exported.

- [ ] **Step 3: Update types**

In `ct_ui/src/types/card.ts`, change `MetricBinding` and `MetricValue`:

```ts
export interface MetricBinding { metric_id: string; window: string; bucket: string; good?: 'up' | 'down'; group_by?: string }
export interface MetricValue {
  metric: string; display_name: string; unit: string
  value?: number | null; delta?: number; delta_label?: string; spark?: number[]
  bucket_labels?: string[]
  groups?: { labels: string[]; values: number[] }
}
```

- [ ] **Step 4: Implement the mappers + harden the KPI mapper**

In `ct_ui/src/lib/metricCard.ts`, harden `metricValueToKpi` for the now-optional fields and add the three mappers. Replace the file's body with:

```ts
import type { KpiData, LineData, BarData, DonutData, MetricValue } from '../types/card'

export function metricValueToKpi(mv: MetricValue, good: 'up' | 'down' = 'up'): KpiData {
  return {
    value: mv.value === null || mv.value === undefined ? '–' : String(mv.value),
    unit: mv.unit,
    delta: mv.delta ?? 0,
    deltaLabel: mv.delta_label ?? '',
    spark: (mv.spark ?? []).map((x) => x ?? 0),
    good,
    foot: mv.display_name,
  }
}

export function metricValueToLine(mv: MetricValue): LineData {
  return {
    labels: mv.bucket_labels ?? [],
    series: [{ name: mv.display_name, values: mv.spark ?? [], accent: true }],
  }
}

export function metricValueToBar(mv: MetricValue): BarData {
  return { labels: mv.groups?.labels ?? [], values: mv.groups?.values ?? [] }
}

export function metricValueToDonut(mv: MetricValue): DonutData {
  const labels = mv.groups?.labels ?? []
  const values = mv.groups?.values ?? []
  return { segments: labels.map((name, i) => ({ name, value: values[i] ?? 0 })) }
}
```

- [ ] **Step 5: Thread `group_by` + add accumulator/event-type plumbing**

In `ct_ui/src/api/metrics.ts`, update `getMetricValue` to include `group_by` when present:

```ts
export function getMetricValue(b: MetricBinding): Promise<MetricValue> {
  let q = `metric=${encodeURIComponent(b.metric_id)}&window=${encodeURIComponent(b.window)}&bucket=${encodeURIComponent(b.bucket)}`
  if (b.group_by) q += `&group_by=${encodeURIComponent(b.group_by)}`
  return apiClient.get<MetricValue>(`/values?${q}`)
}
```

In `ct_ui/src/api/accumulators.ts`, extend the summary with `event_sources`:

```ts
export interface AccumulatorSummary {
  id: string; display_name: string; type: string
  event_sources: { event_type: string; field: string }[]
}
```

Create `ct_ui/src/api/eventTypes.ts`:

```ts
import { apiClient } from '../lib/api'

export interface EventTypeSummary { name: string; fields: { name: string; type: string }[] }

export function listEventTypes(): Promise<EventTypeSummary[]> {
  return apiClient.get<EventTypeSummary[]>('/event-types')
}
```

In `ct_ui/src/hooks/useMetrics.ts`, add the `group_by` segment to the metric-value query key (find the `useMetricValue` query key and append `binding.group_by ?? null`) and add `useEventTypes`:

```ts
import { listEventTypes } from '../api/eventTypes'
```
```ts
export function useEventTypes() {
  return useQuery({ queryKey: ['event-types'], queryFn: listEventTypes })
}
```

Update the `useMetricValue` query key (in `ct_ui/src/hooks/useMetricValue.ts` — that's where it lives) to include `group_by`:

```ts
    queryKey: ['metric-value', binding.metric_id, binding.window, binding.bucket, binding.group_by ?? null],
```

- [ ] **Step 6: Run tests + tsc**

Run: `cd ct_ui && npx vitest run src/lib/metricCard.test.ts`
Expected: PASS
Run: `cd ct_ui && npx tsc --noEmit`
Expected: clean

- [ ] **Step 7: Commit**

```bash
git add ct_ui/src/types/card.ts ct_ui/src/api/metrics.ts ct_ui/src/api/accumulators.ts ct_ui/src/api/eventTypes.ts ct_ui/src/hooks/useMetrics.ts ct_ui/src/hooks/useMetricValue.ts ct_ui/src/lib/metricCard.ts ct_ui/src/lib/metricCard.test.ts
git commit -m "feat(ct-ui): dimensional value types, mappers, group_by threading, event-types api"
```

---

### Task 5: UI — three live wrappers + `CardBody` routing

**Files:**
- Create: `ct_ui/src/components/cards/LineCardLive.tsx`
- Create: `ct_ui/src/components/cards/BarCardLive.tsx`
- Create: `ct_ui/src/components/cards/DonutCardLive.tsx`
- Modify: `ct_ui/src/components/cards/CardBody.tsx`
- Test: `ct_ui/src/components/cards/CardBody.test.tsx`

**Interfaces:**
- Consumes: `useMetricValue` (Task 4), `metricValueToLine/Bar/Donut` (Task 4), existing `LineCard`/`BarCard`/`DonutCard`, `MetricBinding`.
- Produces: `LineCardLive`/`BarCardLive`/`DonutCardLive` each `({ binding }: { binding: MetricBinding })`; `CardBody` routes bound cards by type.

- [ ] **Step 1: Write the failing tests**

Extend `ct_ui/src/components/cards/CardBody.test.tsx` (reuse its `makeCard` helper; it already renders within a QueryClient if needed — if not, the bound cases need a `QueryClientProvider` wrapper like the KpiCardLive tests; mirror that pattern):

```ts
  it('routes a bound line card to the live line wrapper', () => {
    render(<CardBody card={makeCard({ type: 'line', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
  })

  it('routes a bound bar card to the live bar wrapper', () => {
    render(<CardBody card={makeCard({ type: 'bar', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h', group_by: 'Warehouse' } })} />)
    expect(screen.queryByTestId('card-coming-soon')).toBeNull()
  })

  it('still shows coming-soon for a bound table card', () => {
    render(<CardBody card={makeCard({ type: 'table', metric_binding: { metric_id: 'm', window: '24h', bucket: '1h' } })} />)
    expect(screen.getByTestId('card-coming-soon')).toBeInTheDocument()
  })
```

> These bound cards mount a live wrapper that calls `useMetricValue` (TanStack Query). Wrap the render in a `QueryClientProvider` the same way the existing `CardBody`/`KpiCardLive` tests do. If `CardBody.test.tsx` has no wrapper helper yet, add one mirroring `KpiCardLive.test.tsx`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/components/cards/CardBody.test.tsx`
Expected: FAIL — line/bar still route to coming-soon (current guard is `type !== 'kpi'`).

- [ ] **Step 3: Implement the three wrappers**

Create `ct_ui/src/components/cards/LineCardLive.tsx`:

```tsx
import { LineCard } from './LineCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { metricValueToLine } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function LineCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  return <LineCard data={metricValueToLine(data)} />
}
```

Create `ct_ui/src/components/cards/BarCardLive.tsx`:

```tsx
import { BarCard } from './BarCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { metricValueToBar } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function BarCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  return <BarCard data={metricValueToBar(data)} />
}
```

Create `ct_ui/src/components/cards/DonutCardLive.tsx`:

```tsx
import { DonutCard } from './DonutCard'
import { useMetricValue } from '../../hooks/useMetricValue'
import { metricValueToDonut } from '../../lib/metricCard'
import type { MetricBinding } from '../../types/card'

export function DonutCardLive({ binding }: { binding: MetricBinding }) {
  const { data, isLoading, isError } = useMetricValue(binding)
  if (isLoading) return <div data-testid="card-loading" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-faint)' }}>Loading…</div>
  if (isError || !data) return <div data-testid="card-error" style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--neg)' }}>Unavailable</div>
  return <DonutCard data={metricValueToDonut(data)} />
}
```

- [ ] **Step 4: Route in `CardBody`**

In `ct_ui/src/components/cards/CardBody.tsx`, add imports and replace the coming-soon guard + the `kpi` case so bound cards route by type. The function body becomes:

```tsx
import { KpiCard } from './KpiCard'
import { KpiCardLive } from './KpiCardLive'
import { LineCard } from './LineCard'
import { LineCardLive } from './LineCardLive'
import { BarCard } from './BarCard'
import { BarCardLive } from './BarCardLive'
import { DonutCard } from './DonutCard'
import { DonutCardLive } from './DonutCardLive'
import { TableCard } from './TableCard'
import { FormCard } from './FormCard'
import { CardComingSoon } from './CardComingSoon'
import type { Card, KpiData, LineData, BarData, DonutData, TableData, FormData } from '../../types/card'

export function CardBody({ card }: { card: Card }) {
  const b = card.metric_binding
  if (b) {
    switch (card.type) {
      case 'kpi': return <KpiCardLive binding={b} />
      case 'line': return <LineCardLive binding={b} />
      case 'bar': return <BarCardLive binding={b} />
      case 'donut': return <DonutCardLive binding={b} />
      default: return <CardComingSoon type={card.type} metricId={b.metric_id} />
    }
  }
  switch (card.type) {
    case 'kpi': return <KpiCard data={card.data as KpiData} />
    case 'line': return <LineCard data={card.data as LineData} />
    case 'bar': return <BarCard data={card.data as BarData} />
    case 'donut': return <DonutCard data={card.data as DonutData} />
    case 'table': return <TableCard data={card.data as TableData} />
    case 'form': return <FormCard data={card.data as FormData} />
    default: return null
  }
}
```

- [ ] **Step 5: Run tests + full suite + tsc**

Run: `cd ct_ui && npx vitest run src/components/cards/CardBody.test.tsx`
Expected: PASS
Run: `cd ct_ui && npx vitest run && npx tsc --noEmit`
Expected: full suite PASS, tsc clean

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/cards/LineCardLive.tsx ct_ui/src/components/cards/BarCardLive.tsx ct_ui/src/components/cards/DonutCardLive.tsx ct_ui/src/components/cards/CardBody.tsx ct_ui/src/components/cards/CardBody.test.tsx
git commit -m "feat(ct-ui): live line/bar/donut card wrappers + CardBody routing"
```

---

### Task 6: UI — dimension picker in the bind dialog

**Files:**
- Create: `ct_ui/src/lib/groupable.ts`
- Modify: `ct_ui/src/components/board/BindMetricDialog.tsx`
- Modify: `ct_ui/src/components/board/BindMetricDialogContainer.tsx`
- Test: `ct_ui/src/lib/groupable.test.ts`, `ct_ui/src/components/board/BindMetricDialog.test.tsx`

**Interfaces:**
- Consumes: `AccumulatorSummary` (with `event_sources`, Task 4), `EventTypeSummary`/`useEventTypes` (Task 4), `MetricSummary` (`formula`).
- Produces: `groupableFields(formula, accumulators, eventTypeFields): string[]`; the dialog shows a required **Group by** dropdown for bar/donut and includes `group_by` in the submitted binding.

- [ ] **Step 1: Write the failing tests**

Create `ct_ui/src/lib/groupable.test.ts`:

```ts
import { describe, it, expect } from 'vitest'
import { groupableFields } from './groupable'
import type { AccumulatorSummary } from '../api/accumulators'

const accs: AccumulatorSummary[] = [
  { id: 'picks', display_name: 'Picks', type: 'COUNT', event_sources: [{ event_type: 'Perform a Pick', field: '' }] },
  { id: 'moves', display_name: 'Moves', type: 'COUNT', event_sources: [{ event_type: 'Item Movement', field: '' }] },
]
const fields = {
  'Perform a Pick': ['Warehouse', 'Employee', 'Pick Qty'],
  'Item Movement': ['Warehouse', 'Zone'],
}

describe('groupableFields', () => {
  it('returns the fields of a single-accumulator metric event type', () => {
    expect(groupableFields('picks', accs, fields)).toEqual(['Employee', 'Pick Qty', 'Warehouse'])
  })
  it('intersects fields across a multi-accumulator metric', () => {
    expect(groupableFields('picks / moves', accs, fields)).toEqual(['Warehouse'])
  })
  it('returns [] when the metric references no known accumulators', () => {
    expect(groupableFields('ghost', accs, fields)).toEqual([])
  })
})
```

Append to `ct_ui/src/components/board/BindMetricDialog.test.tsx` (reuse its `card`/`metrics`/`accs` fixtures; add an `eventTypeFields` prop — see Step 3 for the new prop):

```tsx
  it('shows the Group by picker for a bar card and includes it in the payload', () => {
    const onSubmit = vi.fn()
    const barCard = { ...card, type: 'bar' } as Card
    const etf = { 'Perform a Pick': ['Warehouse', 'Employee'] }
    const accsWithSrc = [{ id: 'picks_hr', display_name: 'Picks / hr', type: 'SUM', event_sources: [{ event_type: 'Perform a Pick', field: 'Pick Qty' }] }]
    const ms = [{ id: 'picks_hr', display_name: 'Picks / hr', unit: '/hr', formula: 'picks_hr' }]
    render(<BindMetricDialog card={barCard} metrics={ms} accumulators={accsWithSrc} eventTypeFields={etf}
      onSubmit={onSubmit} onCreateMetric={vi.fn()} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Metric'), { target: { value: 'picks_hr' } })
    fireEvent.change(screen.getByLabelText('Group by'), { target: { value: 'Warehouse' } })
    fireEvent.click(screen.getByRole('button', { name: /connect/i }))
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({
      binding: expect.objectContaining({ group_by: 'Warehouse' }),
    }))
  })

  it('hides the Group by picker for a kpi card', () => {
    render(<BindMetricDialog card={card} metrics={metrics} accumulators={accs} eventTypeFields={{}}
      onSubmit={vi.fn()} onCreateMetric={vi.fn()} onClose={() => {}} />)
    expect(screen.queryByLabelText('Group by')).toBeNull()
  })
```

> The existing dialog tests pass `accumulators={accs}` and no `eventTypeFields`. Add `eventTypeFields={{}}` to those existing renders (make the prop required) so they keep compiling, OR default the prop to `{}` in the component. This plan makes the prop required and updates the existing renders.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd ct_ui && npx vitest run src/lib/groupable.test.ts src/components/board/BindMetricDialog.test.tsx`
Expected: FAIL — `groupable` missing; no Group by control.

- [ ] **Step 3: Implement `groupableFields` and the dialog picker**

Create `ct_ui/src/lib/groupable.ts`:

```ts
import type { AccumulatorSummary } from '../api/accumulators'

const ID_RE = /[a-zA-Z_][a-zA-Z0-9_]*/g

/** Fields that can be a grouping dimension for a metric: the intersection of the
 *  field names of every event type the metric's referenced accumulators read from. */
export function groupableFields(
  formula: string,
  accumulators: AccumulatorSummary[],
  eventTypeFields: Record<string, string[]>,
): string[] {
  const ids = new Set(formula.match(ID_RE) ?? [])
  const referenced = accumulators.filter((a) => ids.has(a.id))
  const eventTypes = new Set<string>()
  for (const a of referenced) for (const s of a.event_sources) eventTypes.add(s.event_type)
  if (eventTypes.size === 0) return []
  let common: Set<string> | null = null
  for (const et of eventTypes) {
    const f = new Set(eventTypeFields[et] ?? [])
    common = common === null ? f : new Set([...common].filter((x) => f.has(x)))
  }
  return [...(common ?? [])].sort()
}
```

In `ct_ui/src/components/board/BindMetricDialog.tsx`:
1. Add `eventTypeFields: Record<string, string[]>` to the props type.
2. Import `groupableFields` and `AccumulatorSummary` is already imported.
3. Add `group_by` state: `const [groupBy, setGroupBy] = useState(existing?.group_by ?? '')`.
4. Compute, near the other derived values, whether grouping is needed and the options:
   ```tsx
   const needsGroup = card.type === 'bar' || card.type === 'donut'
   const selectedMetric = allMetrics.find((mm) => mm.id === metricId)
   const groupOptions = needsGroup && selectedMetric
     ? groupableFields(selectedMetric.formula, accumulators, eventTypeFields)
     : []
   ```
   (`allMetrics` is the existing `[...metrics, ...extraMetrics]` list. The inline-created metric carries its `formula`, so its options resolve too.)
5. Gate Connect: extend `canConnect` with `(!needsGroup || groupBy !== '')`.
6. In the `connect()` payload, include `group_by` only when grouping:
   ```tsx
   const binding: MetricBinding = { metric_id: metricId, window: resolvedWindow, bucket, good }
   if (needsGroup) binding.group_by = groupBy
   onSubmit({ title, binding })
   ```
   (Adjust to the file's existing `connect()`/payload shape — it builds the binding object then calls `onSubmit`.)
7. Render the picker after the Window control, only when `needsGroup`:
   ```tsx
   {needsGroup && (
     <div style={row}>
       <label style={label} htmlFor="bm-group">Group by</label>
       {groupOptions.length === 0 ? (
         <div style={{ fontSize: 12, color: 'var(--text-faint)' }}>No groupable fields for this metric.</div>
       ) : (
         <select id="bm-group" aria-label="Group by" style={field} value={groupBy}
           onChange={(e) => setGroupBy(e.target.value)}>
           <option value="" disabled>Choose a dimension…</option>
           {groupOptions.map((f) => <option key={f} value={f}>{f}</option>)}
         </select>
       )}
     </div>
   )}
   ```

- [ ] **Step 4: Wire event-types through the container**

In `ct_ui/src/components/board/BindMetricDialogContainer.tsx`, fetch event types and pass the field map:

```tsx
import { useEventTypes } from '../../hooks/useMetrics'
```
```tsx
  const eventTypesQ = useEventTypes()
  const eventTypeFields = Object.fromEntries(
    (eventTypesQ.data ?? []).map((et) => [et.name, et.fields.map((f) => f.name)]),
  )
```
Pass `eventTypeFields={eventTypeFields}` to `<BindMetricDialog .../>`.

- [ ] **Step 5: Run tests + full suite + tsc**

Run: `cd ct_ui && npx vitest run src/lib/groupable.test.ts src/components/board/BindMetricDialog.test.tsx`
Expected: PASS
Run: `cd ct_ui && npx vitest run && npx tsc --noEmit`
Expected: full suite PASS, tsc clean

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/lib/groupable.ts ct_ui/src/lib/groupable.test.ts ct_ui/src/components/board/BindMetricDialog.tsx ct_ui/src/components/board/BindMetricDialogContainer.tsx ct_ui/src/components/board/BindMetricDialog.test.tsx
git commit -m "feat(ct-ui): dimension picker for bar/donut bindings"
```

---

### Task 7: End-to-end smoke test (manual)

**Files:** none.

- [ ] **Step 1: Rebuild + start**

```bash
cd "C:/Users/Daryl Fisher/develop/ct"
docker compose up -d --build ct-api ct-ui
```

- [ ] **Step 2: Confirm the grouped endpoint**

Pick an existing accumulator/metric (e.g. `smoke_pick_count` / a metric over it) and a real category column on `perform_a_pick_raw` (e.g. `warehouse` or `employee`):

```bash
curl -s "http://localhost:8001/api/v1/values?metric=smoke_picks&window=48h&bucket=1h&group_by=Warehouse" | python -c "import sys,json; d=json.load(sys.stdin); print(d.get('groups'))"
curl -s "http://localhost:8001/api/v1/values?metric=smoke_picks&window=48h&bucket=1h" | python -c "import sys,json; d=json.load(sys.stdin); print('bucket_labels len:', len(d['bucket_labels']), '== spark len:', len(d['spark']))"
```
Expected: a `groups` object with labels/values; `bucket_labels` length equals `spark` length.

- [ ] **Step 3: Drive the UI**

Open http://localhost:5174. On a board:
1. **Add card → a line card** (from the library), **⋯ → Connect to metric…**, pick a metric, Connect → confirm a live trend line.
2. **Add card → a bar card**, **⋯ → Connect to metric…** → the **Group by** dropdown appears, populated from the metric's fields; pick a dimension; Connect → confirm live bars per category.
3. **Add a donut card**, connect with a dimension → confirm segments.
4. Confirm a **table** card still shows the "coming soon" state when bound.

- [ ] **Step 4: Record the result**

Note the metric/dimension used and that line/bar/donut rendered live and table stayed coming-soon. No commit unless seed data changed.

---

## Self-Review

**1. Spec coverage**
- §2a series mode + `bucket_labels` → Tasks 1 (`to_labels`) + 2. ✓
- §2b grouped mode → Tasks 1 (`build_grouped_sql`) + 2. ✓
- §3a grouped SQL builder → Task 1. ✓ (Deviation: top-N in Python, not SQL `LIMIT` — see Global Constraints; corrects ratio ranking.)
- §3b endpoint two modes + per-category eval + top-12 + null-drop + empty-group_by 422 → Task 2. ✓
- §3c `MetricBinding.group_by` → Task 3. ✓
- §4a types + hook group_by → Task 4. ✓
- §4b three wrappers + mappers → Tasks 4 (mappers) + 5 (wrappers). ✓
- §4c CardBody routing → Task 5. ✓
- §4d dialog dimension picker + container event-types + field resolution → Task 6. ✓
- §6 error handling (422 empty, 503 bad column, null-group drop) → Tasks 2, 6. ✓
- §8 testing → each task's tests + Task 7 smoke. ✓

**2. Placeholder scan:** No TBD/TODO; every code step has complete code; every test has real assertions. The "adjust to the file's existing `connect()` shape" note in Task 6 step 3.6 references concrete prior code (the dialog's existing connect()), not a placeholder.

**3. Type consistency:** `MetricBinding` `{metric_id, window, bucket, good?, group_by?}` identical across Task 3 (Pydantic) and Task 4 (TS). `MetricValue` optional scalar/series fields + `bucket_labels?` + `groups?` defined in Task 4, consumed by mappers (Task 4) and wrappers (Task 5). `build_grouped_sql(acc_type, event_sources, database, start, end, group_by)` defined Task 1, called Task 2. `to_labels(rows, n)` defined Task 1, called Task 2. `groupableFields(formula, accumulators, eventTypeFields)` defined Task 6, used in the dialog (Task 6). `AccumulatorSummary` gains `event_sources` in Task 4, used by `groupableFields` in Task 6. `EventTypeSummary`/`useEventTypes` defined Task 4, used by the container Task 6. `metricValueToKpi` hardened in Task 4 (optional spark/delta) — consistent with the now-optional `MetricValue` fields.

Cross-task ordering note for the executor: backend Tasks 1-3 are independent of UI. Within UI, Task 4 must precede 5 and 6. Task 6 depends on Task 4's `AccumulatorSummary.event_sources` and `useEventTypes`. Task 5/6 tests mount live wrappers that use TanStack Query — wrap renders in `QueryClientProvider` mirroring the existing `KpiCardLive`/`CardBody` test setup.
