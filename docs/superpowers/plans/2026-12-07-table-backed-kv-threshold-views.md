# Table-backed `kv__` support views — Implementation Plan

**Goal:** `ct_reporting.kv__thresholds` and `ct_reporting.kv__metrics` read ClickHouse tables in `ct_plan` instead of carrying their rows as `VALUES` literals inside the view definition. ct-api fills those tables from `ct_config` on every metric or measure change, as a whole set per update, versioned by `sync_version`. View names, columns, types and row contents do not change, so Power BI, ct-odata and the DAX export need no change.

**Architecture:** No new services. Three new `ct_plan` tables beside `budget_values` and `parameter_values`; two new modules in `ct_api/app/metrics/` following `app/parameters/{ddl,sync}.py`; `catalog.regenerate()` pushes a set instead of rewriting two views; a `tenant_scope` row policy variant on `metric_thresholds` that keeps the `tenant_id = 0` default rows visible to every reader.

**Tech stack:** Python 3.12 / FastAPI / SQLAlchemy async / pytest (ct-api), ClickHouse 26.x (MergeTree, SQL SECURITY DEFINER views, row policies), Houseplant migrations.

**Spec:** the Claude doc *Spec: Table-backed kv__thresholds and kv__metrics* (7 Dec 2026) — <https://claude.ai/artifact/85JeCfrCdSxUVCwxYhXHS2>. Copy it into `docs/superpowers/specs/2026-12-07-table-backed-kv-threshold-views-design.md` as Task 0.1 so the repo holds the design of record.

**Checked against the code on 2026-12-07** (branch `main`, working tree dirty — see R1).

**Revision history**

| Date | Change |
|---|---|
| 2026-12-07 | First version, with the design review below applied. |
| 2026-12-07 | Phases 1–5 built on `feat/table-backed-kv-support-views`. Four things the plan did not foresee, all small: **(a)** the three table `COMMENT`s copied the spec's `ct_config.metrics; written only by ct-api` — Houseplant splits a migration on every `;`, one inside a string included, so the thresholds comment is a full stop now; **(b)** `app/schema/sqltext.py` counted `CREATE ROW POLICY OR REPLACE` as not idempotent, because its matcher only knew `CREATE OR REPLACE <kind>` — fixed, otherwise every migration carrying a policy warns for ever; **(c)** bootstrap runs against a target's own client, which had no `insert`, so `TargetClient.insert` was added beside `command` and `query`; **(d)** `push()` gained `ensure_tables=False` for bootstrap, which has already built the tables from their files and must not mark the *builder's* server as ensured. Phase 6 (rollout) has not run: it writes to the server Power BI reads. |
| 2026-12-08 | The migration was put through the schema manager instead of being hand-written: change *measure_catalog for kv__catalog* (`20261208003805_measure_catalog_for_kv_catalog.yml`), two entries — `measure_catalog` create, `metric_sync_log` replace with the two `ALTER`s — proposed, validated and submitted. The hand-written `20261207103000` file was deleted: never applied anywhere, and the tool authors the file. **Approval and apply are still to do**, on the reference target `Clickhouse-Cloud` only: `ClickHouse Cloud Dev` and `clickhouse-local` have none of the `ct_plan` metric tables and all three `kv__` views there are still `VALUES`-backed, so the migration would fail on them (`ALTER` on a table that is not there) and nothing would fill the tables anyway. Until it is applied, `table:ct_plan.metric_sync_log` stays in `drifted_hand`: the column and comment were added on Cloud by hand, and only an apply re-baselines the expected hash. |
| 2026-12-07 | Phase 7 rollout. `ensure_statements()` first carried the `ALTER` as well, and startup failed with *ct_metric_builder: Not enough privileges … ALTER ADD COLUMN(catalog_rows) ON ct_plan.metric_sync_log*: the builder has `CREATE TABLE, INSERT, SELECT` on `ct_plan` and nothing more (`clickhouse/access/ct_metric_builder.sql`), which is also why old sets are never removed (Open 3). So ct-api creates only, and the `ALTER` lives in the migration, which runs as the target's own admin user — the same split the `parameter_values` reshape uses. The column was added on Cloud as `default` before the second deploy, since no migration has been applied there yet (the ledger's newest version is 20261113195917). A server left on the five-column table and a new ct-api would fail every push and raise the `metric-sync` alert until the migration runs. |
| 2026-12-07 | Phase 7 built: `kv__catalog` is table-backed too (`ct_plan.measure_catalog`), written in the same update and under the same `metric_sync_log`, so all three views switch over together. `metric_sync_log` gained `catalog_rows`; because ct-api had already created the table on both servers, the migration carries `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` and `MODIFY COMMENT` beside the `CREATE`. `catalog.lit()` and `_values_view()` are gone — nothing built a `VALUES` view any more. A8 and spec Open 1 are closed. |
| 2026-12-07 | Phase 6 run on the Cloud target (`Clickhouse-Cloud`, the designated event connection). One real gap found: startup pushed the rows but never ran the view statements, so both views still held their `VALUES` after the first deploy (`still_values` was 1). The startup step now calls `catalog.regenerate()` instead of `push_from_db()` — the same work a metric save does, so a restart also brings an older server over and records the hashes. After the second deploy: `still_values` 0 on both, `kv__thresholds` byte-identical to the before capture (5 rows), `kv__metrics` identical in 52 of 53 rows (`scratch_pct.updated_at` moved, because the threshold round-trip edited it). Schema check: `drifted_generated` empty, no new object in any problem list, `tenant_table_without_policy` and `metric_sync_orphan_view` both pass. Step 8 (Power BI refresh) was skipped by Daryl: the view's columns, types and rows are unchanged and the DAX reads the same names, so there was nothing a refresh could show that the row comparison had not. Worth a look the next time a report using a status measure is opened. |

---

## Design review — amendments this plan assumes

The design is right: the rows belong in a table, a whole set per update is the correct shape for ~55 rows, and the log row as the last write gives readers an atomic switch. These are the places where the spec and the code disagree, or where the spec leaves a gap the build would hit. None of them changes the architecture.

| # | Finding | Resolution carried into the plan |
|---|---|---|
| **A1** | **`ct_plan` tables are hand objects, not `SERVICE_TABLES`.** The spec says to add the three tables to `SERVICE_TABLES` in `app/schema/registry.py`. That list is only `ct_events.events` and `ct_master.api_audit_log` — tables whose DDL lives in another service. `budget_values` and `parameter_values` are registered as **hand objects**, one file each under `clickhouse/schema/ct_plan/table/`. Registering the new tables as service objects would double-register them against those files. | Three files under `clickhouse/schema/ct_plan/table/` (`metric_thresholds.sql`, `metric_definitions.sql`, `metric_sync_log.sql`), picked up by `registry.hand_objects()`, plus one Houseplant migration. No `SERVICE_TABLES` entry. |
| **A2** | **`metric_definitions` and `metric_sync_log` have no `tenant_id`, but the registry would still want a policy on them.** `registry.tenant_policies()` asks for a `tenant_scope` policy on *every* table in a scoped database (`ct_plan` is one) except those in `_UNTENANTED`, which is derived from `SERVICE_TABLES`. Two tables with no `tenant_id` column would be reported as missing a policy for ever. | Lift the exclusion out of `SERVICE_TABLES` into its own constant, `UNTENANTED_TABLES`, seeded from the current service rows plus `("ct_plan", "metric_definitions")` and `("ct_plan", "metric_sync_log")`. `_UNTENANTED` is built from it. |
| **A3** | **The `OR tenant_id = 0` variant must live in `build_tenant_policy_ddl`, not in an option its callers pass.** The spec adds an option used "for `metric_thresholds` only" and changes `app/schema/generators/tenant_scope.py`. But the policy DDL is built from a table name in five places — `generators/tenant_scope.py`, `scripts/clickhouse/reporting/reporting_70_tenant_scope.py` (`policy_sql`), `app/schema/snapshot.py`, `app/schema/bootstrap.py` and `app/metrics/builder.py` — and every one of them discovers the table list from ClickHouse, so none of them can know to pass the option. Any caller that missed it would write the standard rule and hide the default rows, and the schema check would then see drift on each run. | A module constant in `app/metrics/ddl.py`, `TENANT_POLICY_PUBLIC_ROW_TABLES = {"ct_plan.metric_thresholds"}`, read by `build_tenant_policy_ddl()` itself. Every caller is correct without changing. No signature change. |
| **A4** | **Five callers reach `regenerate()`, not two.** The spec says "the two direct callers found are `api/routes/accumulators.py` and `schema/build.py`". `app/metrics/builder.py` calls it three more times (lines 279, 338, 354), which is the path a **metric save** actually takes (`routes/metrics.py` → `mb.rebuild_changed_modes`). | Put `support_sync.push()` **inside** `catalog.regenerate()`, as the spec's code table already does. Then no call site changes and all five triggers are covered. Task 3.2 asserts this with a test that saves a metric through the API. |
| **A5** | **Before the first push the views return no rows, and the smoke test asserts rows.** `max(sync_version)` over an empty log is `0`, which matches no row. `app/schema/smoke.py` and `reporting_60_metrics.py` check `kv__thresholds` / `kv__metrics`. On a bootstrapped server the views would be created before the first push. | The two views declare `depends_on` the three tables in `registry.generated_objects()`, so `ordered_objects()` creates the tables first; `bootstrap.py` runs one `push()` after the tables and before the smoke step. Startup does `ensure()` then `push()` before the smoke path is reachable. |
| **A6** | **`sync_version` as epoch milliseconds can repeat or go backwards.** Two pushes in the same millisecond, or a clock step, would make a later set invisible or interleave two sets. | `push()` reads `max(sync_version)` from the log it is about to write and uses `max(now_ms, last + 1)`. It reads that value anyway for the checksum, so this costs nothing. |
| **A7** | **The reader change is real but narrow.** Today neither view has a policy, so every registered reader sees every tenant's company overrides. After this a reader registered to tenant 1 sees `tenant_id = 0` rows plus tenant 1 overrides; an unregistered reader sees the `tenant_id = 0` rows only. `ct_odata_reader` is registered to tenant 1, and `default` / `ct_metric_builder` / `ct_ai` are service users, so ct-api, ct-odata and the assistant are unaffected. | Accepted (spec Open 4). Called out in the rollout so a Power BI account that is **not** registered is noticed: it keeps the default thresholds and silently loses company overrides. Task 6.4 checks the registered readers before deploying to Cloud. |
| **A8** | **`kv__catalog` stays `VALUES`-backed, so the schema-check benefit is partial.** `regenerate()` still rewrites `kv__catalog` on every save and re-records its hash, and `kv__status` reads `kv__catalog`. The spec's stated fix — "the view definitions stop changing on every metric save" — only reaches two of the four. | Keep the scope at two views (the request). Add Phase 7 as an optional follow-up for `ct_plan.measure_catalog` (spec Open 1); it is the same three modules with one table. Say plainly in the rollout note that `kv__catalog` still changes on every save. |
| **A9** | **The test fake has no `insert`.** `ct_api/tests/metric_fakes.py` `_Builder` has `command`, `query` and `refresh_and_wait` only; `app/parameters/sync.py` and the new `push()` use `builder.insert(table, rows, columns)`. | Add `insert()` to `_Builder`, recording rows into `FakeClickHouse`, and a `query` stub that answers the `max(sync_version)` / `content_hash` read. One change, used by every new test. |
| **A10** | **A Houseplant migration is needed, not just the files.** The hand files are the design of record, but other targets (ClickHouse Cloud) are brought forward by `clickhouse/ch/migrations/`. `ensure()` at startup covers the container; Cloud needs the migration, as budgets and parameters did. | Task 2.3 writes one migration, `<version>_metric_support_tables.yml`, with a non-empty `down` that drops the three tables. Both the migration and the three object files are committed together. |
| **A11** | **`ct_metric_builder` has no `DROP TABLE` on `ct_plan`.** The spec already notes this for rollback. The migration's `down` therefore cannot be applied by the builder either. | The `down` is written and validated, and the rollback step says it runs as a ClickHouse admin, not through Houseplant's builder credentials. Noted in the migration's comment. |

---

## Phase 0 — Decisions

Defaults in bold; the build starts on them. Only Q3 blocks anything (Phase 6 on Cloud).

| # | Question | Default |
|---|---|---|
| Q1 | Move `kv__catalog` to a table in the same change (spec Open 1)? | **No.** Phase 7, after the two views are proven. |
| Q2 | Keep every past set, or prune (spec Open 3)? | **Keep every set.** ~55 rows an update, and `ct_metric_builder` has no DELETE on `ct_plan`. |
| Q3 | Do all Power BI / analyst accounts that read `kv__thresholds` have a tenant in `ct_admin.tenant_users` (A7)? | **Check before the Cloud deploy** (Task 6.4). Today there is one tenant, so no reader should lose a row it uses. |
| Q4 | Raise a Jira ticket (spec Open 6)? | **Not raised.** Daryl's call. |

---

## Phase 1 — Spec of record and a clean base

- [x] **1.1** Copy the Claude doc into `docs/superpowers/specs/2026-12-07-table-backed-kv-threshold-views-design.md`, with the amendments table above as a "Review" section.
- [x] **1.2** Branch `feat/table-backed-kv-support-views` off `main`. The working tree has uncommitted edits (R1): commit or stash them first so the branch starts clean.

## Phase 2 — The ClickHouse objects

- [x] **2.1** `ct_api/app/metrics/support_ddl.py` (new), laid out like `app/budgets/ddl.py`:
      `THRESHOLDS_TABLE`, `DEFINITIONS_TABLE`, `LOG_TABLE` (all `ct_plan.*`), the three `CREATE TABLE IF NOT EXISTS` constants exactly as the spec writes them, the three `COLUMNS` tuples (the data columns are `catalog._THRESHOLD_COLUMNS` / `_METRIC_COLUMNS` with `sync_version` first — derive them from those lists so the two cannot drift), the two fixed `CREATE OR REPLACE VIEW` constants, and `ensure_statements()` returning the three tables + `build_tenant_policy_ddl(THRESHOLDS_TABLE)`.
- [x] **2.2** Three hand-object files under `clickhouse/schema/ct_plan/table/` with the `-- object:` / `-- kind:` headers, matching `parameter_values.sql`'s style and the DDL in 2.1 (A1).
- [x] **2.3** One Houseplant migration `clickhouse/ch/migrations/<version>_metric_support_tables.yml`: `up` creates the three tables and the row policy, `down` drops them (A10, A11). Follow `clickhouse/ch/README.md` (doubled braces, no `;` in strings, no comments, non-empty `down`).
- [x] **2.4** `app/metrics/ddl.py`: add `TENANT_POLICY_PUBLIC_ROW_TABLES = {"ct_plan.metric_thresholds"}` and make `build_tenant_policy_ddl()` append ` OR tenant_id = 0` to the predicate for a table in that set (A3). Extend `ct_api/tests/test_metric_ddl.py` with both shapes.

## Phase 3 — The sync module

- [x] **3.1** `ct_api/app/metrics/support_sync.py` (new), laid out like `app/parameters/sync.py`:
      - `ensure(builder)` — per-server, keyed on `ch_builder.builder_location_key()`, with `forget_ensured()`.
      - `content_hash(threshold_rows, metric_rows)` — SHA-256 over the rows in insert order, values rendered with `catalog.lit()` so the hash is stable across types.
      - `push(builder, thresholds, metrics)` — `ensure`, read `max(sync_version)` and the newest `content_hash` from the log, skip if unchanged, else `sync_version = max(now_ms, last + 1)` (A6), insert thresholds, insert definitions, insert the log row **last**. Returns `{"written": bool, "sync_version": int|None, "error": str|None}`; never raises.
      - `resync(db, builder)` — build the rows from Postgres and call `push`.
      - `compare(db, builder)` — the nightly check: rows it would write vs the newest set in ClickHouse; returns the same shape as `app/odata/check.py`'s result.
- [x] **3.2** `app/metrics/catalog.py`: `build_thresholds_sql()` and `build_metrics_sql()` return the fixed view definitions from `support_ddl`; `regenerate()` calls `support_sync.push()` with `threshold_rows(metrics)` / `metric_rows(metrics, measures)` before issuing the (now constant) view statements. `threshold_rows()`, `metric_rows()`, `kv__catalog` and `kv__status` are untouched. Covers all five triggers (A4).
- [x] **3.3** Failure recording: a failed push writes `{at, error}` to an `AppSetting` (`metric_sync_result`) and raises the Beacon alert `metric-sync`; a successful push clears it. Reuse the shape of `app/odata/check.py` — a small `app/metrics/support_check.py`, or a `record()` in `support_sync.py`.
- [x] **3.4** `POST /api/v1/metrics/resync` in `app/api/routes/metrics.py`, returning `push`'s result.

## Phase 4 — Startup, nightly check and bootstrap

- [x] **4.1** `app/main.py` lifespan: after the parameters step, a `_metric_support()` step under `_bounded_startup_step` that runs `support_sync.ensure(Builder())` then `support_sync.resync(session, Builder())`. This also catches a Postgres change made while ct-api was down.
- [x] **4.2** Nightly: run `support_sync.compare()` on the schema-check schedule (`CT_SCHEMA_CHECK_AT`, 02:45) and record its result through 3.3.
- [x] **4.3** `app/schema/registry.py`: `UNTENANTED_TABLES` (A2); the two `kv__` views gain `depends_on` the three tables (A5).
- [x] **4.4** `app/schema/bootstrap.py`: the three tables come from the hand files in dependency order (no code change expected — confirm), then one `push()` before the smoke step (A5).
- [x] **4.5** `app/schema/smoke.py`: for `kv__thresholds` and `kv__metrics`, assert the row count equals `threshold_rows` / `metric_rows` in the newest `metric_sync_log` row.
- [x] **4.6** `clickhouse/schema/invariants.sql`: new invariant `metric_sync_orphan_view` — a `kv__thresholds` or `kv__metrics` definition that still contains `VALUES`.
- [x] **4.7** `scripts/clickhouse/reporting/reporting_60_metrics.py`: its `check` accepts the new definitions.

## Phase 5 — Tests

- [x] **5.1** `ct_api/tests/metric_fakes.py`: `_Builder.insert()` and a `query` stub for the log read (A9).
- [x] **5.2** Extend `test_metric_catalog.py`, `test_metric_thresholds.py`, `test_company_thresholds.py` with the spec's table, case for case: first update on empty tables; update with no change (nothing written, `resync` says so); threshold changed (new set, old set still present); threshold removed; metric deleted; company override added; every metric without thresholds; `metric_definitions` insert fails (no log row, previous set stands, failure recorded, alert raised); next update clears the alert; unparseable threshold left out with a warning.
- [x] **5.3** Row-policy tests in `test_metric_ddl.py`: the predicate for `metric_thresholds` contains `OR tenant_id = 0`; the predicate for `budget_values` does not.
- [x] **5.4** `test_schema_check.py`: the three tables and the one policy are wanted exactly once, and `metric_definitions` / `metric_sync_log` are not asked for a policy.
- [x] **5.5** Existing suites still pass: `ct_odata/tests/test_catalog.py`, `test_edm.py`, `test_metric_dax.py`, the schema-manager suites.

## Phase 6 — Rollout

Development container first, then ClickHouse Cloud.

- [x] **6.1** Save the current rows: `SELECT * FROM ct_reporting.kv__thresholds ORDER BY metric_id, tenant_id, company_code` and `SELECT * FROM ct_reporting.kv__metrics ORDER BY metric_id`.
- [x] **6.2** `docker compose up -d --build ct-api`. Check `SELECT sync_version, pushed_at, threshold_rows, metric_rows FROM ct_plan.metric_sync_log ORDER BY sync_version DESC LIMIT 5`.
- [x] **6.3** Re-run 6.1's queries — the rows must be identical. Then `SELECT name, position(create_table_query, 'VALUES') > 0 AS still_values FROM system.tables WHERE database = 'ct_reporting' AND name IN ('kv__thresholds', 'kv__metrics')` — `still_values` must be `0` on both.
- [x] **6.4** Before Cloud: list the readers of `kv__thresholds` and confirm each is in `ct_admin.tenant_users` (A7, Q3). Register any that is not with `PUT /api/v1/tenants/readers/{user}`.
- [x] **6.5** ct-config → Schema → Check now on both targets: the three tables, the policy and the two views show no drift and no missing policy.
- [x] **6.6** Change one threshold in ct-config, save, confirm `kv__thresholds` shows it and the log has one more row. Change it back.
- [x] **6.7** Refresh one Power BI report that uses a status measure — the colours must be unchanged.
- [x] **6.8** Update the "Measure views (`kv_`)" note in `CLAUDE.md` and `docs/` to say which views read `ct_plan` tables (A8; all three of them after Phase 7).

**Rollback:** deploy the previous ct-api image, `POST /api/v1/accumulators/build` to rewrite both views with the values inside them, then drop the three tables as a ClickHouse admin. Postgres is the master copy throughout, so nothing is lost.

## Phase 7 — `kv__catalog` too (built 2026-12-07)

- [x] **7.1** `ct_plan.measure_catalog` (spec Open 1, A8): the same shape as the other two, `ORDER BY (sync_version, measure_id)`, no `tenant_id` so no policy — `UNTENANTED_TABLES` instead. `support_ddl.CATALOG_COLUMNS` is the one list the table DDL and the view's `SELECT` are both built from, lifted out of `catalog._CATALOG_COLUMNS`.
- [x] **7.2** One update writes all three sets under one `metric_sync_log` row, so a reader can never see a measure's catalogue row without its metric row. `content_hash` covers three lists, `_last_update` returns `{table: rows}`, `push()` inserts thresholds, definitions, catalogue, then the log row last.
- [x] **7.3** `metric_sync_log.catalog_rows` added. ct-api created that table on both servers on 7 Dec, so `CREATE TABLE IF NOT EXISTS` alone would leave it short: `ensure_statements()` and the migration both run `ALTER TABLE ct_plan.metric_sync_log ADD COLUMN IF NOT EXISTS catalog_rows UInt32` after the `CREATE`.
- [x] **7.4** `build_catalog_sql()` returns the fixed definition; `catalog.lit()` and `_values_view()` deleted with their tests — nothing builds a `VALUES` view any more. `kv__status` still reads `kv__catalog` and is unchanged.
- [x] **7.5** `registry` (`UNTENANTED_TABLES`, `_SUPPORT_VIEW_DEPENDS`), `bootstrap` step 3b, `smoke.metric_sync`, `reporting_60_metrics.metric_sync_problems` and the `metric_sync_orphan_view` invariant all cover three views now.

---

## Risks

| # | Risk | Mitigation |
|---|---|---|
| **R1** | **The working tree is dirty.** `clickhouse/schema/ct_plan/table/parameter_values.sql`, `ct_reporting/dictionary/param_dict.sql`, six `dv_` views and a one-off script are modified; `clickhouse/schema/ct_plan/view/` and two migrations (`20261109222253_penalty_box_flag_on_dv_putaway_pallet`, `20261113195917_capacity_and_parameters`) are untracked. A new migration numbered now sits after unapplied ones. | Commit or stash before branching (Task 1.2), and check the Houseplant ledger on both servers before writing the new migration version. |
| **R2** | A reader that is not registered to a tenant silently loses company overrides. | A7, Task 6.4. One tenant today, so the blast radius is nil — but check rather than assume. |
| **R3** | Bootstrap of an empty server creates the views before the first push and the smoke test fails. | A5: `depends_on` plus a push before smoke; Task 5.4 covers the registry side, and a bootstrap run on the container covers the rest. |
| **R4** | The checksum is read from the server being written to, so a failover or a restored server writes a full set once. | By design (spec). Harmless: one extra set of ~55 rows. |
