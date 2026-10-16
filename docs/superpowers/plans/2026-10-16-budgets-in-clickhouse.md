# Budgets as Measures — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is decisions; Phases 1–5 deliver budgets end to end; Phase 6 is the pilot reconciliation.

**Goal:** Let Clicks key in or upload budgets and capacities (picks per day per warehouse, received pallets, pick capacity, …) in the Config UI, store them in `ct_config.budgets`, mirror them to ClickHouse `ct_plan.budget_values`, and expose them as `ct_reporting.dv_budget`. That makes a budget an ordinary measure (`budget_picks`), and a comparison an ordinary metric (`picks_vs_budget_pct`). `GET /values`, the formula engine, the DAX export and Beacon do not change.

**Architecture:** No new services. ct-api gains a `budgets` model, routes and a sync module that pushes every saved row to ClickHouse as `ct_metric_builder`, on the server the measures are built on (metric design D9). The reporting build gains `dv_budget` in step 40. ct-config gets a Budgets page group. The tenant row policy and the nightly isolation check are extended to `ct_plan`.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy async / pytest (ct-api), ClickHouse 26.x (ReplacingMergeTree with `is_deleted`, row policies), React 19 + TypeScript + TanStack Query + Vitest (ct-config).

**Spec:** `docs/superpowers/specs/2026-10-16-budgets-in-clickhouse-design.md`

**Revision history**

| Date | Change |
|---|---|
| 2026-10-16 | First version, with the spec review below applied. |
| 2026-10-16 | Built (Phases 1-5). Task 2.1: the ct-api image's build context is `ct_api/`, so the table DDL is a constant in `ct_api/app/budgets/ddl.py` and served at `GET /api/v1/budgets/ddl`; there is no `clickhouse/plan/` file. `DROP ROW POLICY` added to the builder's policy rights (`OR REPLACE` needs it, found with #33). The access file's `REVOKE ALL` also drops step 70's grants, so step 70 `admin` runs after it. `budget_row_count` became `is_period_first_day`. Phase 6 (pilot) is still to run. |

**Checked against the code and the running stack on 2026-10-16:** ClickHouse 26.9.1.1207 locally. The measure builder targets the designated event connection (Cloud), where `ct_admin` and the row policies live; the local server has neither. Alembic head is `015_tenant_readers`, so `016` is free. ct-api creates tables with `create_all` and adds columns through the idempotent `ALTER … IF NOT EXISTS` list in `app/main.py` lifespan; the Alembic files are the record. One tenant (`1`, Clicks, `Africa/Johannesburg`) with one company (`CLICK`). Measures that exist: `picks_shippers` (live, `dv_assignment`, 1h, breakdowns `warehouse`, `section`, `employee`), `pick_units` (error), `plan_pick_shippers` (error). There are **no** `received_pallets`, `received_cases` or `picks_units` measures. `reporting_40_curated_views.sql` holds 19 `dv_` views, and the working tree has **uncommitted edits** to it and to step 90 (the `dv_planned_shipment_line` shipper rework of 15 Oct).

---

## Design review — amendments this plan assumes

The design is right: a budget as a measure keeps one path for every number, and Postgres as the master copy is consistent with the rest of `ct_config`. These are the places where the code, the data or ClickHouse disagree with the document, or where it leaves a gap that would come up during the build. None of them changes the architecture.

| # | Finding | Resolution carried into the plan |
|---|---|---|
| **B1** | **The month spread loses value to rounding.** `Decimal(18,4) / 31` truncates to 4 places. Verified on the server: 1000 spread over October sums back to **999.998**, so Phase 6's reconciliation against the keyed value would fail. Days and weeks are affected too (100 / 7). | Each day gets the truncated slice and the **last day of the period gets the remainder**: `v - slice * (n_days - 1)`. Verified: Feb 1000, Oct 1000, week 100 and day 7.5 all sum back exactly, and the type stays `Decimal(18,4)`. |
| **B2** | **The spread depends on `dv_calendar`**, which ends on 2031-12-31, so a budget after that silently disappears. The join is also an inequality join. It works on 26.9 locally but is unverified on Cloud. | `dv_budget` generates the days itself with `arrayJoin(range(n_days))`. That removes the join, the date limit, and the dependency of step 40 on step 30. |
| **B3** | **The breakdown names in the spec's measure table do not match the existing measures.** `picks_shippers` exposes `warehouse` and `section` (`{"field": "warehouse_code", "as": "warehouse"}`). A budget measure with breakdowns `warehouse_code`, `section_code` would conform to different names, and `picks_vs_budget_pct` grouped by warehouse would not line up. | The budget measures use the same conformed names: `facility_code → facility`, `warehouse_code → warehouse`, `section_code → section`. Task 6.2 checks this. |
| **B4** | **`compare_measure_id` seeds name measures that do not exist.** `picks_units` is actually `pick_units`, and there are no `received_pallets` or `received_cases` measures yet. | Seed `pick_units`. Leave `compare_measure_id` NULL for the receiving activities until those measures exist. The column stays display-only, with no FK. |
| **B5** | **Tenant isolation does not cover `ct_plan`.** The `tenant_scope` policy and the nightly check (`app/metrics/tenant_scope.py` `SCOPED_DATABASES`) cover only `ct_master`, `ct_metric` and `ct_events`. Without a policy, a registered Power BI reader of `dv_budget` would see **every tenant's** budgets, and the nightly check would not report it. | Add `ct_plan` to `SCOPED_DATABASES`. Create the policy in `sync.ensure()` and in step 70 `policies`. Grant `CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_plan.*` to the builder, as for `ct_metric` (`OR REPLACE` needs DROP even for a new policy). |
| **B6** | **A hard delete cannot be resynced.** If the Postgres row is deleted and the ClickHouse push fails, `resync` has nothing left to push, and ClickHouse keeps a budget Postgres no longer has. That breaks D2. | Soft delete: `budgets.deleted_at`. The row stays in Postgres as a tombstone until its delete is synced, and it is excluded from every API read. A purge removes tombstones that are synced and more than 30 days old. |
| **B7** | **A PUT that changes the natural key leaves an orphan.** ClickHouse is keyed on `(tenant, company, facility, warehouse, section, activity, period_type, period_start)`. Moving a row to another warehouse or month inserts the new key and never retires the old one. | PUT may not change key columns: it returns 422 and says to delete and re-create. The UI disables the key fields on edit. That is simpler than pushing a tombstone for the old key, and it is how the house treats other natural keys. |
| **B8** | **`updated_at = now()` at push time can reorder edits.** Two quick saves pushed by two requests can arrive out of order, so the older value wins. | The ClickHouse version is the Postgres row's own `updated_at` (set in the transaction) plus a `sync_version` counter incremented on every write. `ReplacingMergeTree(sync_version, is_deleted)`. |
| **B9** | **`synced_at IS NULL` misses a re-edit of an already-synced row** if the second push fails, because `synced_at` keeps its old value. | Every write sets `synced_at = NULL` in the same transaction, and a successful push sets it to the time of the push. Resync pushes `WHERE synced_at IS NULL`, tombstones included. |
| **B10** | **Overlapping rows double count.** A month row and day rows for the same days, or a whole-warehouse row (`section_code = ''`) and section rows for the same warehouse, activity and period, both sum into `budget_picks`. | Validate on save and on bulk upload, against non-deleted rows of the same tenant, company, facility, warehouse and activity: (a) no two period types may cover the same day; (b) whole-warehouse rows and section rows may not both cover the same day. Each conflict is a 409 that names the conflicting row. The bulk upload validates the whole file first, so a file is either applied whole or not at all. |
| **B11** | **A budget edit appears up to an hour late.** Any measure a metric uses is pre-aggregated. A daily measure refreshes every 60 minutes, so a corrected budget shows on cards up to an hour later. | After a successful push, refresh the `agg_` view of every live, pre-aggregated measure with `source_view = 'dv_budget'` (`Builder.refresh_and_wait`, in the background). Its failure is logged and does not fail the request. |
| **B12** | **Grants in the spec are partly unneeded and partly missing.** `ct_metric_builder` does not need `SELECT ON ct_plan`, because `kv_` views read `dv_budget`, whose definer is the step 40 runner. `ALTER DELETE` is never used, because deletes are `is_deleted` inserts. `CREATE DATABASE` is missing. | `clickhouse/access/ct_metric_builder.sql` creates `ct_plan` (as it creates `ct_metric`) and grants `CREATE TABLE, INSERT, SELECT` and the row-policy rights on `ct_plan.*`. SELECT is needed by the resync and reconcile check, not by the views. No consumer gets anything on `ct_plan`. |
| **B13** | **Step 40 would fail on a fresh server** if it runs before ct-api has created `ct_plan.budget_values`. | The table DDL lives in one file, `clickhouse/plan/budget_values.sql`. ct-api's `ensure()` runs it, and the reporting README lists it before step 40. `CREATE … IF NOT EXISTS` makes the order harmless. |
| **B14** | **"Today" compares partial actuals with a full day's budget.** Windows include the bucket in progress (metric design D8), so at 10:00 `picks_vs_budget_pct` for today is low by design. | Accept it as "progress against today's budget", which is how `picking_pct_compl` against plan already behaves. `check_grain` already stops these metrics from being bucketed finer than a day. Recorded in Phase 0 as decision Q4. |
| **B15** | **The status code for a failed push.** The spec returns 207 when the Postgres save succeeds but the push fails. 207 is a WebDAV multi-status code, and the UI's API client treats every 2xx alike. | Return the normal 200 or 201 with `"sync": {"status": "pending", "error": "…"}` on the body. The UI shows a warning banner and offers Resync. |
| **B16** | **Field sizes.** `tenant_companies.company_code` is `String(20)`; the spec has `String(10)`. | `company_code String(20)`, with a composite FK to `tenant_companies (tenant_id, company_code)`, so an unknown company is refused by the database. |

---

## Phase 0 — Decisions

Defaults in bold. Owner: Daryl. The build starts on the defaults; only Q1 blocks anything (Phase 6).

| # | Question | Options | Default |
|---|---|---|---|
| Q1 | Who at Clicks owns the numbers (spec Open 3)? | name | **Ask Clicks before Phase 6.** Until then `updated_by` is the ct-config user. |
| Q2 | Spread by calendar days or by working days (spec D4, Open 1)? | calendar / weekday-only | **Calendar days.** A weekday spread would be a change to the `n_days` and slice expressions only. |
| Q3 | Are week budgets needed (spec Open 2)? | keep / drop | **Keep.** They cost one `multiIf` branch and one validation rule, and taking them out later is harder than leaving them in. |
| Q4 | What does "today" against budget mean (B14)? | progress against the full day / pro-rated by hour | **Progress against the full day.** |
| Q5 | Should the bulk upload replace a whole month? | upsert only / replace scope | **Upsert only** (spec). Deleting is explicit, row by row or by a filtered multi-select. |

---

## Phase 1 — Postgres model and migration

### Task 1.1 — Models

**Files:** `ct_api/app/models/budget.py` (new), `ct_api/app/models/__init__.py`

- [ ] `BudgetActivity(Base, TimestampMixin)`, table `budget_activities`: `code String(40) PK`, `display_name String(100) not null`, `unit String(20) not null`, `compare_measure_id String(100) null`, `description Text null`.
- [ ] `Budget(Base, TimestampMixin)`, table `budgets`:
  - `id String(50) PK default gen_uuid`
  - `tenant_id SmallInteger not null`, `company_code String(20) not null`, with a composite `ForeignKeyConstraint` to `tenant_companies (tenant_id, company_code)`, `ondelete RESTRICT` (B16)
  - `facility_code`, `warehouse_code String(10) not null`; `section_code String(10) not null default ''`
  - `activity_code String(40) FK budget_activities.code ondelete RESTRICT`
  - `period_type String(5)`, `period_start Date`, `budget_value Numeric(18,4)`
  - `source String(10) default 'manual'`, `notes Text`, `updated_by String(100)`
  - `sync_version BigInteger not null default 1` (B8), `synced_at timestamptz null` (B9), `deleted_at timestamptz null` (B6)
- [ ] Constraints:
  - `UniqueConstraint` on the natural key. Tombstones keep their key, so re-creating a deleted key **revives** the tombstone: the same id, `deleted_at = NULL`, `sync_version + 1`.
  - `CheckConstraint("period_type IN ('day','week','month')")`
  - A first-day-of-period check: `period_type <> 'month' OR EXTRACT(day FROM period_start) = 1`, and `period_type <> 'week' OR EXTRACT(isodow FROM period_start) = 1`
  - `CheckConstraint("source IN ('manual','upload')")`
- [ ] Register both models in `models/__init__.py` and `__all__`.

### Task 1.2 — Migration record and startup ALTERs

**Files:** `ct_api/alembic/versions/016_budgets.py` (new), `ct_api/app/main.py`

- [ ] `016_budgets.py`, `down_revision = "015_tenant_readers"`, modelled on 015: create both tables, then insert the activity seed (Task 1.3). The docstring says, as 014 and 015 do, that the running service creates the tables with `create_all` and that this file is the record.
- [ ] `create_all` makes both tables on a fresh database, so no ALTERs are needed now. Add a comment in the lifespan block naming `016` as the place future `budgets` columns go.

### Task 1.3 — Activity seed

**Files:** `ct_api/app/budgets/seed.py` (new), `ct_api/app/main.py`

- [ ] Insert-only seed, the same pattern as `app/reports/seed.py`, called from lifespan after `seed_tenants`, and non-fatal on error:

| code | display_name | unit | compare_measure_id |
|---|---|---|---|
| `picks` | Picks (shippers) | shippers | `picks_shippers` |
| `pick_units` | Picks (units) | units | `pick_units` (B4) |
| `received_pallets` | Received pallets | pallets | NULL until the measure exists |
| `received_cases` | Received cases | cases | NULL |
| `pick_capacity` | Picking capacity | shippers | `picks_shippers` |
| `receiving_capacity` | Receiving capacity | pallets | NULL |

- [ ] Test `tests/test_budget_seed.py`: the seed is idempotent, and it does not overwrite an activity edited after seeding.

---

## Phase 2 — ClickHouse table, grants, tenant scope

### Task 2.1 — One DDL file for the table

**Files:** `clickhouse/plan/budget_values.sql` (new)

- [ ] The table, with B8's version column:

```sql
CREATE TABLE IF NOT EXISTS ct_plan.budget_values
(
    tenant_id       UInt16,
    company_code    LowCardinality(String),
    facility_code   LowCardinality(String),
    warehouse_code  LowCardinality(String),
    section_code    LowCardinality(String),
    activity_code   LowCardinality(String),
    period_type     LowCardinality(String),
    period_start    Date,
    budget_value    Decimal(18, 4),
    budget_id       String,                       -- ct_config.budgets.id, for reconcile
    sync_version    UInt64,                       -- ct_config.budgets.sync_version (B8)
    is_deleted      UInt8 DEFAULT 0,
    updated_at      DateTime64(3, 'UTC')          -- ct_config.budgets.updated_at, for display
)
ENGINE = ReplacingMergeTree(sync_version, is_deleted)
ORDER BY (tenant_id, company_code, facility_code, warehouse_code, section_code,
          activity_code, period_type, period_start)
COMMENT 'Budgets keyed in by the customer. Master copy is ct_config.budgets; written only by ct-api.';
```

- [ ] The file holds this one statement, with no database creation (B12). ct-api reads it with `importlib.resources`/a path relative to the repo, which means the Dockerfile copies `clickhouse/plan/` into the image. Confirm that `ct_api/Dockerfile`'s build context allows this. If it does not, keep the DDL in `app/budgets/ddl.py` and have the reporting README point at the ct-api endpoint `GET /api/v1/budgets/ddl`, which returns it.

### Task 2.2 — Builder grants

**Files:** `clickhouse/access/ct_metric_builder.sql`

- [ ] Append the following, with a comment block in the file's style (why each right, and that no consumer gets `ct_plan`):

```sql
CREATE DATABASE IF NOT EXISTS ct_plan
COMMENT 'Budgets keyed in by the customer. Master copy is ct_config.budgets; read only through ct_reporting.dv_budget.';

-- Budgets (ct_api/app/budgets/sync.py): create the table, write rows, read them back for
-- resync and reconcile, and keep the tenant_scope row policy on it (B5, B12).
GRANT CREATE TABLE, INSERT, SELECT ON ct_plan.* TO ct_metric_builder;
GRANT CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_plan.* TO ct_metric_builder;
```

- [ ] Apply it to **both** servers: local, and Cloud (the designated event connection), with `scripts/ch_apply_access.sh`. The REVOKE ALL at the top of the file makes a re-run safe.

### Task 2.3 — Tenant scope covers `ct_plan`

**Files:** `ct_api/app/metrics/tenant_scope.py`, `scripts/clickhouse/reporting/reporting_70_tenant_scope.py`, `ct_api/tests/test_tenant_check.py`

- [ ] `SCOPED_DATABASES = ("ct_master", "ct_metric", "ct_events", "ct_plan")`.
- [ ] Step 70 discovers tables through the same list, so `policies` covers `ct_plan.budget_values`. Its ADMIN_SQL also grants `CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_plan.*`, mirroring the `ct_metric` line, so the step stays self-sufficient.
- [ ] Update the docstrings that say "ct_master, ct_metric and ct_events", and the CLAUDE.md tenant-isolation note.
- [ ] Test: with `ct_plan.budget_values` in the tables and no policy for it, `evaluate()` reports the table as missing.

### Task 2.4 — `sync.ensure()`

**Files:** `ct_api/app/budgets/sync.py` (new)

- [ ] `ensure(builder)` runs the Task 2.1 DDL, then `ddl.build_tenant_policy_ddl("ct_plan.budget_values")`. It is idempotent and memoised per builder location: clear the memo in `set_builder_location`, so a change of event connection re-ensures on the new server.
- [ ] Call it from the lifespan, after `refresh_event_clickhouse`, non-fatally, and again before the first push of each process.
- [ ] Test with the `metric_fakes` builder: the statements are issued in order, the second call is a no-op, and a location change re-runs them.

---

## Phase 3 — Write path (ct-api)

### Task 3.1 — Schemas

**Files:** `ct_api/app/schemas/budget.py` (new)

- [ ] `BudgetActivityCreate`/`Update`/`Response`. `code` matches `^[a-z][a-z0-9_]{0,39}$`, like `definition.ID_RE`.
- [ ] `BudgetCreate`:
  - `tenant_id` is optional and defaults to the caller's tenant (`app/tenancy.py` `current_scope`). Another tenant is a 403.
  - `company_code`, `facility_code`, `warehouse_code`; `section_code=""`
  - `activity_code`, `period_type: Literal["day","week","month"]`, `period_start: date`, `budget_value: Decimal` (≥ 0, at most 4 decimal places, below 10^14), `notes`
- [ ] A validator refuses a `period_start` that is not the first day of its period. The 422 message names the right date: *"month budgets start on the 1st: did you mean 2026-10-01?"*.
- [ ] `BudgetUpdate` has only `budget_value` and `notes` (B7). Any other field present is a 422 with *"delete and re-create to change warehouse, activity or period"*.
- [ ] `BudgetResponse` adds `id`, `source`, `updated_by`, `updated_at`, `synced_at`, plus the computed `period_end` and `daily_value` (shown in the list).
- [ ] `BudgetWriteResult = {"budget": BudgetResponse, "sync": {"status": "synced" | "pending", "error": str | None}}` (B15).
- [ ] `BudgetBulkRequest = {"rows": list[BudgetCreate]}` (max 5,000 rows). `BudgetBulkResult = {"created": int, "updated": int, "unchanged": int, "sync": …}`.
- [ ] Tests `tests/test_budget_schema.py`: the period-start rules for every type (including a leap-year February and a Sunday week start), the decimal limits, and PUT refusing key fields.

### Task 3.2 — Validation service

**Files:** `ct_api/app/budgets/service.py` (new)

- [ ] `validate_rows(db, tenant, rows, *, existing_id=None) -> list[Problem]`. It checks the activity exists and the company belongs to the tenant (the FK also enforces this; checking first gives a readable message). It then checks the overlap rules of **B10** against non-deleted rows *and* against the other rows in the same request. A problem is `{row_index, field, message, conflicts_with: id | None}`.
- [ ] Optional warehouse check: `(company, facility, warehouse)` exists in `ct_reporting.dv_warehouse` for the tenant, via `ch_query` and cached for 5 minutes. If ClickHouse is unreachable, warn and accept. Never block a save on ClickHouse.
- [ ] Tests `tests/test_budget_overlap.py`:
  - month against day in the same month
  - week across a month boundary against the month on each side
  - a whole-warehouse row against a section row
  - two sections (fine)
  - different activities (fine)
  - a tombstone is ignored
  - a conflict inside one bulk file

### Task 3.3 — Sync

**Files:** `ct_api/app/budgets/sync.py`

- [ ] `to_row(b: Budget) -> tuple` maps a row to the ClickHouse columns, with `is_deleted = 1 if b.deleted_at else 0`.
- [ ] `push(builder, rows) -> str | None`:
  - `ensure()`, then one `INSERT` of all rows, through `clickhouse_connect`'s `insert`. Add an `insert(table, rows, columns)` method to `ch_builder.Builder`, and to the fake.
  - Return the error text or `None`. Never raise to the caller.
- [ ] `mark_synced(db, ids_with_versions)` sets `synced_at = now()` only where `sync_version` still matches, so a write that landed during the push stays pending (B8, B9).
- [ ] `refresh_budget_measures(db, builder)` (B11) refreshes the live, pre-aggregated measures with `source_view = 'dv_budget'`. Run it with `asyncio.create_task`, `refresh_and_wait` each MV, and log failures.
- [ ] `resync(db, builder)` pushes every `synced_at IS NULL` row, tombstones included, in batches of 1,000, and returns `{pushed, failed, error}`.
- [ ] `reconcile(db, builder, tenant)` compares, per `(activity, period_type, period_start)`, the Postgres sum of non-deleted rows with `SELECT … FROM ct_plan.budget_values FINAL WHERE is_deleted = 0`. Read the table directly, not `dv_budget`, so it checks the copy and not the spread. It returns the mismatches. It is used by Phase 6 and by `GET /budgets/reconcile`.
- [ ] Tests `tests/test_budget_sync.py` with the fake builder:
  - a push maps columns and versions
  - a failed push leaves `synced_at` NULL
  - an edit during the push stays pending
  - resync includes tombstones
  - the refresh targets only `dv_budget` measures that are live and pre-aggregated

### Task 3.4 — Routes

**Files:** `ct_api/app/api/routes/budgets.py` (new), `ct_api/app/main.py`

Every write runs: validate, write in one transaction (setting `sync_version += 1`, `synced_at = NULL` and `updated_by` from the request user), commit, then `push`, then `mark_synced` on success, then the background refresh (B11).

```
GET    /api/v1/budgets              ?activity_code=&company_code=&warehouse_code=&section_code=
                                    &period_type=&from=&to=&unsynced=   (caller's tenant; tombstones hidden)
POST   /api/v1/budgets              201 BudgetWriteResult; a key that matches a tombstone revives it
GET    /api/v1/budgets/{id}
PUT    /api/v1/budgets/{id}         value and notes only (B7)
DELETE /api/v1/budgets/{id}         soft delete (B6); 200 BudgetWriteResult
POST   /api/v1/budgets/bulk         ?dry_run=  validate all, then upsert all on the natural key;
                                    source='upload'; dry_run returns the problems and writes nothing
POST   /api/v1/budgets/resync       {pushed, failed, error}
GET    /api/v1/budgets/reconcile    {ok, mismatches: [...]}
GET    /api/v1/budgets/template.csv the upload header row and two example rows
GET/POST/PUT/DELETE /api/v1/budget-activities[/{code}]
                                    DELETE is 409 while a non-deleted budget uses the code
```

- [ ] `from` and `to` select by **overlap** with `[period_start, period_end)`, not by `period_start` alone, so a month row appears in a filter on 10–20 October.
- [ ] Bulk: identical rows count as `unchanged` and do not bump `sync_version`.
- [ ] A purge of tombstones that are synced and over 30 days old runs inside `resync`. It needs no endpoint of its own.
- [ ] Register the router in `main.py`.
- [ ] Tests `tests/test_budgets_api.py`, using the existing `conftest.py` client and a fake builder:
  - CRUD round trip
  - tenant scoping (another tenant's id is a 404)
  - the overlap 409
  - PUT with a key field is a 422
  - delete then re-create revives the row
  - a bulk all-or-nothing failure writes nothing
  - a failed push returns `sync.status = pending`, and resync clears it
  - activity delete is refused while in use

---

## Phase 4 — `dv_budget` in the reporting build

**Prerequisite:** the uncommitted edits to `reporting_40_curated_views.sql` and `reporting_90_smoke_tests.sql` (the `dv_planned_shipment_line` shipper rework) are committed and merged first, or this task is rebased onto them. Both touch the same files.

### Task 4.1 — The view

**Files:** `scripts/clickhouse/reporting/reporting_40_curated_views.sql`

- [ ] Add after `dv_inventory_position`, with B1 and B2 applied:

```sql
-- dv_budget — one row per budget per calendar day (spec 2026-10-16, D3).
-- Budgets are keyed in at day, week or month grain in ct_config and copied by
-- ct-api to ct_plan.budget_values. A month row is spread over its days, a week
-- row over seven, a day row stands as it is. Each day takes the value / days
-- slice truncated to 4 places and the last day takes the remainder, so the days
-- of a period always sum to exactly what was keyed (B1). Days are generated here
-- rather than joined to dv_calendar, so no budget falls off the calendar (B2).
-- Measures on this view are daily. budget_value is additive over every
-- dimension; period_budget_value is the keyed value repeated on each day, for
-- display only, and must never be summed.
-- EXCEPTION: reads ct_plan.budget_values with FINAL. It is written by ct-api,
-- not by CDC, so it has no v_ view (as dv_inventory_position).
CREATE OR REPLACE VIEW ct_reporting.dv_budget
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    tenant_id,
    company_code,
    facility_code,
    warehouse_code,
    section_code,
    activity_code,
    period_type,
    period_start,
    period_start + day_index                       AS budget_date,
    if(day_index = n_days - 1,
       b.budget_value - slice * (n_days - 1),
       slice)                                      AS budget_value,
    b.budget_value                                 AS period_budget_value,
    toUInt8(day_index = 0)                         AS is_period_first_day
FROM
(
    SELECT
        *,
        toUInt16(multiIf(period_type = 'month', toDayOfMonth(toLastDayOfMonth(period_start)),
                         period_type = 'week',  7,
                         1))                       AS n_days,
        toDecimal64(budget_value / n_days, 4)      AS slice,
        arrayJoin(range(n_days))                   AS day_index
    FROM ct_plan.budget_values FINAL
    WHERE is_deleted = 0
) AS b;
```

- [ ] `is_period_first_day` replaces the spec's `budget_row_count`. `count()` over the view counts days, so a "number of budgets" measure is `SUM(is_period_first_day)`, which is additive and still correct.
- [ ] `budget_id`, `sync_version` and `updated_at` stay out of the view: they are copy machinery, not reporting columns.
- [ ] Update the header comment of the file (the 2026-10-05 change list) and the EXCEPTION paragraph, which now names two views.

### Task 4.2 — Smoke tests

**Files:** `scripts/clickhouse/reporting/reporting_90_smoke_tests.sql`

- [ ] The existing assertions already cover `tenant_id` and `company_code` on every `dv_` view.
- [ ] Add the following, each written so it returns zero rows when it passes, in the file's style:

```sql
-- ASSERT: dv_budget spreads exactly -- the days of every budget sum to the keyed value.
SELECT tenant_id, company_code, facility_code, warehouse_code, section_code,
       activity_code, period_type, period_start,
       sum(budget_value) AS spread, any(period_budget_value) AS keyed
FROM ct_reporting.dv_budget
GROUP BY ALL
HAVING spread != keyed;

-- ASSERT: dv_budget has one row per budget per day of its period.
SELECT period_type, period_start, count() AS days
FROM ct_reporting.dv_budget
GROUP BY tenant_id, company_code, facility_code, warehouse_code, section_code,
         activity_code, period_type, period_start
HAVING days != multiIf(period_type = 'month', toDayOfMonth(toLastDayOfMonth(period_start)),
                       period_type = 'week', 7, 1);
```

- [ ] Add a count line under the row-count section: `SELECT count() AS budget_days, sum(is_period_first_day) AS budgets FROM ct_reporting.dv_budget;`

### Task 4.3 — README and order

**Files:** `scripts/clickhouse/reporting/README.md`

- [ ] Step 40 row: "20 `dv_` business views (`dv_budget` added 16 Oct 2026)".
- [ ] Note before step 40: `ct_plan.budget_values` must exist. ct-api creates it at startup on the designated server. On a server ct-api has not reached, apply `clickhouse/access/ct_metric_builder.sql` and then `clickhouse/plan/budget_values.sql` (B13).
- [ ] Step 70 row: the policies now include `ct_plan`.

### Task 4.4 — Apply

- [ ] Run, on Cloud and locally:
  1. access SQL (Task 2.2)
  2. start ct-api (`ensure`), or apply the table file
  3. step 40
  4. step 70 `policies`, then `check`
  5. step 90
- [ ] `ct_reporting.dv_budget` appears in the measure source list (`builder.list_sources` lists every `dv_` view) with no code change. Check in the measure form.
- [ ] Add `dv_budget` to the assistant catalogue: `scripts/ai_catalog_bootstrap.py --only ct_reporting`.

---

## Phase 5 — Config UI (ct-config)

### Task 5.1 — API client and types

**Files:** `ct_config/src/api/budgets.ts`, `ct_config/src/types/budget.ts` (new)

- [ ] Typed functions for every route in Task 3.4, and TanStack Query hooks in the house pattern (see `api/metrics.ts`).

### Task 5.2 — Pages and navigation

**Files:** `ct_config/src/pages/budgets/BudgetListPage.tsx`, `BudgetCreatePage.tsx`, `BudgetEditPage.tsx`, `BudgetUploadPage.tsx`, `ct_config/src/pages/budgets/activities/ActivityListPage.tsx`, `ActivityEditPage.tsx`, `ct_config/src/App.tsx`, the layout nav (`components/layout/`)

- [ ] Routes `budgets`, `budgets/new`, `budgets/upload`, `budgets/:id`, `budgets/activities`, `budgets/activities/:code`. Add a nav entry beside Metrics.
- [ ] **List:**
  - filters for activity, warehouse, period type, from/to, and "unsynced only"
  - columns: warehouse, section ("whole warehouse" for `''`), activity, period ("Oct 2026", "w/c 12 Oct", "15 Oct"), value with unit, per day, source, updated by, and a sync badge
  - a banner with a **Resync** button when any row is unsynced
  - multi-select delete
- [ ] **Form:**
  - Warehouse picker fed by `dv_warehouse` through an existing endpoint or a new `GET /budgets/warehouses`, falling back to free text when ClickHouse is down.
  - The date picker snaps to the 1st for months and to Monday for weeks. It shows the computed end date and the per-day value as you type.
  - Key fields are read-only on edit (B7). A pending sync shows a warning.
- [ ] **Upload:**
  1. Download the template, choose a CSV, and parse it client-side for preview.
  2. Run the server validation: `POST /budgets/bulk?dry_run=true`, which returns problems without writing.
  3. List the problems per row. **Apply** is disabled until there are none.
  4. Show the created, updated and unchanged counts.
- [ ] **Activities:** a simple list and edit page. `code` is read-only after creation. `compare_measure_id` is chosen from the measures list.
- [ ] Vitest:
  - the period snapping helper
  - period labels
  - CSV parse and header validation
  - the upload page disables Apply while there are problems (mocked API, as the existing tests do)

---

## Phase 6 — Pilot and reconciliation

Run on the designated (Cloud) server, for tenant 1, company `CLICK`, one warehouse.

- [ ] **6.1** Key one month of `picks` budgets for one warehouse through the UI: one month row for the whole warehouse, plus one day override row for a different activity, to exercise both grains. Upload a second month as CSV.
- [ ] **6.2** Define the measures in the measure form:

| Measure | Source | Aggregate | Value | Time | Filter | Breakdowns (field → as) |
|---|---|---|---|---|---|---|
| `budget_picks` | dv_budget | SUM | budget_value | budget_date | `activity_code = 'picks'` | facility_code → facility, warehouse_code → warehouse, section_code → section |
| `pick_capacity` | dv_budget | SUM | budget_value | budget_date | `activity_code = 'pick_capacity'` | facility_code → facility, warehouse_code → warehouse, section_code → section |
| `budget_received_pallets` | dv_budget | SUM | budget_value | budget_date | `activity_code = 'received_pallets'` | facility_code → facility, warehouse_code → warehouse |

  The `as` names match `picks_shippers` (B3). Confirm that the build is `live`, that the detail level comes out as `1d` (a Date time column), and that `GET /accumulators/budget_picks/reconcile` passes.

- [ ] **6.3** Metric `picks_vs_budget_pct = IF(budget_picks > 0, picks_shippers / budget_picks * 100, 0)`. Thresholds come from Clicks. Bind it to a Beacon card: "Last 30d · daily", grouped by warehouse.
- [ ] **6.4** Reconcile:
  - (a) `GET /budgets/reconcile` reports no mismatches.
  - (b) Step 90's spread assertions return no rows.
  - (c) `/values` for `budget_picks` over the keyed month, `bucket=1M` or summing the daily series, equals the keyed value to 4 places.
  - (d) The card's denominator for one day equals keyed / days (or the remainder on the last day).
- [ ] **6.5** Latency (B11): edit the month's value and confirm the card reflects it within a minute, not after the hourly refresh.
- [ ] **6.6** Isolation (B5): read `dv_budget` as a registered test reader (`test_analyst` mapped to tenant 1) and as an unmapped one. They should see one tenant and nothing, respectively. `POST /tenants/policy-check` should come back clean.
- [ ] **6.7** Failure path: point the builder at an unreachable host (or stop the local ClickHouse in a local run), save a budget, and confirm `sync.status = pending`. Restore the host, Resync, and the row is synced.
- [ ] `received_pallets_vs_budget_pct` (M-035) waits for a `received_pallets` measure. It is not part of this plan, so record it as a follow-up.

---

## Delivery

- One branch from up-to-date `main`: `feat/budgets-as-measures`. One PR, targeting `main`, after the `dv_planned_shipment_line` work is merged (Phase 4 prerequisite). Docker images build from the checkout, so rebuild `ct-api` and `ct-config` with `--no-deps` from the branch for the pilot.
- Docs to update in the same PR:
  - the spec's status ("accepted, amended by plan B1–B16")
  - `CLAUDE.md`: a short **Budgets** note beside the measure-views note (table, sync, `ct_plan` in tenant scope, where the DDL lives)
  - `docs/ct-query-api.md` only if ct-query should expose `dv_budget`. It does not by default.

## Estimate

| Phase | Days |
|---|---|
| 1 Model and migration | 0.5 |
| 2 ClickHouse table, grants, tenant scope | 0.5 |
| 3 Write path (validation, sync, routes, tests) | 1.5 |
| 4 `dv_budget`, smoke tests, apply | 0.5 |
| 5 Config UI | 1.5 |
| 6 Pilot and reconciliation | 0.5 |
| **Total** | **≈ 5 days** |

The spec's three days did not include the overlap validation (B10), the soft-delete and versioned sync (B6–B9), the tenant scope (B5), or the upload dry-run.

## Risks

| Risk | Mitigation |
|---|---|
| ct-api cannot read `clickhouse/plan/` inside its image (Task 2.1). | Fall back to the DDL as a Python constant served at `GET /budgets/ddl`. Decide in Task 2.1, not later. |
| The overlap rules turn out too strict for how Clicks actually key budgets (for example, a monthly figure plus a correction for one day). | The rules are in one function. Relax them to "day rows override the spread" only if Clicks ask, which would be a view change: an anti-join on day rows. |
| Pre-aggregated refresh after each save (B11) causes refresh storms during a big upload. | Bulk triggers one refresh per affected measure after the whole file, not per row. Refreshes are fire-and-forget. |
| Budgets for a warehouse that `dv_warehouse` does not know (a new site). | The warehouse check warns and does not block (Task 3.2). |
