# Measures and Lifecycles in ClickHouse Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is decisions; Phases 1–3 remove the two services and land the replacements; Phase 4 is optional and gated on measured need.

**Goal:** Retire `ct-accumulator` and `ct-entity`. Keep `accumulators` as measure definitions driving query-time aggregation in `/values`; make `filter` real; extend formulas; delete the three broken metrics. Replace entity tracking with versioned ClickHouse lifecycle views. Leave pre-aggregation (refreshable MV → `AggregatingMergeTree`) designed and gated.

**Architecture:** No new services. `ct-api` gains predicate validation and formula functions; `ct-writer` gains (Phase 4 only) a measures reconcile. Lifecycle views live in `clickhouse/views/` and are applied by a script. Two containers, two source trees, four tables and one API route are removed.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy (ct-api), React + TypeScript (ct_config), ClickHouse 26.9 (`CREATE OR REPLACE VIEW`, refreshable materialized views), Docker Compose, pytest.

**Spec:** `docs/superpowers/specs/2026-09-13-measures-and-lifecycles-in-clickhouse-design.md`

---

## File Map

### Removed

| Path | Why |
|---|---|
| `ct_accumulator/` (whole tree) | Service retired |
| `ct_entity/` (whole tree) | Service retired |
| `ct_api/app/api/routes/entities.py`, `entity_trackers.py` | Feature removed |
| `ct_api/app/models/entity.py`, `entity_tracker.py` | Feature removed |
| `ct_api/app/schemas/entity.py`, `entity_tracker.py` | Feature removed |
| `ct_config/src/{api/entityTrackers.ts, hooks/useEntityTrackers.ts, lib/schemas/entityTracker.ts, types/entityTracker.ts, components/entityTrackers/, pages/entityTrackers/}` | Feature removed |

### New

| File | Responsibility |
|---|---|
| `ct_api/app/metrics/predicate.py` | Parse + validate a measure `filter`; compile to a ClickHouse `WHERE` fragment |
| `ct_api/tests/test_filter_predicate.py` | Grammar accept/reject, identifier checks, compiled SQL |
| `ct_api/alembic/versions/003_retire_entity_tracking.py` | Record of dropped tables + `accumulators.preaggregate` |
| `clickhouse/views/ct_master.v_task_cycle_times.sql` | Task ready → start → complete durations from the replica |
| `clickhouse/views/ct_events.v_pr_lifecycle.sql` | Planned-receipt lifecycle across three event types |
| `clickhouse/views/README.md` | Convention: one `CREATE OR REPLACE VIEW` per file, database-qualified |
| `scripts/ch_apply_views.sh` | Apply every file in `clickhouse/views/` via the compose `clickhouse` client, fail on first error |
| `ct_writer/measures.py` *(Phase 4)* | `measure_<id>` + refreshable MV DDL builders |

### Modified

| File | Change |
|---|---|
| `docker-compose.yml` | Remove `ct-accumulator`, `ct-entity` services |
| `ct_api/app/main.py` | Remove entity routers + `close_ct_data_connector`; lifespan `ALTER`s for `accumulators.preaggregate`, drop entity tables (idempotent) |
| `ct_api/app/models/__init__.py`, `app/api/routes/__init__.py` | Drop entity imports |
| `ct_api/app/models/accumulator.py`, `schemas/accumulator.py` | `preaggregate: bool` (default false); `filter` validated via `predicate.py` |
| `ct_api/app/api/routes/accumulators.py` | Validate `filter` on create/update (422 with message) |
| `ct_api/app/metrics/sql.py` | Append compiled filter to each per-source `WHERE` |
| `ct_api/app/metrics/formula.py` + `tests/test_metric_formula.py` | `IF`, `CLAMP`, `MIN`, `MAX`, `ABS`, comparisons inside `IF` |
| `ct_api/tests/test_values.py` | Filter propagates into SQL |
| `ct_config/src/App.tsx`, `components/layout/Sidebar.tsx` | Remove entity routes/nav; rename "Accumulators" → "Measures" |
| `ct_config/src/components/accumulators/AccumulatorForm.tsx`, `lib/schemas/accumulator.ts`, `types/accumulator.ts` | `filter` hint = ClickHouse predicate; `preaggregate` toggle (Phase 4) |
| `postgres/seed/ct_config.sql`, `manifest.txt` | Regenerated from the container after Phase 2 (`scripts/pg_dump_cloud.sh` no longer applies — see Task 8) |
| `docs/architecture-containers.html`, `docs/docker-services.md`, `docs/architecture.md`, `README.md`, `CLAUDE.md` | 13 containers; measures; lifecycle views |
| `ct_writer/service.py`, `ct_writer/loader.py` *(Phase 4)* | Measures reconcile |

---

## Phase 0 — Decisions (owner)

- [x] **D1** *Decided: delete.* Delete `cost_per_delivery`, `health_score`, `exception_rate` (default). Verified: no Atlas card binds them; 15 cards unbound, 1 binds `total_demand`.
- [x] **D2** *Decided: remove entirely.* Remove the entity-tracker feature entirely — service, tables, API, Config UI (default).
- [x] **D3** *Decided: yes.* Rename the Config UI section to **Measures** (default yes; API path `/accumulators` and ids unchanged).
- [x] **D4** *Decided: defer.* Defer pre-aggregation (Phase 4) until a card is measurably slow (default).

---

## Phase 1 — Measures: retire the accumulator service, finish the definition layer

### Task 1: stop and remove `ct-accumulator`

**Files:** `docker-compose.yml`, `ct_accumulator/`

- [x] **Step 1:** `scripts/pg_backup.sh` (captures `accumulator_values` one last time).
- [x] **Step 2:** `docker compose rm -sf ct-accumulator`; delete the `ct-accumulator` service block from compose; `git rm -r ct_accumulator`.
- [x] **Step 3:** `docker compose exec -T postgres psql -U csnx -d ct_data -c "DROP TABLE IF EXISTS accumulator_values"`.
- [x] **Verify:** `docker compose config -q`; `docker compose ps` shows 14 services; `GET /values?metric=total_demand&window=24h&bucket=1h` still answers (it never used the table).

### Task 2: `filter` as a validated ClickHouse predicate

**Files:** `ct_api/app/metrics/predicate.py`, `ct_api/app/metrics/sql.py`, `ct_api/app/api/routes/accumulators.py`, `ct_api/app/schemas/accumulator.py`, `ct_api/tests/test_filter_predicate.py`, `ct_api/tests/test_values.py`

- [x] **Step 1: `predicate.py`.** Tokenise; recursive-descent parse of
  ```
  expr    := term (OR term)*
  term    := factor (AND factor)*
  factor  := NOT factor | '(' expr ')' | comparison
  comparison := ident op literal | ident IN '(' literal (',' literal)* ')'
  op      := = | != | < | <= | > | >=
  literal := number | 'string'
  ident   := [A-Za-z_][A-Za-z0-9_ ]*      (slugged with metrics.sql.slug before use)
  ```
  `validate(filter, allowed_fields: set[str]) -> None | raises PredicateError` — every identifier must slug to a member of `allowed_fields`. `compile(filter) -> str` — emits the same expression with slugged identifiers, string literals as `'…'` with `'` doubled, numbers as-is. Empty/whitespace filter compiles to `""`.
- [x] **Step 2: `sql.py`.** `_union` / `_grouped_union` take `filter_sql: str`; when non-empty, `where += f" AND ({filter_sql})"`. `build_*_sql` gain a `filter: str = ""` parameter; `values.py` passes `acc.filter`.
- [x] **Step 3: API.** In `accumulators.py` create/update: `allowed = intersection of slugged field names across all event_sources' event types` (load via `EventType` + fields); `validate(data.filter, allowed)`; on `PredicateError` → 422 with the message.
- [x] **Step 4: Migration of existing values.** Lifespan statement (idempotent): `UPDATE accumulators SET filter = '' WHERE filter LIKE '%event_type%'` — the two known values reference a column `_raw` does not have. Record in `003`.
- [x] **Step 5: Tests.** Accept: `warehouse = '110'`, `pick_qty > 0 AND (section IN ('01','02') OR company != 'X')`, `NOT (x = 1)`. Reject: unknown identifier, function call, semicolon, `--`, subselect, unbalanced parens. Compile: quoting, slugging (`Pick Qty` → `pick_qty`). `test_values.py`: a filter shows up once per source in the generated SQL.
- [x] **Verify:** `python -m pytest ct_api/tests -q` (in the `ct-api` image with `pytest pytest-asyncio httpx`).

### Task 3: formula functions and the broken metrics

**Files:** `ct_api/app/metrics/formula.py`, `ct_api/tests/test_metric_formula.py`

- [x] **Step 1:** Allow `ast.Call` where `func` is a `Name` in `{"IF","CLAMP","MIN","MAX","ABS"}` (case-insensitive), `ast.Compare` with `<,<=,>,>=,==,!=` only inside the condition of `IF`, and `ast.BoolOp` (`and`/`or`) there too. Evaluate: `IF(c,a,b)` returns `a` if `c` truthy else `b` (either branch may be `None` → `None`); `CLAMP(x,lo,hi)`; `MIN/MAX` variadic; `ABS`. Anything else still raises `FormulaError`. `referenced_accumulator_ids` ignores function names.
- [x] **Step 2: Tests.** `IF(total > 0, cost / total, 0)` with `total=0` → `0.0`; `CLAMP(100 - x, 0, 100)`; nested; rejection of `__import__`, attribute access, subscripts, unknown functions.
- [x] **Step 3 (D1):** Delete the three metrics via the API: `DELETE /api/v1/metrics/cost_per_delivery`, `health_score`, `exception_rate`. Confirm `GET /api/v1/metrics` returns 3.
- [x] **Verify:** `GET /values?metric=total_demand&window=24h&bucket=1h` → 200; the deleted ids → 404 (not 500).

### Task 4: Config UI — Measures

**Files:** `ct_config/src/components/layout/Sidebar.tsx`, `ct_config/src/pages/accumulators/*.tsx`, `ct_config/src/components/accumulators/AccumulatorForm.tsx`, `ct_config/src/lib/schemas/accumulator.ts`

- [x] **Step 1 (D3):** Sidebar label "Measures"; page headers "Measures" / "Create Measure" / "Edit Measure"; route paths unchanged (`/accumulators`).
- [x] **Step 2:** `filter` field label "Row filter (ClickHouse predicate, optional)" with hint `warehouse = '110' AND pick_qty > 0 — only fields of the selected event types`; surface the API's 422 message inline.
- [x] **Verify:** `cd ct_config && npm run build`; create a measure with a bad filter → inline error; with a good one → saved.

---

## Phase 2 — Retire entity tracking

### Task 5: stop and remove `ct-entity`

**Files:** `docker-compose.yml`, `ct_entity/`

- [x] **Step 1:** `scripts/pg_backup.sh`.
- [x] **Step 2:** `docker compose rm -sf ct-entity`; remove the service block; `git rm -r ct_entity`.
- [x] **Verify:** `docker compose config -q`; 13 services.

### Task 6: remove the API, models and tables

**Files:** `ct_api/app/main.py`, `ct_api/app/api/routes/{entities.py,entity_trackers.py,__init__.py}`, `ct_api/app/models/{entity.py,entity_tracker.py,__init__.py}`, `ct_api/app/schemas/{entity.py,entity_tracker.py}`, `ct_api/alembic/versions/003_retire_entity_tracking.py`

- [x] **Step 1:** `git rm` the six route/model/schema files; drop their imports and `include_router` lines from `main.py`; remove `close_ct_data_connector` from the lifespan (the `ct_data` engine lived only in `entities.py`).
- [x] **Step 2:** Lifespan statements (each in its own `try`): `DROP TABLE IF EXISTS entity_states`, `DROP TABLE IF EXISTS entities`, `DROP TABLE IF EXISTS entity_trackers`, plus `ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS preaggregate BOOLEAN NOT NULL DEFAULT FALSE`. Mirror in `003_retire_entity_tracking.py` (`down_revision = "002"`), including `ct_data.entities` as a documented manual step (`psql -d ct_data -c "DROP TABLE IF EXISTS entities"`).
- [x] **Step 3:** `docker compose exec -T postgres psql -U csnx -d ct_data -c "DROP TABLE IF EXISTS entities"`.
- [x] **Step 4:** `grep -rn "entity" ct_api/app ct_api/tests` → only unrelated hits (`ct_api/tests/conftest.py` fixtures referencing trackers are removed/updated).
- [x] **Verify:** `docker compose up -d --build ct-api` healthy; `GET /api/v1/entity-trackers` → 404; `ct_api` tests green.

### Task 7: remove the Config UI pages

**Files:** `ct_config/src/App.tsx`, `ct_config/src/components/layout/Sidebar.tsx`, the six `entityTracker*` files/folders

- [x] **Step 1:** Delete the routes (`entity-trackers`, `/new`, `/:id`) and the "Entities" sidebar entry; `git rm -r` the api/hook/schema/type/component/page files.
- [x] **Verify:** `npm run build` clean (TypeScript will flag any dangling import); `docker compose up -d --build ct-config`.

### Task 8: seeds and docs

**Files:** `postgres/seed/ct_config.sql`, `postgres/seed/manifest.txt`, `docs/architecture-containers.html`, `docs/docker-services.md`, `docs/architecture.md`, `README.md`, `CLAUDE.md`

- [x] **Step 1:** The committed seed now describes tables that no longer exist. Regenerate it from the **container** (Cloud SQL is no longer the source): `docker compose exec -T postgres pg_dump -U csnx -d ct_config --no-owner --no-privileges --exclude-table-data=public.connections > postgres/seed/ct_config.sql`, same for `ct_data`, and rebuild `manifest.txt` with the count query from `scripts/pg_dump_cloud.sh`. Add `scripts/pg_dump_local.sh` doing exactly this so the seeds can always be refreshed from the running container.
- [x] **Step 2:** Docs: 13 containers (drop the two cards and their arrows in `architecture-containers.html`); "Measures" wording; `ct_data` = feed tables only; lifecycle views section pointing at `clickhouse/views/`.
- [x] **Verify:** `docker compose down postgres && docker volume rm control-tower-poc_pgdata && docker compose up -d` restores cleanly from the new seeds; `scripts/pg_verify.py` PASS.

---

## Phase 3 — Lifecycle views in ClickHouse

### Task 9: views folder and apply script

**Files:** `clickhouse/views/README.md`, `clickhouse/views/ct_master.v_task_cycle_times.sql`, `clickhouse/views/ct_events.v_pr_lifecycle.sql`, `scripts/ch_apply_views.sh`

- [x] **Step 1:** The two view definitions from the spec (decision 6), one per file, `CREATE OR REPLACE VIEW`, database-qualified. README: naming (`<db>.<view>.sql`), idempotency, "apply after any replica or event-type change that adds columns".
- [x] **Step 2: `ch_apply_views.sh`:**
  ```bash
  #!/usr/bin/env bash
  set -euo pipefail
  cd "$(dirname "$0")/.."
  for f in clickhouse/views/*.sql; do
    echo "applying $f"
    docker compose exec -T clickhouse clickhouse client --user ct --password ct_local_pw --multiquery < "$f"
  done
  ```
- [x] **Step 3:** Run it. `SELECT count(), avg(cycle_seconds) FROM ct_master.v_task_cycle_times` returns rows with non-negative durations; `SELECT count() FROM ct_events.v_pr_lifecycle` returns 0 today (no events yet) without error.
- [x] **Step 4:** Add a Config UI note? No — views are a developer artefact for now; document the pattern in `docs/architecture.md`.
- [x] **Verify:** Re-running the script is a no-op (`CREATE OR REPLACE`).

---

## Phase 4 — Pre-aggregation (optional; gated on D4 / measured latency)

### Task 10: `measure_<id>` refreshable rollups owned by `ct-writer`

**Files:** `ct_writer/measures.py`, `ct_writer/loader.py`, `ct_writer/service.py`, `ct_writer/tests/test_measures.py`, `ct_api/app/metrics/sql.py`, `ct_api/app/api/routes/values.py`, UI toggle

- [ ] **Step 1:** `loader.py` also fetches `/accumulators` and exposes those with `preaggregate = true`.
- [ ] **Step 2:** `measures.py`: `build_measure_ddl(acc, event_type_fields) -> [CREATE TABLE AggregatingMergeTree, CREATE MATERIALIZED VIEW … REFRESH EVERY 1 MINUTE TO … AS SELECT toStartOfHour(timestamp) AS bucket, <group_by slugs>, <agg>State(...) FROM <type>_raw FINAL GROUP BY ALL]` — one `UNION ALL` branch per event source; state function by type (`sumState`, `countState`, `avgState`, `minState`, `maxState`, `argMaxState`, `uniqExactState`). Group-by columns `Nullable` with `allow_nullable_key = 1`.
- [ ] **Step 3:** `Orchestrator.reconcile` ensures measures like it ensures event-type tables; drops nothing automatically.
- [ ] **Step 4:** `sql.py`: when `bucket` and `window` are whole hours and the measure is flagged, read `<agg>Merge(...)` from `measure_<id>` grouped by `bucket` (and `g`); otherwise unchanged. `values.py` passes the flag.
- [ ] **Step 5:** Tests: DDL text per type; hour-alignment rule; `sql.py` chooses the rollup only when allowed.
- [ ] **Verify:** Flag `pick_qty`, wait one refresh, compare `/values` from rollup vs `_raw` for the same window — identical to the row.

---

## Out of scope for this plan

- A UI for lifecycle views (they are SQL files for now).
- Removing `ct_data` itself; `ct-batch`'s Postgres sink still targets it.
- Exactly-once inserts in `ct-writer` (which would make ordinary MVs safe); the refreshable design does not need it.

---

## Implementation record (2026-09-13)

Phases 1-3 done. `ct-accumulator` and `ct-entity` removed (containers, source trees, compose blocks); `ct_data.accumulator_values` and `ct_data.entities` dropped after a backup; `ct_config` entity tables dropped by the lifespan; entity API routes, models, schemas and Config UI pages removed; `accumulators.preaggregate` added; the two dead `event_type` filters cleared; three broken metrics deleted (3 remain, all valid). `ct_api` suite: 162 passed incl. 20 new predicate/formula tests. Seeds regenerated from the container with `scripts/pg_dump_local.sh` (VERIFY PASS). Lifecycle views applied: `ct_master.v_task_cycle_times` (221,842 rows), `ct_events.v_pr_lifecycle` (0 rows -- no PR events yet).

Findings while doing it:

- **Event-type field types disagree across types.** `PR` is `number` on *PR Booked* and *PR Arrived* but `string` on *Pallet Received*, so the columns are `Float64` vs `String` and a naive join fails. The view normalises all three to the string form of the integer. Worth aligning the event-type definitions (the field is an integer everywhere in DB2).
- **Source data quality visible through `v_task_cycle_times`:** 8,374 tasks start before they are ready (negative `wait_seconds`) and at least one completes in 2027. The view reports what the replica holds; consumers should filter or flag, not the view.
- `ct_data` is now empty of tables until a Postgres-targeted feed runs.
