# Event Simulator — Design

**Date:** 2026-06-27
**Status:** Approved (design); implementation pending
**Location:** `simulate/`

## Purpose

A standalone Python tool that reads raw WMS table exports (from a customer
site) and replays them as business events onto the Redis `ct.events` stream.

It exercises the full downstream pipeline that already exists:

```
simulator → Redis ct.events → ct-router → ct.events.<type> → ct-writer → ClickHouse ct_events.<type>_raw
                            ↘ ct-accumulator / ct-entity (metrics, trackers)
```

Primary goals:

1. **Test ClickHouse inserts** — drive realistic volumes of typed events into
   the per-event-type raw tables.
2. **Test metric & alert calculations** — feed time-distributed events so
   rolling accumulators, metrics, and alerts can be validated against known
   input.

## Scope (v1)

**In scope:** faithful replay of real customer table exports (CSV + XLSX) into
`ct.events`, with configurable timestamps and pacing.

**Out of scope (v1):** synthetic scenario authoring (fabricating/amplifying
rows to force thresholds). May be added later; the design keeps the row→event
path pure so amplification can be layered on without rework.

## Decisions (from brainstorming)

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Input source | Raw WMS table exports (CSV, XLSX) | What the customer will hand over |
| Row → event transform | **Simulator-owned mapping config** (YAML) | No runtime dependency on ct-api or DB2; full control over output |
| Inject point | `ct.events` (full pipeline) | Exercises router → writer → ClickHouse *and* accumulator/entity in one run |
| Timestamps | From a source column, optionally shifted so newest ≈ now | Drives metric/alert time windows realistically |
| Pacing | Both **bulk** (as-fast-as-possible) and **paced** (wall-clock, accelerable) | Bulk for load/insert + batch-metric tests; paced to watch alerts fire live |
| Synthetic generation | Replay-only for v1 | Keep scope focused |
| Runtime form | Host CLI, not a compose service | Fast iteration against compose Redis without rebuilds |

## Architecture

A standalone Python package in `simulate/`, run on the host pointed at the
compose Redis (`redis://localhost:6379`). No new compose service.

Dependencies (`simulate/requirements.txt`): `redis`, `pandas`, `openpyxl`
(xlsx support), `pyyaml`.

### Components

Each module has one responsibility and a clear interface; the row→event path is
pure (no I/O) so it can be unit-tested without Redis.

| Module | Responsibility | Depends on |
|--------|----------------|-----------|
| `mapping.py` | Load + validate the YAML mapping config into typed objects | pyyaml |
| `readers.py` | Read a CSV/XLSX file → iterable of `dict` rows (values as strings; coercion happens in the builder). Dispatch by file extension | pandas, openpyxl |
| `builder.py` | **Pure**: `(row, TableMapping) → business event dict`. No I/O | — |
| `timeshift.py` | Parse source timestamp strings; compute one global shift delta so the newest event ≈ now (optional), preserving relative spacing | — |
| `pacer.py` | Given time-ordered events, yield immediately (**bulk**) or sleep to match inter-event gaps ÷ speed (**paced**) | — |
| `emitter.py` | Redis wrapper: `XADD ct.events {"data": json}` via pipelined batches; `--dry-run` counts/prints instead of writing | redis |
| `__main__.py` | CLI orchestrator: load mapping → read all tables → build events → global sort → shift → pace → emit → report | all of the above |

### Data flow

```
CSV/XLSX exports
  → readers           (file → rows)
  → builder           (row + table-mapping → business event)
  → merge + sort by timestamp   (across ALL tables, ascending)
  → timeshift         (optional: anchor newest ≈ now)
  → pacer             (bulk | paced)
  → emitter           (XADD ct.events)
  → [existing] router → writer → ClickHouse;  accumulator / entity
```

## Business event format (target)

The simulator emits exactly the shape the rest of the pipeline expects (same as
`cdc-service` produces):

```json
{
  "event_type": "task_completed",
  "event_id": "uuid",
  "timestamp": "2026-04-11T13:24:55Z",
  "source": "csnx.scwt_task",
  "data": { "task_id": 110249212, "employee_code": "DJF", "complete_date": "2026-04-11" }
}
```

Published to Redis as `XADD ct.events * data <json-string>` — matching
`ct_csnx/service.py::_process_cd_row`.

## Mapping config

`simulate/config/mapping.example.yaml` ships as a documented template seeded
with the known monitored tables. The user fills in real column names when the
export arrives.

Per source table, the mapping declares:

```yaml
tables:
  - name: scwt_task                 # logical name (for logs)
    file: SCWT_TASK.csv             # filename within --exports dir (csv or xlsx)
    event_type: task_completed      # business event type (must exist in ct-api)
    source: csnx.scwt_task          # 'source' field on the event
    timestamp_column: COMPLETE_DATE # source column → event timestamp
    event_id_keys: [TASK_ID]        # columns forming the deterministic id
    row_filter: "STATUS == 'C'"     # optional: emit only matching rows
    fields:                         # event data field -> source column
      task_id: TASK_ID
      employee_code: EMPLOYEE_CODE
      complete_date: COMPLETE_DATE
```

### Field alignment note

The `fields` keys (the `data` object keys) should match the event-type's
configured `fields` in ct-api, because `ct_writer/schema.py::event_to_row` maps
`data[field_name]` into typed ClickHouse columns by name. Keys that don't match
a configured field still survive inside the raw `data` JSON blob but won't get
their own typed column. The example config calls this out.

## Key behaviors

- **Deterministic `event_id`** = `uuid5(NAMESPACE, "{event_type}|{key values}")`
  from `event_id_keys`. Re-running the same export **dedups** in ClickHouse
  (`ct-writer` tables are `ReplacingMergeTree(ingested_at)` ordered by
  `event_id`) rather than producing duplicates — safe to iterate.
- **Global time ordering:** events from all tables are merged and sorted by
  timestamp ascending before emit. Correct for accumulators and required for
  paced inter-event gaps.
- **Time-shift:** with `--shift-to-now`, compute `delta = now − max(source_ts)`
  once and add it to every event timestamp, so the newest event lands ≈ now and
  relative spacing is preserved (so "last hour / last day" windows light up).
  Without the flag, original timestamps are kept verbatim.
- **Pacing:**
  - `--mode bulk` — emit all events immediately, pipelined, in timestamp order.
  - `--mode paced` — sleep between events to reproduce inter-event wall-clock
    gaps, divided by `--speed` (e.g. `--speed 10` = 10× faster than real time).
- **Snapshot limitation:** exports represent state, not transitions, so each
  qualifying row yields exactly one event. Production CDC `trigger_from/to`
  transitions are not reproducible from a static dump; use `row_filter` to
  restrict to rows already in the intended terminal state. Business events carry
  no `op`, so this maps cleanly with no op handling needed.
- **No ct-api / DB2 dependency** at runtime — fully standalone.

## CLI

```
python -m simulate \
  --mapping config/mapping.yaml \
  --exports ./data \
  --mode bulk|paced \
  --speed 10 \
  --shift-to-now \
  --redis redis://localhost:6379 \
  --stream ct.events \
  --limit N \
  --dry-run
```

| Flag | Meaning | Default |
|------|---------|---------|
| `--mapping` | Path to mapping YAML | (required) |
| `--exports` | Directory containing the export files | `.` |
| `--mode` | `bulk` or `paced` | `bulk` |
| `--speed` | Acceleration factor in paced mode | `1.0` |
| `--shift-to-now` | Anchor newest event ≈ now | off (verbatim timestamps) |
| `--redis` | Redis URL | `redis://localhost:6379` |
| `--stream` | Target stream | `ct.events` |
| `--limit` | Cap total events (for quick tests) | unlimited |
| `--dry-run` | Build + count, do not write to Redis | off |

On completion, prints per-table and total counts (rows read, rows filtered,
events emitted), plus the timestamp range and shift applied.

## Testing

**Unit (pytest, no Redis/ClickHouse needed):**

- `builder` — row → event, deterministic `event_id` stability, field mapping,
  timestamp selection, `row_filter` evaluation.
- `timeshift` — multi-format date parsing, correct global delta, spacing
  preserved.
- `pacer` — bulk emits in order with no sleeps; paced reproduces relative gaps
  scaled by speed.
- `readers` — CSV and XLSX produce equivalent row dicts.
- `mapping` — valid config parses; invalid config (missing required keys) raises
  a clear error.

**Integration smoke (manual):**

1. Bring up the compose stack (`redis`, `clickhouse`, `ct-api`, `ct-router`,
   `ct-writer`).
2. Run the simulator against a tiny sample CSV.
3. Verify `XLEN ct.events` increased and `ct_events.<type>_raw` has the expected
   rows (re-run to confirm dedup leaves the count unchanged).

## Future (not v1)

- Synthetic amplification (`--multiply N`, column overrides) layered on the pure
  builder output.
- Optional dockerization as a one-shot compose profile.
- Reading directly from a DB2 snapshot via `ibm_db`.
