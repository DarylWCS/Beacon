<!-- Copied from the Claude Doc "Spec: Ship tables into the plan tables" (https://claude.ai/artifact/KExixcSHPgRco6tSHWPcLg), rev 38, 3 Nov 2026. The doc is the working copy; this file is the record. -->

# Ship tables into the plan tables — design

Nov 3, 2026 · @Daryl

## Goal

The two ship feeds write into the plan tables, and the ship tables are removed from ClickHouse. One table pair then holds every planned shipment from planned to shipped.

- `csnx-scwt_ship_hdr` writes `ct_master.scwt_plan_ship_hdr_raw` / `_current`.
- `csnx-scwt_ship_lin` writes `ct_master.scwt_plan_ship_lin_raw` / `_current`.
- `ct_master.scwt_ship_hdr_*`, `ct_master.scwt_ship_lin_*`, their `v_`/`vh_` views and `ct_reporting.rv_`/`rh_scwt_ship_hdr|lin` are dropped.

**Why.** CSnx moves a planned shipment from SCWT\_PLAN\_SHIP\_HDR/LIN to SCWT\_SHIP\_HDR/LIN when it ships. The ship tables are the final state of the plan. The CSV feeds keep rows that drop out of a file, so today the plan tables keep the old row for every shipped shipment. Writing the ship rows over the plan rows gives the final state, with header status 4 (shipped).

**Repo:** `worldwidechainstores/control-tower-poc`. **Data server:** ClickHouse Cloud (`eel0w2zdr2.eu-west-2.aws.clickhouse.cloud`), not the Docker `clickhouse` container.

## What is there today

All four feeds are CSV snapshot feeds (`load_mode` cdc, source CSV, `missing_rows` keep, `keep_history` true, `retention_months` 36). Checked on ClickHouse Cloud 3 Nov 2026.

| Feed | Feed id | Target today | Key | Rows in `_current` |
| --- | --- | --- | --- | --- |
| csnx-scwt\_plan\_ship\_hdr | 1a9e5d9a-b940-43e5-99d8-c28e41913575 | scwt\_plan\_ship\_hdr | cpy\_cd, ship\_facl, ship\_whse, plan\_shipment | 34,946 |
| csnx-scwt\_plan\_ship\_lin | 94e5a478-5f6b-4e97-a454-7e6f1d91e121 | scwt\_plan\_ship\_lin | + plan\_ship\_line | 2,043,177 |
| csnx-scwt\_ship\_hdr | a3960e62-d30a-4905-93ea-c955a09856db | scwt\_ship\_hdr | cpy\_cd, ship\_facl, ship\_whse, plan\_shipment | 102,981 |
| csnx-scwt\_ship\_lin | bc185986-800f-43a6-a691-784379cb7834 | scwt\_ship\_lin | + plan\_ship\_line | 8,549,069 |

**Facts the change depends on**

- The plan and ship tables use the same key, so a ship row replaces the plan row for the same shipment or line.
- Every `scwt_ship_hdr` row has `shipment_status = '4'` (shipped). No plan header row has ever had status 4.
- The plan tables hold old rows: 6,443 of the 6,451 status-1 plan shipments with a ship date before 27 Oct 2026 are in the ship table.
- Ship-only columns: header `seal`, `update_event`, `original_route`, `original_ship_date`, `compl_ship_xml_intf`; line `ref_plan_ship`, `ref_plan_ship_line`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`. The writer's drift ALTER adds them to the plan tables in `ensure()`.
- Plan-only columns: header `first_release`, `last_rtng_date`, `last_rtng_time`, `last_rtng_user`, `rtng_update_count`, `staging_location`, `subs_processed`; line `auto_apportion`. The writer inserts only the feed's mapped columns, so these take their defaults on a shipped row. No `dv_`, `kv_` or `agg_` object uses them.
- `_current` is `ReplacingMergeTree(_commitseq, is_deleted)`. A CSV load takes one `_commitseq` per file, from the file's modified time (`ct_csv_feed/sequence.py`). A plan file loaded after a ship file therefore overwrites the shipped row. This has already happened for 3 shipments.
- 82,638 ship header rows are seed rows with `_commitseq` 0.
- No dictionary reads the ship tables.

**Objects that read the ship tables**

| Object | Reads | Change |
| --- | --- | --- |
| `ct_reporting.dv_shipment_line` | `v_scwt_ship_lin`, `v_scwt_ship_hdr` | Read the plan tables with `shipment_status = '4'` |
| `ct_metric.agg_order_qty_mv`, `agg_orders_shipped_mv`, `agg_shipped_qty_mv` | `dv_shipment_line` | None; refresh after the view changes |
| `ct_reporting.rv_` / `rh_scwt_ship_hdr`, `rv_` / `rh_scwt_ship_lin` | `v_` / `vh_scwt_ship_*` | Drop |

**Measures that filter on header status**

`plan_pick_shippers`, `plan_pick_units`, `released_shippers` and `scratched_shippers` (all on `dv_planned_shipment_line`) filter `header_shipment_status_code != '4'`. After the change that filter removes every shipped shipment. See Measure filters.

## Decisions

| # | Decision | Status |
| --- | --- | --- |
| D1 | Plan ship header status `4` means shipped. | Settled by Daryl, 3 Nov 2026 |
| D2 | The ship feeds keep their own CSV files and feed ids. Only `target_table` changes. | Settled |
| D3 | A ship row always wins over a plan row for the same key, whatever order the files load in. Once shipped, a plan file cannot change the row. | Settled |
| D4 | Ship history goes into the plan `_raw` table as it is. `vh_`/`rh_` then show plan and ship changes for a shipment in one place. | Settled |
| D5 | Plan-only columns stay blank on a shipped row. | Settled |
| D6 | Scratch counts only on shipped shipments: `scratched_shippers` filters `header_shipment_status_code = '4'`. | Settled |
| D7 | Cancelled = header status 6 (deleted). CSnx has no separate cancelled status. The three plan measures exclude only 6. No plan header has status 6 today, so the filter removes nothing yet. Status 8 is not deleted: 636 of the 650 status-8 plan shipments are in the ship table and become status 4 after the copy. | **Settled by Daryl, 3 Nov 2026** |
| D8 | Plan lines under a shipped header with no ship line are deleted: a tombstone in plan \_current and a D row in plan \_raw, both in the final band (SQL Part 1b). 2,691 lines on 3 Nov 2026, all in one shipment dated 22 Oct. A plan file cannot bring them back. A later ship-line file that carries one wins, and the line returns as shipped. | Settled by Daryl, 3 Nov 2026 |
| D9 | Set final\_state through the API. Until the form fix in C1 ships, do not save the four feeds from the ct-config form: it rebuilds source\_config and drops final\_state. | Proposed |

Seen in the plan header today: `1`, `2`, `8`, `A`, `O`. Status `4` arrives with this change.

## Review, 3 Nov 2026

Checked against main `8b02ed8` and ClickHouse Cloud. The approach holds: the four feeds have the same keys, and the same type, nullability and transform on every shared column; the writer buffers and inserts per feed. The findings below are folded into this spec. The implementation plan is `docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md`.

| # | Finding | Where it is handled |
| --- | --- | --- |
| R1 | The ct-config feed form rebuilds `source_config` from its own fields (`toPayload.ts`), so any save drops `final_state`, `missing_rows`, `trim_char` and `audit`. | C1 adds the form fix; D9; run step 4 goes through the API |
| R2 | 2,691 plan lines sit under a shipped header with no ship line (one shipment, 22 Oct). | D8; SQL Part 1b; A5 |
| R3 | Ship rows still in `ct.replica` at the repoint would land without the final band. | Run step 3: wait for pending 0 and lag 0 |
| R4 | Part 4 left the four `tenant_scope` row policies behind. | SQL Part 4; A10 |
| R5 | `odata_views` lists `rv_scwt_ship_hdr` (enabled) and `rv_scwt_ship_lin`; the assistant catalogue has 14 ship rows. | Run step 9 |
| R6 | Part 1 doubled `_raw` history if run twice. | Deduplication tokens on every insert; Part 0 |
| R7 | Copied `_raw` rows kept their old version while later ship rows get the band. | Part 1 bands `_raw` too |
| R8 | Seed Now writes version 0, which loses to every plan row. | C1: `ct-batch` refuses to seed a `final_state` feed onto a table with rows |
| R9 | A2's SQL was split across cells by the pipe character in its regex. | A2 rewritten |
| R10 | Status 4 is a shipment-complete status, which `dv_shipment_due` and the question cards say CSnx lacks. | Out of scope; follow-up |

Smaller corrections: the CSV version is stamped when a load is published, not from the file's modified time (same conclusion). `reporting_90_smoke_tests.sql` has no ship-table checks to remove; it already counts `dv_shipment_line`. Step 10 runs through ct-api and needs no ClickHouse password.

## Code changes

All in `control-tower-poc`, on one branch, with tests. Merge and deploy before step 3 of the run steps.

### C1. Ship rows always win (D3)

File: `ct_csv_feed/sequence.py`, plus where `ct_csv_feed` reads `source_config` and calls `load_commitseq`.

1. Add `FINAL_BAND = 1 << 101`.
2. Add a feed setting `source_config.final_state` (bool, default false).
3. When it is true, a load's commitseq is `CSV_BAND | FINAL_BAND | micros`. Otherwise it stays `CSV_BAND | micros`.
4. `is_csv_sequence` stays true for both.
5. Refuse `final_state` on an audit-sourced feed (`ct_csv_feed/audit.py` builds its own commitseq). The ship feeds are not audit feeds.
6. Show and edit the setting on the feed form in ct-config (`ct_config/src/pages/batchFeeds`), and accept it in the API schema.

Result: every ship row is above every plan row (plan rows are below `2^101`). Ship rows still order among themselves by load time.

Tests: a `final_state` load beats a later plan load on the same key; two `final_state` loads still order by time; the value fits UInt128.

Also in C1 (review R1, R8):

- **ct-config keeps `source_config`.** `toPayload.ts` starts from the feed's existing `source_config` and overwrites only the keys the form edits, so `final_state`, `missing_rows`, `trim_char`, `audit` and `converted_from_db2` survive a save. The API refuses `final_state` together with `audit` (400).
- **Seed guard.** `ct-batch` refuses Seed Now for a `final_state` feed whose `_current` table already has rows: seed rows carry version 0 and would lose to every plan row.

### C2. One set of objects per table, not per feed

Two feeds now share one `target_table`. Everything that loops over feeds and makes objects from `target_table` must handle that.

- `ct_api/app/schema/generators/reporting_views.py` and `ct_api/app/schema/build.py`: build `rv_`/`rh_` once per (`target_schema`, `target_table`). `render_file` must not repeat a view.
- `ct_api/app/schema/generators/replica.py` and the Schema Manager registry: one table object per (`target_schema`, `target_table`). Its column list is the union of all feeds on that table, in the first feed's order, then the others' extra columns. Key columns must match across the feeds; refuse the save if they do not.
- `scripts/generate_ct_reporting.py`: same dedupe.
- `ct_api/app/schema/pipeline.py`: show both feeds pointing at one table.
- `ct_replica_writer`: no change. `ensure()` already runs `CREATE TABLE IF NOT EXISTS` and `ADD COLUMN IF NOT EXISTS` for each feed, and its views are `SELECT *`.

Tests: two feeds, one table, one `rv_` and one `rh_`; union of columns; mismatched keys refused.

### C3. Guard the scripts that drop by feed

`scripts/rebuild_replica_tables.py` drops `v_<t>`, `<t>_current` and `<t>_raw` for a feed. Run for a ship feed after this change, it would drop the plan tables. Also check `scripts/restore_csv_deletes.py` and `scripts/move_replicas_to_ct_master.py`.

- Before any drop, list the other enabled feeds on the same table.
- If there are any, stop and name them, unless `--shared-ok` is given.

### C4. `dv_shipment_line` reads the plan tables

- `clickhouse/schema/ct_reporting/view/dv_shipment_line.sql` and `scripts/clickhouse/reporting/reporting_40_curated_views.sql`: change `FROM ct_master.v_scwt_ship_lin` / `v_scwt_ship_hdr` to `v_scwt_plan_ship_lin` / `v_scwt_plan_ship_hdr`, and add `WHERE h.shipment_status = '4'`. Every column it uses exists in the plan tables. The full statement is in the SQL section.
- Add a Houseplant migration under `clickhouse/ch/migrations/` for the new `dv_shipment_line` and the drops in SQL part 4.
- `scripts/clickhouse/reporting/reporting_90_smoke_tests.sql`: remove checks on the ship objects; add `SELECT count() > 0 FROM ct_reporting.dv_shipment_line`.
- Regenerate `scripts/clickhouse/reporting/generated/ct_reporting_views.sql`.

### C5. Leave alone

- `scripts/db2/cdc/*` (DB2 CDC registrations). The feeds are on the CSV route.
- `dv_planned_shipment_line` and `dv_shipment_due`. They read the plan views and pick up shipped rows on their own.

## Run steps

Run in this order. Every SQL statement goes to ClickHouse Cloud. Steps 4 to 6 must happen with the CSV loader stopped.

1. **Confirm D7.** Done 3 Nov 2026: D7 = 6, D8 = delete.
2. **Deploy the code.** Merge C1 to C4. Rebuild and restart the changed services:

   ```
   docker compose up -d --build ct-api ct-config ct-csv-feed
   ```

   Do not use `--force-recreate` alone: it runs the old image.
3. **Stop the CSV loader**, so no file loads during the change:

   ```
   docker compose stop ct-csv-feed
   ```

   Then wait for the writers to catch up. Ship rows still in `ct.replica` at the repoint would land in the plan tables without the final band. `docker compose exec redis redis-cli XINFO GROUPS ct.replica` must show `pending` 0 and `lag` 0 for `replica-raw` and `replica-current`.
4. **Repoint the two ship feeds** through the API (D9): PATCH each feed with the new target\_table and its whole existing source\_config plus final\_state. Re-read both feeds afterwards and check the other source\_config keys survived.
   - `csnx-scwt_ship_hdr` (a3960e62-d30a-4905-93ea-c955a09856db): `target_table` = `scwt_plan_ship_hdr`, `source_config.final_state` = true.
   - `csnx-scwt_ship_lin` (bc185986-800f-43a6-a691-784379cb7834): `target_table` = `scwt_plan_ship_lin`, `source_config.final_state` = true.

   Then restart the writers, so `ensure()` adds the ship-only columns to the plan tables:

   ```
   docker compose restart ct-replica-raw ct-replica-current
   ```

   Check: `SELECT name FROM system.columns WHERE database = 'ct_master' AND table = 'scwt_plan_ship_hdr_current' AND name IN ('seal', 'update_event', 'original_route', 'original_ship_date', 'compl_ship_xml_intf')` returns 5 rows. The same check on `scwt_plan_ship_lin_current` for the 6 line columns returns 6.
5. **Copy the ship data into the plan tables.** Run SQL parts 0, 1, 1b and 2. All three checks must return 0.
6. **Point `dv_shipment_line` at the plan tables.** Run SQL part 3.
7. **Change the measure filters** (Measure filters section). Each save rebuilds the measure (about 20 to 40 seconds).
8. **Rebuild the reporting views.** Regenerate `rv_`/`rh_` so the plan views show the new columns:

   ```
   python scripts/clickhouse/reporting/reporting_10_generate_views.py generate --apply
   ```

   It runs through ct-api, so no ClickHouse password is needed.
9. **Drop the ship objects.** Run SQL part 4, which also drops the four row policies. Then delete the odata\_views rows for rv\_scwt\_ship\_hdr and rv\_scwt\_ship\_lin and the ship rows in ai\_catalog\_tables and ai\_catalog\_columns. Re-run ai\_catalog\_bootstrap.py --only ct\_master ct\_reporting, and run Schema → Check now on both targets.
10. **Start the CSV loader again:**

    ```
    docker compose start ct-csv-feed
    ```

    The next `SCWT_SHIP_HDR.csv` and `SCWT_SHIP_LIN.csv` load into the plan tables.
11. **Run the acceptance checks** (last section).

**Rollback before step 9:** set the two feeds' `target_table` back, restart the writers, run the old `dv_shipment_line` (in git), restore the measure filters. The ship tables are still there until step 9. The rows copied into the plan tables stay; they are correct shipped rows.

## SQL

Commit this as `scripts/clickhouse/oneoff/20261103_ship_into_plan.sql`. Daryl's copy is `Control Tower\Claude outputs\CT_ship_into_plan_backfill_v0.1.sql`. One statement per line, so it runs in DbVisualizer. Column lists were read from ClickHouse Cloud on 3 Nov 2026; re-read them if a feed's mapping changes before the run.

- Part 0 checks the plan tables before the first run: no row is in the final band yet, and every plan row is below it.
- Part 1 copies the ship tables into the plan tables. Every copied row, on `_current` and `_raw`, gets the final-state band (2^101), the same band C1 gives future ship loads. Every plan row is below it, checked 3 Nov 2026. Each insert has a fixed `insert_deduplication_token`, so a re-run adds nothing.
- Part 1b (D8) deletes the plan lines under a shipped header that have no ship line: a `D` row in `_raw`, then a final-band tombstone in `_current`. Count first; about 2,691 on 3 Nov 2026.
- Part 2 has three checks. All must return 0.
- Part 3 replaces `dv_shipment_line` and refreshes its three measures.
- Part 4 drops the ship objects, including the four `tenant_scope` row policies. Run it in step 9 only.

```sql
-- PART 0: pre-checks before the first run of Part 1.
-- Must return 0. If not, Part 1 has run before (its inserts carry deduplication tokens, so a re-run adds nothing, but find out why first).
SELECT count() FROM ct_master.scwt_plan_ship_hdr_current WHERE _commitseq >= bitShiftLeft(toUInt128(1), 101)
-- Both must return 1: every plan row is below the final band.
SELECT max(_commitseq) < bitShiftLeft(toUInt128(1), 101) FROM ct_master.scwt_plan_ship_hdr_current
SELECT max(_commitseq) < bitShiftLeft(toUInt128(1), 101) FROM ct_master.scwt_plan_ship_lin_current

-- PART 1: copy the ship rows into the plan tables.

-- hdr: current state. The ship row gets the final-state band (2^101), so it is above every plan row (spec C1).
INSERT INTO ct_master.scwt_plan_ship_hdr_current (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `shipment_status`, `ship_to_trader`, `pick_cycle`, `route`, `stop_number`, `pick_wave`, `pick_bseq`, `container_type`, `allow_sub_wot`, `allow_back_ship`, `order_type`, `ship_date`, `ship_day_code`, `load_point`, `total_lines`, `reweigh_lines`, `total_cases`, `total_weight`, `total_volume`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`, `xdoc_pallets_rcv`, `fulfillment_type`, `update_serial`, `maint_date`, `maint_time`, `maint_user`, `maint_tran`, `delivery_note`, `trader_type`, `whse_dept`, `change_ownership`, `trailer_id`, `compl_ship_intf`, `compl_scratch_intf`, `yard_schdint_done`, `delivery_id`, `sched_ship_time`, `send_yard_schdint`, `seal`, `dnote_number`, `original_route`, `original_ship_date`, `via_trader_type`, `via_trader_code`, `consignment_reference`, `initial_tracking_num`, `parcel_manifest_group`, `parcel_manifest`, `carrier`, `carrier_class`, `user_date_1`, `user_date_2`, `packing_profile`, `packing_status`, `packing_hold_reason`, `compl_ship_xml_intf`, `update_event`, `_commitseq`, `is_deleted`, `_commit_ts`, `_captured_at`) SELECT s.`tenant_id`, s.`cpy_cd`, s.`ship_facl`, s.`ship_whse`, s.`plan_shipment`, s.`shipment_status`, s.`ship_to_trader`, s.`pick_cycle`, s.`route`, s.`stop_number`, s.`pick_wave`, s.`pick_bseq`, s.`container_type`, s.`allow_sub_wot`, s.`allow_back_ship`, s.`order_type`, s.`ship_date`, s.`ship_day_code`, s.`load_point`, s.`total_lines`, s.`reweigh_lines`, s.`total_cases`, s.`total_weight`, s.`total_volume`, s.`xdoc_pr`, s.`xdoc_pr_ref`, s.`xdoc_trader`, s.`xdoc_trader_type`, s.`xdoc_pallets_rcv`, s.`fulfillment_type`, s.`update_serial`, s.`maint_date`, s.`maint_time`, s.`maint_user`, s.`maint_tran`, s.`delivery_note`, s.`trader_type`, s.`whse_dept`, s.`change_ownership`, s.`trailer_id`, s.`compl_ship_intf`, s.`compl_scratch_intf`, s.`yard_schdint_done`, s.`delivery_id`, s.`sched_ship_time`, s.`send_yard_schdint`, s.`seal`, s.`dnote_number`, s.`original_route`, s.`original_ship_date`, s.`via_trader_type`, s.`via_trader_code`, s.`consignment_reference`, s.`initial_tracking_num`, s.`parcel_manifest_group`, s.`parcel_manifest`, s.`carrier`, s.`carrier_class`, s.`user_date_1`, s.`user_date_2`, s.`packing_profile`, s.`packing_status`, s.`packing_hold_reason`, s.`compl_ship_xml_intf`, s.`update_event`, bitOr(s.`_commitseq`, bitShiftLeft(toUInt128(1), 101)) AS `_commitseq`, s.`is_deleted`, s.`_commit_ts`, s.`_captured_at` FROM ct_master.scwt_ship_hdr_current AS s FINAL WHERE s.is_deleted = 0 SETTINGS insert_deduplication_token = '20261103_ship_into_plan_hdr_current'

-- hdr: history. Every ship change row joins the plan history, in the final band like every later ship row.
INSERT INTO ct_master.scwt_plan_ship_hdr_raw (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `shipment_status`, `ship_to_trader`, `pick_cycle`, `route`, `stop_number`, `pick_wave`, `pick_bseq`, `container_type`, `allow_sub_wot`, `allow_back_ship`, `order_type`, `ship_date`, `ship_day_code`, `load_point`, `total_lines`, `reweigh_lines`, `total_cases`, `total_weight`, `total_volume`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`, `xdoc_pallets_rcv`, `fulfillment_type`, `update_serial`, `maint_date`, `maint_time`, `maint_user`, `maint_tran`, `delivery_note`, `trader_type`, `whse_dept`, `change_ownership`, `trailer_id`, `compl_ship_intf`, `compl_scratch_intf`, `yard_schdint_done`, `delivery_id`, `sched_ship_time`, `send_yard_schdint`, `seal`, `dnote_number`, `original_route`, `original_ship_date`, `via_trader_type`, `via_trader_code`, `consignment_reference`, `initial_tracking_num`, `parcel_manifest_group`, `parcel_manifest`, `carrier`, `carrier_class`, `user_date_1`, `user_date_2`, `packing_profile`, `packing_status`, `packing_hold_reason`, `compl_ship_xml_intf`, `update_event`, `_op`, `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at`) SELECT `tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `shipment_status`, `ship_to_trader`, `pick_cycle`, `route`, `stop_number`, `pick_wave`, `pick_bseq`, `container_type`, `allow_sub_wot`, `allow_back_ship`, `order_type`, `ship_date`, `ship_day_code`, `load_point`, `total_lines`, `reweigh_lines`, `total_cases`, `total_weight`, `total_volume`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`, `xdoc_pallets_rcv`, `fulfillment_type`, `update_serial`, `maint_date`, `maint_time`, `maint_user`, `maint_tran`, `delivery_note`, `trader_type`, `whse_dept`, `change_ownership`, `trailer_id`, `compl_ship_intf`, `compl_scratch_intf`, `yard_schdint_done`, `delivery_id`, `sched_ship_time`, `send_yard_schdint`, `seal`, `dnote_number`, `original_route`, `original_ship_date`, `via_trader_type`, `via_trader_code`, `consignment_reference`, `initial_tracking_num`, `parcel_manifest_group`, `parcel_manifest`, `carrier`, `carrier_class`, `user_date_1`, `user_date_2`, `packing_profile`, `packing_status`, `packing_hold_reason`, `compl_ship_xml_intf`, `update_event`, `_op`, bitOr(`_commitseq`, bitShiftLeft(toUInt128(1), 101)) AS `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at` FROM ct_master.scwt_ship_hdr_raw SETTINGS insert_deduplication_token = '20261103_ship_into_plan_hdr_raw'

-- lin: current state. The ship row gets the final-state band (2^101), so it is above every plan row (spec C1).
INSERT INTO ct_master.scwt_plan_ship_lin_current (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `customer_code`, `order_facl`, `order_whse`, `order_number`, `order_line`, `line_status`, `fulfilment_type`, `item_owner`, `item_facl`, `item_whse`, `item_code`, `item_pack_code`, `picked_weight`, `whse_sect`, `ship_source`, `update_serial`, `maint_date`, `maint_time`, `maint_user`, `maint_tran`, `order_qty`, `accepted_qty`, `adjusted_qty`, `released_qty`, `remaining_qty`, `shipped_qty`, `eb_bal_on_hand`, `order_reference`, `special_apportion`, `item_rwi`, `item_lotc`, `alw_full_palt_pick`, `customer_cost`, `pack_weight`, `retail_price`, `retail_for`, `retail_zone`, `pack_cube`, `invoice`, `orig_plan_ship_lin`, `substitution_flag`, `order_type`, `ref_plan_ship`, `ref_plan_ship_line`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`, `compl_scratch_intf`, `cust_oref`, `part_of_item`, `customer_boh`, `customer_on_order`, `customer_mdq`, `customer_on_promotion`, `_commitseq`, `is_deleted`, `_commit_ts`, `_captured_at`) SELECT s.`tenant_id`, s.`cpy_cd`, s.`ship_facl`, s.`ship_whse`, s.`plan_shipment`, s.`plan_ship_line`, s.`customer_code`, s.`order_facl`, s.`order_whse`, s.`order_number`, s.`order_line`, s.`line_status`, s.`fulfilment_type`, s.`item_owner`, s.`item_facl`, s.`item_whse`, s.`item_code`, s.`item_pack_code`, s.`picked_weight`, s.`whse_sect`, s.`ship_source`, s.`update_serial`, s.`maint_date`, s.`maint_time`, s.`maint_user`, s.`maint_tran`, s.`order_qty`, s.`accepted_qty`, s.`adjusted_qty`, s.`released_qty`, s.`remaining_qty`, s.`shipped_qty`, s.`eb_bal_on_hand`, s.`order_reference`, s.`special_apportion`, s.`item_rwi`, s.`item_lotc`, s.`alw_full_palt_pick`, s.`customer_cost`, s.`pack_weight`, s.`retail_price`, s.`retail_for`, s.`retail_zone`, s.`pack_cube`, s.`invoice`, s.`orig_plan_ship_lin`, s.`substitution_flag`, s.`order_type`, s.`ref_plan_ship`, s.`ref_plan_ship_line`, s.`xdoc_pr`, s.`xdoc_pr_ref`, s.`xdoc_trader`, s.`xdoc_trader_type`, s.`compl_scratch_intf`, s.`cust_oref`, s.`part_of_item`, s.`customer_boh`, s.`customer_on_order`, s.`customer_mdq`, s.`customer_on_promotion`, bitOr(s.`_commitseq`, bitShiftLeft(toUInt128(1), 101)) AS `_commitseq`, s.`is_deleted`, s.`_commit_ts`, s.`_captured_at` FROM ct_master.scwt_ship_lin_current AS s FINAL WHERE s.is_deleted = 0 SETTINGS insert_deduplication_token = '20261103_ship_into_plan_lin_current'

-- lin: history. Every ship change row joins the plan history, in the final band like every later ship row.
INSERT INTO ct_master.scwt_plan_ship_lin_raw (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `customer_code`, `order_facl`, `order_whse`, `order_number`, `order_line`, `line_status`, `fulfilment_type`, `item_owner`, `item_facl`, `item_whse`, `item_code`, `item_pack_code`, `picked_weight`, `whse_sect`, `ship_source`, `update_serial`, `maint_date`, `maint_time`, `maint_user`, `maint_tran`, `order_qty`, `accepted_qty`, `adjusted_qty`, `released_qty`, `remaining_qty`, `shipped_qty`, `eb_bal_on_hand`, `order_reference`, `special_apportion`, `item_rwi`, `item_lotc`, `alw_full_palt_pick`, `customer_cost`, `pack_weight`, `retail_price`, `retail_for`, `retail_zone`, `pack_cube`, `invoice`, `orig_plan_ship_lin`, `substitution_flag`, `order_type`, `ref_plan_ship`, `ref_plan_ship_line`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`, `compl_scratch_intf`, `cust_oref`, `part_of_item`, `customer_boh`, `customer_on_order`, `customer_mdq`, `customer_on_promotion`, `_op`, `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at`) SELECT `tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `customer_code`, `order_facl`, `order_whse`, `order_number`, `order_line`, `line_status`, `fulfilment_type`, `item_owner`, `item_facl`, `item_whse`, `item_code`, `item_pack_code`, `picked_weight`, `whse_sect`, `ship_source`, `update_serial`, `maint_date`, `maint_time`, `maint_user`, `maint_tran`, `order_qty`, `accepted_qty`, `adjusted_qty`, `released_qty`, `remaining_qty`, `shipped_qty`, `eb_bal_on_hand`, `order_reference`, `special_apportion`, `item_rwi`, `item_lotc`, `alw_full_palt_pick`, `customer_cost`, `pack_weight`, `retail_price`, `retail_for`, `retail_zone`, `pack_cube`, `invoice`, `orig_plan_ship_lin`, `substitution_flag`, `order_type`, `ref_plan_ship`, `ref_plan_ship_line`, `xdoc_pr`, `xdoc_pr_ref`, `xdoc_trader`, `xdoc_trader_type`, `compl_scratch_intf`, `cust_oref`, `part_of_item`, `customer_boh`, `customer_on_order`, `customer_mdq`, `customer_on_promotion`, `_op`, bitOr(`_commitseq`, bitShiftLeft(toUInt128(1), 101)) AS `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at` FROM ct_master.scwt_ship_lin_raw SETTINGS insert_deduplication_token = '20261103_ship_into_plan_lin_raw'

-- PART 1b (D8): delete the plan lines under a shipped header that have no ship line. Reads the ship views, so run it before Part 4.
-- Count first: about 2,691 on 3 Nov 2026, all in one shipment dated 22 Oct.
SELECT count() FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_ship_hdr) AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin)

-- history first (the tombstone below hides these rows from v_): one D row per line, key columns only.
INSERT INTO ct_master.scwt_plan_ship_lin_raw (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `_op`, `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at`) SELECT l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line, 'D', bitOr(bitOr(bitShiftLeft(toUInt128(1), 100), bitShiftLeft(toUInt128(1), 101)), toUInt128(toUnixTimestamp64Micro(now64(6)))), toUInt128(rowNumberInAllBlocks()), now64(3), now64(3) FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_ship_hdr) AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin) SETTINGS insert_deduplication_token = '20261103_ship_into_plan_d8_raw'

-- current state: a tombstone in the final band, so FINAL drops the line and no plan file can bring it back.
INSERT INTO ct_master.scwt_plan_ship_lin_current (`tenant_id`, `cpy_cd`, `ship_facl`, `ship_whse`, `plan_shipment`, `plan_ship_line`, `_commitseq`, `is_deleted`, `_commit_ts`, `_captured_at`) SELECT l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line, bitOr(bitOr(bitShiftLeft(toUInt128(1), 100), bitShiftLeft(toUInt128(1), 101)), toUInt128(toUnixTimestamp64Micro(now64(6)))), 1, now64(3), now64(3) FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_ship_hdr) AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin) SETTINGS insert_deduplication_token = '20261103_ship_into_plan_d8_current'

-- PART 2: checks. All three must return 0.

-- Every shipped header is now status 4 in the plan table.
SELECT count() FROM ct_master.v_scwt_ship_hdr AS s LEFT ANTI JOIN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_plan_ship_hdr WHERE shipment_status = '4') AS p USING (tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment)

-- Every shipped line is now in the plan table under a status 4 header.
SELECT count() FROM ct_master.v_scwt_ship_lin AS s LEFT ANTI JOIN (SELECT l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line FROM ct_master.v_scwt_plan_ship_lin AS l INNER JOIN ct_master.v_scwt_plan_ship_hdr AS h USING (tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment) WHERE h.shipment_status = '4') AS p USING (tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line)

-- No plan line is left under a shipped header without a ship line (D8).
SELECT count() FROM ct_master.v_scwt_plan_ship_lin AS l WHERE (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment) IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment FROM ct_master.v_scwt_plan_ship_hdr WHERE shipment_status = '4') AND (l.tenant_id, l.cpy_cd, l.ship_facl, l.ship_whse, l.plan_shipment, l.plan_ship_line) NOT IN (SELECT tenant_id, cpy_cd, ship_facl, ship_whse, plan_shipment, plan_ship_line FROM ct_master.v_scwt_ship_lin)

-- PART 3: dv_shipment_line reads the plan tables. Run only after all three checks return 0.
CREATE OR REPLACE VIEW ct_reporting.dv_shipment_line DEFINER = CURRENT_USER SQL SECURITY DEFINER AS SELECT l.tenant_id AS tenant_id, l.cpy_cd AS company_code, l.ship_facl AS facility_code, l.ship_whse AS warehouse_code, l.plan_shipment AS shipment_no, l.plan_ship_line AS shipment_line, l.customer_code AS customer_code, l.order_number AS order_number, l.order_line AS order_line, l.line_status AS line_status_code, l.order_type AS order_type_code, l.item_owner AS item_owner, l.item_code AS item_code, dictGet('ct_reporting.item_dict', 'item_desc', tuple(l.tenant_id, l.cpy_cd, l.item_owner, l.item_code)) AS item_description, l.order_qty AS order_qty, l.accepted_qty AS accepted_qty, l.shipped_qty AS shipped_qty, l.remaining_qty AS remaining_qty, l.picked_weight AS picked_weight, 1 AS line_count, toUInt8((l.shipped_qty >= l.order_qty) AND (l.order_qty > 0)) AS is_line_filled, h.shipment_status AS header_shipment_status_code, h.ship_to_trader AS header_ship_to_trader, h.route AS header_route, h.ship_date AS header_ship_date, h.total_lines AS header_total_lines, h.total_cases AS header_total_cases, h.total_weight AS header_total_weight, parseDateTimeBestEffortOrNull(concat(toString(l.maint_date), ' ', replaceAll(l.maint_time, '.', ':'))) AS as_at FROM ct_master.v_scwt_plan_ship_lin AS l INNER JOIN ct_master.v_scwt_plan_ship_hdr AS h ON (h.tenant_id = l.tenant_id) AND (h.cpy_cd = l.cpy_cd) AND (h.ship_facl = l.ship_facl) AND (h.ship_whse = l.ship_whse) AND (h.plan_shipment = l.plan_shipment) WHERE h.shipment_status = '4'

-- Rebuild the three measures on dv_shipment_line now, not at the next hourly refresh.
SYSTEM REFRESH VIEW ct_metric.agg_order_qty_mv
SYSTEM REFRESH VIEW ct_metric.agg_orders_shipped_mv
SYSTEM REFRESH VIEW ct_metric.agg_shipped_qty_mv

-- PART 4 (run step 9): drop the ship objects (consumer views, then ct_master views, then row policies, then tables).
DROP VIEW IF EXISTS ct_reporting.rv_scwt_ship_hdr
DROP VIEW IF EXISTS ct_reporting.rh_scwt_ship_hdr
DROP VIEW IF EXISTS ct_reporting.rv_scwt_ship_lin
DROP VIEW IF EXISTS ct_reporting.rh_scwt_ship_lin
DROP VIEW IF EXISTS ct_master.v_scwt_ship_hdr
DROP VIEW IF EXISTS ct_master.vh_scwt_ship_hdr
DROP VIEW IF EXISTS ct_master.v_scwt_ship_lin
DROP VIEW IF EXISTS ct_master.vh_scwt_ship_lin
DROP ROW POLICY IF EXISTS tenant_scope ON ct_master.scwt_ship_hdr_current
DROP ROW POLICY IF EXISTS tenant_scope ON ct_master.scwt_ship_hdr_raw
DROP ROW POLICY IF EXISTS tenant_scope ON ct_master.scwt_ship_lin_current
DROP ROW POLICY IF EXISTS tenant_scope ON ct_master.scwt_ship_lin_raw
DROP TABLE IF EXISTS ct_master.scwt_ship_hdr_current
DROP TABLE IF EXISTS ct_master.scwt_ship_hdr_raw
DROP TABLE IF EXISTS ct_master.scwt_ship_lin_current
DROP TABLE IF EXISTS ct_master.scwt_ship_lin_raw
```

## Measure filters

Change these in ct-config (Measures), or with `PUT /api/v1/accumulators/{id}` sending the whole measure with the new `filter`. `6` is the cancelled (deleted) code from D7. Each save rebuilds the measure.

| Measure | Filter today | New filter | Why |
| --- | --- | --- | --- |
| `plan_pick_shippers` | `header_shipment_status_code != '4'` | `header_shipment_status_code != '6'` | Keep shipped shipments in the plan |
| `plan_pick_units` | `header_shipment_status_code != '4'` | `header_shipment_status_code != '6'` | Same |
| `released_shippers` | `header_shipment_status_code != '4'` | `header_shipment_status_code != '6'` | Same |
| `scratched_shippers` | `header_shipment_status_code != '4'` | `header_shipment_status_code = '4'` | Scratch counts only once a shipment has shipped (D6) |

Measures on `dv_shipment_line` (`order_qty`, `orders_shipped`, `shipped_qty`) keep their filters. The view now only returns status 4 rows.

Measures on `dv_shipment_due` (`shipments_due`, `shipments_closed`, `shipment_lines_open`) have no status filter. They will include shipped shipments, which is the intent.

After the changes, update the CSNX-15248 tickets whose metrics use these measures, starting with CSNX-15266 (M-005 Scratch %).

## Acceptance checks and documents

The change is done when every check below passes on ClickHouse Cloud.

| # | Check | SQL | Expect |
| --- | --- | --- | --- |
| A1 | Shipped headers in the plan table | `SELECT count() FROM ct_master.v_scwt_plan_ship_hdr WHERE shipment_status = '4'` | 102,981 or more |
| A2 | No ship tables left | `SELECT count() FROM system.tables WHERE database IN ('ct_master','ct_reporting') AND match(name, 'scwt_ship_(hdr\|lin)')` | 0 |
| A3 | Old plan rows replaced | `SELECT count() FROM ct_master.v_scwt_plan_ship_hdr WHERE shipment_status = '1' AND ship_date < '2026-10-27'` | 8 or fewer (was 6,451) |
| A4 | Ship rows are in the final-state band | `SELECT countIf(_commitseq < bitShiftLeft(toUInt128(1), 101)) FROM ct_master.scwt_plan_ship_hdr_current FINAL WHERE shipment_status = '4'` | 0 |
| A5 | `dv_shipment_line` has rows | `SELECT count() FROM ct_reporting.dv_shipment_line` | Exactly the `v_scwt_ship_lin` count before step 9 (8,549,069 on 3 Nov 2026). After D8 nothing else is left under a status-4 header |
| A6 | Measures rebuilt | `SELECT measure_id, status, last_exception FROM ct_reporting.kv__status WHERE measure_id IN ('plan_pick_shippers','plan_pick_units','released_shippers','scratched_shippers','order_qty','orders_shipped','shipped_qty')` | All refreshed, no exception |
| A7 | Scratch only on shipped | `SELECT count() FROM ct_metric.agg_scratched_shippers` | Rows only for ship dates that have shipped |
| A8 | Next ship CSV load lands in the plan tables | After step 10, `ct.csv.status` in Redis shows both ship feeds published, and A1 rises | Yes |
| A9 | Smoke tests | `scripts/clickhouse/reporting/reporting_90_smoke_tests.sql` | All pass |
| A10 | No orphan row policies | `SELECT count() FROM system.row_policies WHERE match(table, '^scwt_ship_')` | 0 |
| A11 | A plan load after a ship load does not win | Re-run A3 and A4 after the next SCWT\_PLAN\_SHIP\_\* drop | A4 still 0, A3 not risen |
| A12 | Nightly checks clear | Beacon alerts odata-catalog-check, tenant-scope-check, schema-check-test | None raised the next morning |

**Documents to update after the change**

- [ ] Architecture v1.4 → v1.5: the ship feeds write the plan tables; the final-state band; table count.
- [ ] DDL guide (Claude Doc): `dv_shipment_line`; remove the ship objects.
- [ ] Confluence PCT space: the Architecture and DDL Guide child pages.
- [ ] FRD table checklist: CSnx still sends 120 tables; ClickHouse holds 118 replica table pairs.
- [ ] CSNX-15248 tickets whose metrics use the four changed measures, starting with CSNX-15266 (M-005 Scratch %).
