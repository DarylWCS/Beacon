# Ship tables into the plan tables — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax. Work on branch `feat/ship-into-plan-tables` from `main`; one PR for Tasks 1–6. The run steps (Task 7) happen on ClickHouse Cloud after the PR is merged and deployed.

**Goal:** `csnx-scwt_ship_hdr` / `csnx-scwt_ship_lin` write into `ct_master.scwt_plan_ship_hdr|lin_raw/_current`; the ship tables, their views and `rv_`/`rh_` views are dropped. One table pair holds a planned shipment from planned to shipped (header status `4`).

**Spec:** Claude Doc "Spec: Ship tables into the plan tables" (https://claude.ai/artifact/KExixcSHPgRco6tSHWPcLg, rev 20). C1–C5, D1–D7 and SQL parts 1–4 refer to it. Copy it into `docs/superpowers/specs/2026-11-03-ship-into-plan-tables-design.md` as part of Task 6.

**Checked against the code and Cloud on 2026-11-03** (main `8b02ed8`, Cloud service `AWS Control Tower`):

- **Confirmed:** the four feeds share connection, `target_schema` `ct_master`, `keep_history`, `retention_months 36`. The plan and ship feeds have identical keys **and** identical type / nullable / transform on every shared column (no mismatches). Every `_commitseq` in both plan `_current` tables is below 2^101. No dictionary reads the ship tables, and `dv_shipment_line` is the only view or MV outside `v_`/`vh_`/`rv_`/`rh_` that does. Every ship line has a ship header.
- **Confirmed:** `ct_replica_writer` buffers and inserts **per feed** (`buffer.py`, keyed by `feed_id`) with that feed's own column list. `_ensure()` runs `CREATE TABLE IF NOT EXISTS`, adds missing mapped columns, then `CREATE OR REPLACE`s `v_`/`vh_`. So two feeds on one table need no writer change (C5 holds).
- **Correction:** `load_commitseq` is stamped at **publish time** (`LoadStamp.for_load(business_date)`, `load_time` defaults to now: `ct_csv_feed/service.py:354`), not the file's mtime. The conclusion still holds: whichever feed publishes last wins.
- **Correction:** `reporting_90_smoke_tests.sql` has no checks on the ship objects. It already counts `dv_shipment_line` and asserts one row per key (lines 186 and 336). Nothing to remove there.
- **Correction:** step 10 `generate --apply` goes through ct-api and needs no `CLICKHOUSE_PASSWORD` (CLAUDE.md, Schema manager Phase 3).

## Review findings: gaps in the spec

| # | Finding | Effect if left | Fix in this plan |
|---|---|---|---|
| R1 | **The ct-config feed form replaces `source_config` whole.** `formToCreatePayload` (`ct_config/src/pages/batchFeeds/toPayload.ts`) rebuilds it from the form fields. The API's `setattr` stores it as sent, so `missing_rows`, `trim_char`, `audit`, `converted_from_db2` and the new `final_state` are dropped on any save from the form. | Someone edits a ship feed in ct-config later → `final_state` is gone → plan loads overwrite shipped rows again, silently. (Today this also drops `audit` on the two pallet feeds.) | Task 1c: the form keeps every key it doesn't edit, and shows `final_state` (and `missing_rows`) as fields. Run step 4 goes through the API until that ships. |
| R2 | **2,691 plan lines are under a shipped header but not in `scwt_ship_lin`.** All are in one shipment, ship date 22 Oct 2026, line status 2, 14,160 released / 14,144 shipped. Most likely an incomplete ship-line drop. | After the change they sit under a status-4 header with plan quantities. `dv_shipment_line` (fill rate) and the plan measures count them. A5 ("same as `v_scwt_ship_lin`") fails by 2,691. | New decision **D8** (below). The A5 expectation becomes `v_scwt_ship_lin` + whatever D8 keeps. |
| R3 | **Ship entries still in `ct.replica` when the feed is repointed** carry the old band (CSV_BAND only) and land in the plan tables below the final band. Stopping ct-csv-feed doesn't drain the stream. | A handful of shipped rows can be overwritten by the next plan load. | Run step 3b: wait until both writer groups show 0 pending / lag for `ct.replica` before step 4. |
| R4 | **Part 4 leaves the four `tenant_scope` row policies** on `scwt_ship_hdr|lin_raw|current`. `DROP TABLE` doesn't remove them. | Orphan policies. Schema Manager reports them as extra objects, and step 70 `check` may too. | Add `DROP ROW POLICY IF EXISTS tenant_scope ON ct_master.<t>` × 4 to Part 4 and to the migration. |
| R5 | **Config still names the ship views:** `odata_views` has `rv_scwt_ship_hdr` (enabled) and `rv_scwt_ship_lin` (disabled). The assistant catalogue has 12 `ai_catalog_tables` rows and 2 `ai_catalog_columns` rows. | Nightly `odata-catalog-check` raises its Beacon alert. The assistant can still write SQL against tables that are gone. | Run step 9b: delete those rows. Re-run `ai_catalog_bootstrap.py --only ct_master ct_reporting` so the plan tables' new columns are described. |
| R6 | **Part 1 is not re-runnable.** `_raw` is plain MergeTree, so running Part 1 twice doubles the ship history. | A retry after a timeout corrupts `vh_`/`rh_`. | Guard each `_raw` INSERT with `insert_deduplication_token` (one fixed token per statement), and add a pre-check that counts banded rows in plan `_current`. |
| R7 | **Backfilled `_raw` rows keep their old `_commitseq`, but future ship rows carry the final band** (the writer writes the same seq to both tables). | `vh_` ordering is inconsistent between history before and after the cut-over. Nothing reads plan `vh_`/`rh_` today, so it's cosmetic. | Apply the same `bitOr(..., 2^101)` in the `_raw` copies. One rule for every ship row. |
| R8 | **Seed Now on a ship feed** writes `_commitseq` 0 (`ct_batch/sinks/clickhouse.py:435`). That loses to every plan row, so it does nothing useful. | Confusing if someone reseeds after this change. | Task 1d: `ct-batch` refuses a seed of a `final_state` feed into a table that has rows, and says why. |
| R9 | **A2's SQL cell is broken in the doc.** The `|` in `'(^|_)scwt_ship…'` splits the table cell. | The check can't be copied. | Rewrite A2 without a pipe: `match(name, 'scwt_ship_(hdr\|lin)')`, or put it in a code block. |
| R10 | `dv_shipment_due`'s comment, and the AI question-card notes, say CSnx has no shipment-complete status. Status 4 is now one. | Nothing breaks. It's an opportunity: `is_closed` could use status 4, and "late shipment" questions become answerable. | Out of scope. Note in the PR and in the CSNX-15248 follow-ups. |

### Decisions to add to the spec

| # | Decision | Status |
|---|---|---|
| D7 | Cancelled = header status `6` (deleted); CSnx has no separate cancelled status. The three plan measures exclude only `'6'`. Checked on Cloud 3 Nov: no plan header has status 6 today (codes seen: 1, 2, 8, A, O), so the filter removes nothing yet. Status 8 is not deleted: 636 of the 650 status-8 plan shipments are in `scwt_ship_hdr` and become status 4 after the copy. The other 14 stay in the plan measures. | Settled by Daryl, 3 Nov 2026 |
| D8 | Plan lines under a shipped header with no ship line (R2) are **deleted**: a tombstone in plan `_current` (`is_deleted = 1`) and a `D` row in plan `_raw`, both with the final band, written in Part 1b. A later plan file cannot bring them back. If a later SCWT_SHIP_LIN drop does carry one of them, that row's later final-band version wins and it reappears as shipped. | Settled by Daryl, 3 Nov 2026: option (b) |
| D9 | `final_state` is set through the API (or the fixed form). The current form must not be used on the four feeds until Task 1c ships. | Proposed |

---

## Task 1 — C1: ship rows always win (`final_state`)

- [x] **1a. `ct_csv_feed/sequence.py`.** Add `FINAL_BAND = 1 << 101` and `load_commitseq(load_time, final=False)` → `CSV_BAND | (FINAL_BAND if final else 0) | micros`. Keep `is_csv_sequence` (≥ CSV_BAND). Add `is_final_sequence`.
- [x] **1b. `ct_csv_feed/feeds.py` / `publisher.py` / `service.py`.** Parse `source_config.final_state` (bool, default false) into the feed. Refuse it with `audit` set: log an error and skip the feed, as other config errors do. Pass it through `LoadStamp.for_load(..., final=feed.final_state)` at `service.py:354`.
- [x] **1c. ct-config keeps `source_config`.** In `toPayload.ts`, start from the loaded feed's `source_config` and overwrite only the keys the form edits. Thread the original through `BatchFeedForm` defaultValues. Add two csv-only fields: `final_state` (checkbox, "Rows from this feed always win over other feeds on the same table") and `missing_rows` (keep / delete). Add both to `types/batchFeed.ts` and the zod schema. API: no schema change (`source_config: dict`), but `update_batch_feed` refuses `final_state` together with `audit` (400).
- [x] **1d. `ct_batch`.** In `_begin_cdc_seed`, refuse a feed with `source_config.final_state` when `<t>_current` already has rows, with a message pointing to this plan (R8).
- [x] **Tests:** `test_sequence.py`: a final load beats a later non-final load; two final loads order by time; the max fits UInt128; `is_csv_sequence` holds for both. `test_feeds.py`: `final_state` parsed, `final_state` + `audit` refused. `test_service.py`: a final_state feed's messages carry the band. A ct-config unit test for `toPayload` keeping unknown keys. A ct-api route test for the 400.

**Task 1 done 3 Nov 2026** (uncommitted on `feat/ship-into-plan-tables`). `final_state` must be a real boolean; a string is ignored by ct-csv-feed and refused by the API. ct-config writes `final_state` and `missing_rows` only when they're not the default, so saving an untouched feed leaves its config as it was. Tests: ct_csv_feed 192, ct_api batch-feed 15, ct-config 33, ct_batch 110 (run in the ct-batch image), all passing.

## Task 2 — C2: one set of objects per table, not per feed

- [x] `ct_api/app/schema/generators/replica.py`, `reporting_views.py`, `build.py`, `registry.py`: group feeds by `(target_connection_id, target_schema, target_table)`. One table/view object per group. The column list is the first feed's (by `created_at`, so the plan feed) in ordinal order, then the other feeds' extra columns in theirs. Key columns, and the type / nullable of every shared column, must agree. Otherwise `render` raises a `ValueError`, which the save route returns as a 422.
- [x] Feed save (`batch_feeds.py` create / update): run the same agreement check against the other enabled feeds on the target table **before** commit (422 with the conflicting columns).
- [x] Background build on feed save: build the **table group**, not the single feed, so saving a ship feed rebuilds `rv_scwt_plan_ship_*` with the union of columns.
- [x] `scripts/generate_ct_reporting.py`: same dedupe (or call the ct-api function).
- [x] `ct_api/app/schema/pipeline.py` (and `PipelineOverviewPage`): show both feeds on one table.
- [x] `tests/test_generator_parity.py` still passes. The writers are unchanged and per-feed DDL is identical for each feed's own columns.
- [x] **Tests:** two feeds on one table give one `_raw`, `_current`, `v_`, `vh_`, `rv_` and `rh_`; the union in the right order; mismatched keys refused; a mismatched shared column type refused.

**Task 2 done 3 Nov 2026.** Simpler than first planned: the writers' `ensure()` already adds each feed's missing columns, so the table ends up holding the union without a union generator. What changed is everything ct-api makes from `target_table` (`app/schema/shared_tables.py`). `build_feed` builds every enabled feed on the table, then the views once. `reporting_views_all` makes one `rv_`/`rh_` pair per table. The registry lists the oldest feed first, so it owns the objects. Create and update return 422 when the key or a shared column's type or nullability disagrees; key nullability is ignored, and a disabled feed never blocks. `pipeline.py` needed no change, since it already lists each feed with its target. ct_api: 1,102 passed. The one failure, `test_connections_spec::test_known_types`, fails on main too: `csv` was added to `CONN_TYPES` without updating the test.

## Task 3 — C3: guard the scripts that drop by feed

- [x] `scripts/rebuild_replica_tables.py`: before `drop`, list the other **enabled** feeds with the same `(target_schema, target_table)`. If there are any, stop and name them unless `--shared-ok`. `plan` prints the sharing too.
- [x] `scripts/restore_csv_deletes.py`, `scripts/move_replicas_to_ct_master.py`, `scripts/convert_feeds_to_csv.py`: same check wherever they drop, rename or rewrite by feed.
- [x] Unit test for the guard helper (shared between the scripts).

**Task 3 done 3 Nov 2026.** `rebuild_replica_tables.py`: `plan` lists shared tables. `drop` and `seed` refuse them without `--shared-ok`, because the plan and ship seeds would tie at version 0, and `drop` drops a shared object once. `restore_csv_deletes.py` refuses the same way, because its restored rows are stamped below FINAL_BAND. `move_replicas_to_ct_master.py` only moves feeds out of `ct`, and `convert_feeds_to_csv.py` only edits config, so neither needed a guard. Tests: `scripts/tests/test_shared_tables_guard.py`.

## Task 4 — C4: `dv_shipment_line` on the plan tables, migration, one-off SQL

- [x] `clickhouse/schema/ct_reporting/view/dv_shipment_line.sql` and `scripts/clickhouse/reporting/reporting_40_curated_views.sql`: `FROM ct_master.v_scwt_plan_ship_lin` / `v_scwt_plan_ship_hdr`, `WHERE h.shipment_status = '4'` (spec Part 3). Update the header comment.
- [x] Houseplant migration through Schema → Changes (`clickhouse/ch/migrations/<version>_ship_into_plan.yml`): up = the new `dv_shipment_line`, then Part 4 **plus the four `DROP ROW POLICY`** (R4); down = the old `dv_shipment_line` only. Dropped tables cannot come back from a down; say so in the file's description. Follow `clickhouse/ch/README.md` (no comments, no `;` in strings).
- [x] `scripts/clickhouse/oneoff/20261103_ship_into_plan.sql` from the spec, amended:
    - Part 0 (new): pre-checks. Writer lag 0 (`SELECT` on `ct.csv.status` isn't SQL, so it's a run-step note). `SELECT count() FROM ct_master.scwt_plan_ship_hdr_current WHERE _commitseq >= bitShiftLeft(toUInt128(1),101)` must be 0 before the first run.
    - Part 1: band `_commitseq` in the `_raw` copies too (R7). `SETTINGS insert_deduplication_token = '20261103_ship_into_plan_<table>'` on all four INSERTs (R6).
    - Part 1b (D8): delete the plan lines under a shipped header that have no ship line. 2,691 rows on 3 Nov, all in one shipment dated 22 Oct. Run it after Part 1 and before Part 4, because it reads the ship views. Count first and expect about 2,691. Then run `_raw` before `_current`, because the `_current` tombstone hides the rows the `_raw` statement selects. One statement per line in the committed file:

      ```sql
      -- count: expect ~2,691
      SELECT count() FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_ship_hdr) AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin)

      -- history: one D row per deleted line (key columns; the rest take defaults, as a delete needs no values)
      INSERT INTO ct_master.scwt_plan_ship_lin_raw (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `_op`, `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at`) SELECT l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line, 'D', bitOr(bitOr(bitShiftLeft(toUInt128(1), 100), bitShiftLeft(toUInt128(1), 101)), toUInt128(toUnixTimestamp64Micro(now64(6)))), toUInt128(rowNumberInAllBlocks()), now64(3), now64(3) FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_ship_hdr) AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin) SETTINGS insert_deduplication_token = '20261103_ship_into_plan_d8_raw'

      -- current state: tombstone, final band, so FINAL drops the key and no plan file can revive it
      INSERT INTO ct_master.scwt_plan_ship_lin_current (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `_commitseq`, `is_deleted`, `_commit_ts`, `_captured_at`) SELECT l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line, bitOr(bitOr(bitShiftLeft(toUInt128(1), 100), bitShiftLeft(toUInt128(1), 101)), toUInt128(toUnixTimestamp64Micro(now64(6)))), 1, now64(3), now64(3) FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_ship_hdr) AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin) SETTINGS insert_deduplication_token = '20261103_ship_into_plan_d8_current'
      ```

    - Part 2: add a third check, which must return 0: plan lines under a status-4 header that are not in `v_scwt_ship_lin` (the count query above, with the header set taken from `v_scwt_plan_ship_hdr WHERE shipment_status = '4'`).
    - Part 4: the four `DROP ROW POLICY IF EXISTS` (R4).
- [x] Regenerate `scripts/clickhouse/reporting/generated/ct_reporting_views.sql` after Task 2.
- [x] Acceptance A2 rewritten without `|` (R9). A5: `dv_shipment_line` = `v_scwt_ship_lin` count exactly. After D8 there's no remainder.

**Task 4 done 3 Nov 2026, except the regenerated file.** Two migrations instead of one, because they run at different steps. `20261103120000_dv_shipment_line_reads_the_plan_tables` runs at step 6; its down restores the old view. `20261103120100_drop_the_ship_tables_now_the_ship_feeds_write_the_plan_tables` runs at step 9 and drops the views, the 4 row policies and the tables. Its down is `SELECT 1`, because the dropped data cannot come back. Both pass `migration_file.validate_text`. The new view body runs on Cloud (0 rows until the copy). `generated/ct_reporting_views.sql` is regenerated at run step 8, since it needs the live views.

## Task 5 — config clean-up as code

- [ ] ct-api startup: remove `odata_views` rows whose view no longer exists in ClickHouse. Or simpler: a one-off `DELETE FROM odata_views WHERE view IN ('rv_scwt_ship_hdr','rv_scwt_ship_lin')` in the run steps (step 9b). Recommend the one-off; the nightly check already reports missing views.
- [ ] Schema Manager registry: nothing to do. `sync` retires objects whose origin has gone. Confirm with Check now after step 9.

## Task 6 — docs

- [x] Copy the spec into `docs/superpowers/specs/2026-11-03-ship-into-plan-tables-design.md`, with D8, D9 and R1–R10 folded in.
- [x] CLAUDE.md: a short **Ship into plan** note. The ship feeds target the plan tables with `final_state`. `FINAL_BAND = 2^101` means a shipped row always wins. `scwt_ship_*` no longer exist in ClickHouse. Never Seed Now a final_state feed onto a populated table.
- [x] `docs/architecture.md` table count. After the run: the Architecture v1.5, DDL guide, Confluence PCT and FRD checklist updates the spec lists.

**Task 6 done 3 Nov 2026.** The spec doc exported to `docs/superpowers/specs/2026-11-03-ship-into-plan-tables-design.md`, and a CLAUDE.md note added. `docs/architecture.md` has no ship-table references to change.

## Task 7 — run steps on ClickHouse Cloud (spec order, amended)

1. [x] **Decisions settled** (3 Nov): D7 = `6`, D8 = delete.
2. [ ] **Deploy.** Merge the PR, pull main, then `docker compose up -d --build ct-api ct-config ct-csv-feed ct-batch`. Do not use `--force-recreate` alone.
3. [ ] **Stop the loader:** `docker compose stop ct-csv-feed`.
   3b. [ ] **Drain:** `docker compose exec redis redis-cli XINFO GROUPS ct.replica`. Wait until `pending` = 0 and `lag` = 0 for `replica-raw` and `replica-current` (R3).
4. [ ] **Repoint through the API**, or the fixed form once Task 1c is deployed (R1). `PUT /api/v1/batch-feeds/{id}` with `target_table` and the **whole existing** `source_config` plus `"final_state": true`, for `a3960e62-…` → `scwt_plan_ship_hdr` and `bc185986-…` → `scwt_plan_ship_lin`. Re-GET both and check that `converted_from_db2` etc. survived. Then `docker compose restart ct-replica-raw ct-replica-current`, and run the spec's column check (5 header + 6 line columns, on `_current` **and** `_raw`).
5. [ ] **Copy:** one-off Part 0, then Part 1, Part 1b (D8: count first, then `_raw`, then `_current`), then Part 2. All three checks must return 0.
6. [ ] **`dv_shipment_line`:** Part 3, or Apply the migration's view change if the migration is split. Refresh the three MVs.
7. [ ] **Measure filters** (D7): `plan_pick_shippers`, `plan_pick_units`, `released_shippers` → `header_shipment_status_code != '6'`; `scratched_shippers` → `header_shipment_status_code = '4'`.
8. [ ] **Rebuild the reporting views:** `python scripts/clickhouse/reporting/reporting_10_generate_views.py generate --apply` (through ct-api). Check that `rv_scwt_plan_ship_hdr` has `seal` and `first_release`.
9. [ ] **Drop:** Apply migration `20261103120100` on the `test` target (Part 4 + row policies), then on `development`. (Step 6 is migration `20261103120000`, or Part 3 by hand.)
   9b. [ ] **Config clean-up:** delete the two `odata_views` rows and the ship rows in `ai_catalog_tables` / `ai_catalog_columns`. Re-run `ai_catalog_bootstrap.py --only ct_master ct_reporting`. Schema → Check now on both targets: no missing, drifted or extra objects.
10. [ ] **Start the loader:** `docker compose start ct-csv-feed`.
11. [ ] **Acceptance:** A1–A9 (A2 and A5 as amended), plus:
    - A10: `SELECT count() FROM system.row_policies WHERE match(table, '^scwt_ship_')` = 0.
    - A11: after the next plan drop, `A4` is still 0 and A3 hasn't risen. A plan load after the ship load did not win.
    - A12: `odata-catalog-check`, `tenant-scope-check` and `schema-check-test` are clear the next morning.
12. [ ] Update the CSNX-15248 tickets (starting CSNX-15266) and the documents the spec lists.

**Rollback before step 9:** as in the spec. Set the two feeds' `target_table` back **and remove `final_state`**, drain, restart the writers, restore the old `dv_shipment_line` and the measure filters. Copied rows stay in the plan tables. They are correct shipped rows, and their final band keeps them winning, which is the intended end state anyway.
