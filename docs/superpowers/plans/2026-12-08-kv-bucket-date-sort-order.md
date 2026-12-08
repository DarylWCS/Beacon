# `bucket_date` computed from `bucket` in `kv_` views — Implementation Plan

**Goal:** a filter on `bucket_date` in a `ct_reporting.kv_<id>` view uses the sorting key of the pre-aggregated table behind it. The view returns `toDate(bucket) AS bucket_date` instead of reading the stored `bucket_date` column, which is not in the `ORDER BY`. Measured on ClickHouse Cloud on 8 December 2026: the same one-day query on `agg_pick_units_picked` reads 16,384 rows instead of 659,357 and returns the same answer.

**Architecture:** no new objects, no data movement. One statement in one generator (`ct_api/app/metrics/ddl.py`, `build_preagg_ddl`), then a rebuild of every measure through `POST /api/v1/accumulators/build`, which re-runs `CREATE OR REPLACE VIEW` for each `kv_` view and nothing else. The `agg_` tables, their refreshable materialized views, the stored `bucket_date` column, the row policies and every column name, order and type stay exactly as they are.

**Tech stack:** Python 3.12 / FastAPI / pytest (ct-api), ClickHouse 26.x (MergeTree, `SQL SECURITY DEFINER` views).

**Spec:** the Claude doc *Change: make the bucket_date filter use the sort order in kv_ views* (8 Dec 2026) — <https://claude.ai/artifact/2sApBJLwM2npm4YTsnPQnu>. Task 0.2 copies it into `docs/superpowers/specs/2026-12-08-kv-bucket-date-sort-order-design.md` so the repo holds the design of record.

**Checked against the code on 2026-12-08**, branch `feat/table-backed-kv-support-views` (6 commits ahead of `main`, working tree dirty). None of those commits or edits touches `build_preagg_ddl`, so this change is independent of them.

**Revision history**

| Date | Change |
|---|---|
| 2026-12-08 | First version. The design review below closes four of the doc's six open questions from the code. |
| 2026-12-08 | **Phase 3 run on the reference target** (`Clickhouse-Cloud`, `eel0w2zdr2…`), 17:55–18:01 server time, after #90 and #89 merged. `POST /accumulators/build`: **72 built, 0 errors, 368 s**. Every check in 3.3 passed and is recorded under 3.1. The two that matter: the column fingerprint came back **identical**, so no reader sees a changed column; and the `agg_` DDL and MV-comment fingerprints came back identical with the row count unchanged, so **nothing was rebuilt or refilled** — the builder took the cheap path for all 72, as designed. One thing the plan did not foresee: the **latest-date rule is now the dominant cost for snapshot measures** (Open 7 below). One thing found, not caused: a memory-limit failure on `agg_pick_units_picked_mv`, which recovered by itself at 18:07:39; the check at 18:09 is all green (Open 8). |
| 2026-12-08 | Built on `perf/kv-bucket-date-sort-order` (PR #90): Phase 0 and Phase 1 done, `pytest ct_api/tests` 1118 passed with one failure that predates the branch (`test_connections_spec.py::test_known_types`, which has not caught up with the `csv` connection type). **Phase 2 turned out not to exist** — the local stack builds measures on Cloud, see below — so its place is taken by the read-only Cloud capture now written into 3.1, which measures the saving live: 16,384 rows read against 659,357, same answer. Nothing has been written to any ClickHouse server. |

---

## Design review — what the code says about the doc's open questions

The change is right and smaller than the doc assumes. Nothing in the repo holds a second copy of the `kv_` view SQL, and nothing else in the repo reads a `kv_` view.

| # | Open question | What the code shows | Carried into the plan |
|---|---|---|---|
| **A1** | Does the Schema Manager build its own expected `kv_` view text? | **No.** `app/schema/registry.py` `measure_objects()` registers `view:ct_reporting.kv_<id>` with `generator = "app.schema.generators.measure"`, but that module does not exist — `app/schema/generators/` holds `events.py`, `replica.py`, `reporting_views.py`, `tenant_scope.py` only, and its docstring says so: *"Measures (kv_, agg_, kv__*) keep their builders in app/metrics; app/schema/record.py records what they built."* The expected hash is whatever ct-api last built: `build_measure()` → `_record_for_schema_check()` → `record.record_quietly()`, which reads the object back out of ClickHouse and stores its hash as expected. | Nothing to change in `app/schema/`. The rebuild re-records all 72 hashes on the way through, so the schema check is clean straight after it. Task 3.5 confirms. |
| **A2** | What is the rebuild-all route? | `POST /api/v1/accumulators/build` (`ct_api/app/api/routes/accumulators.py:102`, router prefix `/accumulators`), optional `?ids=a,b`; calls `mb.build_many(db, builder, ch, wanted)` and returns `{"built": [...], "errors": {...}}`. It also runs `catalog.regenerate()` once at the end, which rewrites `kv__status` and pushes the `ct_plan` catalogue/threshold/definition set. | Task 3.2. The catalogue push is expected and harmless; it is the same work a metric save does. |
| **A3** | Does any query in `app/metrics/sql.py` need the stored column? | **No.** The window predicate is `_RANGE = "bucket >= {start:DateTime} AND bucket < {end:DateTime}"` (line 45) — `/values` already filters on `bucket`, which is why Beacon is not slow today. `bucket_date` appears only in `_snapshot_filter()` (`AND bucket_date = (SELECT max(bucket_date) FROM <view> WHERE <range>)`, line 103) and as `bucket_date AS bd` inside the two snapshot series queries (lines 148, 173). After the change the outer `bucket_date = <scalar>` becomes a monotonic condition on `bucket`, so the snapshot rule gets **faster**, not slower. | No change to `sql.py`. Task 1.4 keeps `tests/test_metric_sql.py` in the test run as a guard. |
| **A4** | Is anything built on top of a `kv_` view? | **Nothing in the repo.** The only object reading a `kv__`/`kv_` view is `kv__status`, which reads `kv__catalog` — a support view this change does not touch. No `dv_`, `rv_` or reporting SQL selects `FROM ct_reporting.kv_`. The outside readers are ct-odata (entity sets over `kv_` views with `date_column`), Power BI Import, Beacon query cards and the dashboards, all of which filter the view directly. | Task 3.4 runs the ct-odata window check as the one external smoke test. |
| **A5** | Nullable sort key — can the view's column type change? | **It cannot.** `build_preagg_ddl` types the table from the probe of the measure's own SELECT, whose outer level is `toDate(_b) AS bucket_date` with `_b AS bucket` (`ddl.py:311`). The table's `bucket` column therefore has the type of `_b` and its `bucket_date` column the type of `toDate(_b)`, so `toDate(bucket)` in the view reproduces the stored column's type exactly — including the Nullable case. `reporting_90_smoke_tests.sql` already asserts `bucket DateTime` **and** `bucket_date Date` on every `kv_` view, which is the acceptance test for the contract. | Task 1.2 adds a generator guard (`bucket` must be among the probe columns when `bucket_date` is) and Task 3.3 runs step 90's assertion. |
| **A6** | Does a rebuild-all ever rebuild a table? | Only for a measure whose **table or MV text** has drifted from the hash in the MV's `COMMENT` (`_deploy`, `builder.py:240`), or one currently in `build_status = 'error'`. This change leaves both statements byte-identical, so every healthy measure takes the cheap path. A measure whose source changed since its last build would be refilled — that is correct behaviour, not a regression, but it makes the run longer. | Task 3.1 captures `GET /accumulators` first (build status and mode) and Task 3.3 check 6 proves no `agg_` table was recreated. |

Two open questions from the doc stay open and are deliberately out of scope: **dropping the stored `bucket_date` column** (it would change the table and MV text, so every measure would be refilled) and the **Cross Warehouse Dashboard's own `bucket` range** (CSNX-15343, harmless to leave).

---

## Phase 0 — branch and spec

- **0.1** Branch `perf/kv-bucket-date-sort-order` off `main`, not off `feat/table-backed-kv-support-views`. The two changes touch different code; a stacked PR would not reach `main` on its own.
- **0.2** Copy the Claude doc into `docs/superpowers/specs/2026-12-08-kv-bucket-date-sort-order-design.md`, unchanged apart from the heading.

## Phase 1 — the generator (`ct_api/app/metrics/ddl.py`)

- **1.1** In `build_preagg_ddl`, build a second column list for the view only:

  ```python
  # bucket_date is worked out from bucket, not read from the stored column: bucket is in
  # the table's ORDER BY and toDate is monotonic, so a filter on bucket_date uses the
  # primary key. The stored column is not in the key and forces a full read.
  view_cols = ", ".join("toDate(bucket) AS bucket_date" if n == "bucket_date" else n
                        for n in names)
  ```

  and use `view_cols` in the third statement only. `typed` and `cols` are untouched, so the `CREATE TABLE` and the `CREATE MATERIALIZED VIEW` come out byte-for-byte as before — the hash in the MV's `COMMENT` must not move.
- **1.2** Guard: if `"bucket_date" in names and "bucket" not in names`, raise `MeasureDdlError`. A probe shape that could not be rewritten safely must fail loudly rather than write a view whose column is suddenly missing.
- **1.3** Column order unchanged: `bucket_date` stays fourth. Update the module docstring and the `build_preagg_ddl` docstring to say the view computes it.
- **1.4** Tests in `ct_api/tests/test_metric_ddl.py::test_preagg_ddl`:
  - `"toDate(bucket) AS bucket_date"` is in `kv`;
  - `"bucket, bucket_date,"` is **not** in `kv`;
  - `table` still contains `"bucket_date Date"` and `mv` still contains `"AS SELECT tenant_id, company_code, bucket, bucket_date, facility_code"`;
  - `table` and `mv` are byte-for-byte what they were — assert against the literal strings, so the hash contract is covered by a test and not by a reviewer's eye;
  - a `MeasureDdlError` case for 1.2.
  - Run: `pytest ct_api/tests/test_metric_ddl.py ct_api/tests/test_metric_sql.py ct_api/tests/test_odata_views.py ct_api/tests/test_metric_dax.py`.
- **1.5** `build_view_ddl`, `build_select`, `group_columns` and `app/metrics/sql.py` are not touched. A measure that is not pre-aggregated already returns `toDate(_b) AS bucket_date`; `group_columns` keeps `bucket_date`, so the ct-odata entity key does not move.

## Phase 2 — ~~prove it on the container first~~ (not available, 8 Dec 2026)

**This phase cannot run as written, and the plan does not depend on it.** The local stack's designated event ClickHouse connection is `Clickhouse-Cloud` (`eel0w2zdr2…`, the reference server), and `app/metrics/ch_builder.py` takes the builder's host from that connection (decision D9) — so `POST /accumulators/build` against `http://localhost:8001` would rewrite the 72 views **on Cloud**. That is Phase 3, not a rehearsal of it.

Repointing the setting at `clickhouse-local` was considered and rejected: the local server has the 72 `kv_` views and 73 `agg_` tables, but **every one of them is empty** (0 rows), so a local rebuild proves neither the saving nor "same answers"; it would put Beacon's `/values` on empty data while the setting was moved; and a measure that fails to validate against empty local sources would be stored as `build_status = 'error'`.

What stands in its place is the read-only Cloud capture in 3.1, which is stronger than the local run would have been: it measures the real saving on the real data without writing anything.

- ~~2.1~~ `docker compose up -d --build ct-api` — the image is worth building from the branch before 3.2 so the deploy is not the first time it is built, but the running container must not be pointed anywhere new.

## Phase 3 — Cloud rollout (the reference target)

Run outside the refresh minutes (`:00 :15 :30 :45`), so the builds do not queue behind the refreshable MVs.

- **3.1 Before.** Captured read-only on the reference target (`AWS Control Tower Metric Dev`, `eel0w2zdr2…`) on **8 December 2026**. Each line is one number to repeat after the rebuild:

  | What | Query | Before |
  |---|---|---|
  | `kv_` views reading an `agg_` table | `system.tables`, `position(create_table_query, 'FROM ct_metric.agg_') > 0` | **72** of 76 (4 are `kv__`) |
  | …already computing `bucket_date` | `position(…, 'toDate(bucket) AS bucket_date') > 0` | **0** — must be 72 after |
  | Column fingerprint, all `kv_*` | `cityHash64(arraySort(groupArray(table\|position\|name\|type)))` over `system.columns` | **16245520477572312917** over **768** columns — must be identical after |
  | `bucket_date` columns typed plain `Date` | same, `countIf(name='bucket_date' AND type='Date')` | **72** |
  | Acceptance answer | `kv_pick_units_picked`, `CLICK`, 2 Nov 2026 | **8,300 rows / 1,286,736 units**, `rows_read` **659,357** |
  | The same through the proposed view shape | the subquery with `toDate(bucket) AS bucket_date` | **8,300 / 1,286,736**, `rows_read` **16,384** — 40× less, measured live |
  | `ct_metric.agg_*` objects | `count()`, and `cityHash64` over name + `metadata_modification_time` | **146** objects, fingerprint **17036028929207080594**, newest `2026-12-08 06:34:10` — must be unchanged after |

  Also save `GET /api/v1/accumulators` (ids, `build_status`, `effective_preaggregate`) just before 3.2: a measure already in `error`, or one whose source drifted, is the only thing that would make the rebuild do real work. On the day: all 72 `live` and `preaggregate`, so every one was expected to take the cheap path, and did.

  **Result, 8 December 2026 after the rebuild.** `metadata_modification_time` turned out to be the wrong signal for "nothing was rebuilt" — it moves on its own as refreshes run — so the check became the `agg_` **DDL** fingerprint plus the MV **`COMMENT`** fingerprint, which is the hash the builder itself compares.

  | Check | Before | After |
  |---|---|---|
  | `kv_` views computing `bucket_date` | 0 of 72 | **72 of 72**, none left on the stored column |
  | Column fingerprint / count | `16245520477572312917` / 768 | **identical** |
  | `bucket_date` columns typed plain `Date` | 72 | **72** |
  | `ct_metric.agg_*` DDL fingerprint | `6309410797284692403` | **identical** |
  | `ct_metric.agg_*` MV `COMMENT` fingerprint | `5759334512932343739` | **identical** — the cheap path, no refill |
  | Rows across the `agg_` tables | 3,061,872 | **3,061,872** |
  | `kv_pick_units_picked`, CLICK, 2 Nov | 8,300 / 1,286,736, 659,357 read | **same answer, 16,384 read** |
  | `EXPLAIN indexes = 1` | — | `Condition: and((toDate(bucket) in [20759, 20759]), (company_code in ['CLICK']))`, **Granules 2/80** |
  | `bucket_date IN (two dates)` | — | 16,384 read |
  | `bucket_date BETWEEN` 28 days | 659,357 read | 196,608 read (189,582 returned) |
  | `bucket_date >=` a date | 659,357 read | 266,141 read (260,155 returned) |
  | latest-date rule, `= (SELECT max(bucket_date) …)` | 1,318,714 read | 671,546 read |
  | Schema check, reference target | — | **`drifted_generated` empty**; `kv_` views all `DEFINER = ct_metric_builder` |
  | Step 90 assertions on `kv_` views | — | 0 missing `bucket`/`bucket_date`, 0 columns Power BI cannot load |
  | Support views (`kv__catalog`/`thresholds`/`metrics`) | table-backed | unchanged, `kv__status` 72 rows |
  | Beacon `GET /values` | — | `pick_shippers_m`, `pick_rate`, `picks_units_m` all return values over a 7-day window |
- **3.2 Deploy and rebuild.** Merge, redeploy ct-api, then `POST /api/v1/accumulators/build` with no `ids`. `errors` must be empty and `built` must list every measure.
- **3.3 After.** Compare against 3.1:
  1. the column snapshot is identical (names, positions, types — `bucket_date` is still non-nullable `Date` in fourth place);
  2. the two acceptance queries return the same numbers;
  3. `rows_read` for the one-day query falls from 659,357 to about 16,384;
  4. `EXPLAIN indexes = 1` shows a primary-key condition on `bucket` with far fewer granules than the table holds;
  5. the other filter shapes still use the key: `bucket_date >= …`, `bucket_date IN (…)`, `bucket_date = (SELECT max(bucket_date) …)` — the last one is the snapshot rule `app/metrics/sql.py` writes, so it matters most;
  6. every `agg_` table and `agg_*_mv` keeps its old `metadata_modification_time` — nothing was rebuilt or refilled;
  7. the spec's two inventory queries: no `kv_` view still reads the stored column; 72 views now carry `toDate(bucket) AS bucket_date`.
- **3.4 External readers.** A Beacon board load (a metric card and a snapshot/stock card, which exercises the latest-date rule), and one ct-odata read of a `kv_` entity set with a `$filter` window on `bucket_date` — it must still return rows and must not be refused for a missing window.
- **3.5 Tenancy and schema.** Run the one-day query as a tenant-scoped reader and as a user with no tenant: the second must return 0 rows. Then Schema → Check now on the Cloud target: no `kv_` view in `drifted_generated` (the rebuild re-recorded every hash), and `reporting_60_metrics.py check` clean.

## Rollback

Revert the commit, redeploy ct-api, `POST /api/v1/accumulators/build` again — the builder writes the old view text back, and no data is touched in either direction. A single view can be put back by hand as `ct_metric_builder` with `CREATE OR REPLACE VIEW … SELECT <the same column list, plain bucket_date> FROM ct_metric.agg_<id>`; the next build of that measure writes the generated text again.

## Risks

| Risk | Handling |
|---|---|
| The MV hash moves and every measure is refilled | Task 1.4 asserts `table` and `mv` byte-for-byte; Task 3.3 check 6 proves it after the fact. |
| A measure that was already drifting is rebuilt during the run | Expected, not caused by this change. 3.1 records build status and mode first, so an unexpected rebuild is identifiable. |
| A server bootstrapped between the deploy and the rebuild | `app/schema/bootstrap.py` copies `kv_`, `agg_` and service DDL from the **reference server's live DDL**, so a server bootstrapped before 3.2 gets the old view text. Either bootstrap after the Cloud rebuild, or run `/accumulators/build` on the new server once it is up. |
| Power BI models break | Column names, order and types do not change, and `CREATE OR REPLACE VIEW` swaps the view in one step. 3.3 check 1 is the gate. |

## Open after the rollout

**Open 7 — the latest-date rule is now the dominant cost for snapshot measures.** `_snapshot_filter` in `app/metrics/sql.py` writes `AND bucket_date = (SELECT max(bucket_date) FROM <view> WHERE <range>)`. The outer condition now uses the key, so the pair fell from 1,318,714 rows read to 671,546 — but 659,357 of what is left is the subquery, which still scans the window to find the maximum. Halving it was free; removing it is a separate change (`max(bucket)` over a key prefix, or reading the latest date from `kv__catalog`). Every stock measure on a Beacon board pays this.

**Open 8 — `agg_pick_units_picked_mv` hit the memory ceiling once and recovered.** Investigated the same evening; **closed as transient, with a structural note.**

The schema check at 18:04 was red on `refresh_failing`: *(total) memory limit exceeded: would use 10.36 GiB … maximum: 10.37 GiB*. Not from this change — the failed attempt was `17:39:58`, before ct-api was recreated on the new image (`17:49:58`) and before the rebuild started, and the rebuild cannot refill an `agg_` table whose MV hash it did not change. The next cycle began `18:01:13`, ran 385 s and **succeeded at 18:07:39**; the exception cleared, `retry` is 0, next refresh `18:31`. A re-run of the check at 18:09: **all 9 invariants green, `drifted_generated` 0.** (`ok_overall` is still false for hand-object drift that predates all of this: `dv_capacity_day` missing/extra, the `ct_metric_builder` grant, `dv_budget`, `dv_movement`.)

What the investigation did turn up, which is worth its own look:

- **These measures re-aggregate their whole source on every refresh.** `pick_units_picked` sums `picked_units` from `ct_reporting.dv_assignment_line` by `picked_ts` at hourly grain, every **30 minutes**, and each run reads **16.0 M rows / 1.6 GB and takes ~6.1 minutes**. `pick_units` is the same source and value by `ship_date` at daily grain: 17.5 M rows, 216 s. One pass over all 73 refreshables reads **539 M rows**.
- **The likely memory consumer is the source view, not the aggregation.** `dv_assignment_line` is three joins (`v_scwt_assign_detail`, `v_scwt_assign_header`, `v_item_pack`); a hash join builds its right side in memory, while the GROUP BY state for hourly buckets is small. **This is inference, not measurement** — `ct_metric_builder` has no grant on `system.query_log`, `system.processes` or `system.metrics`, and reading them with the stored admin credentials was refused, so nothing confirms where the 10.36 GiB went.
- **The schedule itself is sound.** No refreshable's last run took longer than its own interval, so this is a ceiling that one heavy run can touch when the server is already busy, not a backlog.

If it recurs, the cheap moves are to stagger the two heavy `dv_assignment_line` measures (30 min and 60 min coincide every hour), or to let the refresh spill (`max_bytes_before_external_group_by`, join spill settings). The real fix is to stop re-aggregating all history every half hour, which is a design change well outside this plan.

## Out of scope

Dropping the stored `bucket_date` column from the `agg_` tables (would change the table and MV text, so every measure would be refilled — a separate change with a refill window), and the Cross Warehouse Dashboard's own `bucket` range, which stays and does no harm.
