# Pallet tables: a change stream from the audit tables, and end-of-day positions from history

Date: 2026-10-17 (revised the same day). Status: proposed. Owner: Daryl. DDL: `clickhouse/snapshots/pallet_eod.sql`.

## Problem

`SCWT_PALLET` and `SCWT_PALLET_DETAIL` are the only two tables still on the old path: `db2` source, `snapshot_append` load mode, landing in `ct_master.snapshot_pallet` and `snapshot_pallet_detail`. Checked on Cloud 16-17 Oct 2026:

* Each table holds exactly two snapshot dates, 18 Sep and 6 Oct, with identical row counts (58,155 pallets; 65,953 detail rows). That is two manual Seed Now runs, not a nightly job. `dv_inventory_position` reads `snapshot_pallet_detail`.
* There is no `scwt_pallet_current` / `scwt_pallet_detail_current`, so the live pallet tables are not replicated at all. `scwt_shipped_pallet*` is despatched pallets only.
* `current_location` carries trailing spaces (`'MA04B4         '`), as do other CHAR codes (`release_cycle '40 '`). Warehouse 02's location table has them too: joins to `v_location` matched 405 of 47,614 detail rows until both sides were trimmed; with trimming, 47,612. Warehouse 02 still matches only 1,406 of 18,339 and needs a separate look. The key columns are not padded (`"CLICK"`, `"1"`, `"01"`, numeric sequences).

The FRD needs three things from these tables: what is on hand now (M-018, slot occupancy for M-017), what was on hand at the end of every day (inventory position trend, `dv_inventory_position`), and the pallets created for each receipt (M-031).

**How data arrives.** The DB2 server is gone; this PC works from customer extracts. The `SCWT_*` table drops arrive every one to two days, not nightly (all 118 files in `data/csv` are from 15 Oct). In production the data will be a continuous stream. For pallets there is something closer to that stream already: the CSnx audit tables `SCWA_PALLET` and `SCWA_PALLET_DETAIL`, which record every insert, update and delete with its time. An end-of-day copy taken at a fixed hour from the latest drop would repeat a stale day; one built from change times is right whatever the delivery cadence.

## The audit tables

`CSNX.SCWA_PALLET` and `CSNX.SCWA_PALLET_DETAIL` hold every column of their `SCWT_` table plus:

| Column | Meaning |
|---|---|
| `AUDIT_ACTION` | `I` insert, `UB` update before-image, `UA` update after-image, `D` delete (the row as it was) |
| `AUDIT_DATE`, `AUDIT_TIME` | together, the moment of the change, Johannesburg wall-clock, to the second (`TIME`) |
| `AUDIT_ID` | DB2 identity, unique and increasing: the order of changes, including several in one second |
| `AUDIT_USER`, `AUDIT_TRAN`, `AUDIT_IFLAG` | who / which transaction; not replicated |

Every column of the current CSV drops is present in the audit tables. The audit tables also carry columns the drops do not: pallet `BOND_QTY`, `BOND_ROTATION_CODE`, `BOND_STAT`, `LOAD_LEVEL`, `LOAD_POSITION`, `PARENT_PALLET_SEQ`, `ROUTE_VERIFIED`, `ROUTE_VERIFY_USER`; detail `DAMAGED_QTY`, `NET_COST`, `ORIG_PALLET_QTY`, `RELEX_IFLAG`. They are left out (D10) so the audit and the drop describe the same columns.

## Decisions

* **D1. One cdc feed per table, converted in place.** The existing `csnx-scwt_pallet` and `scwt_pallet_detail` feeds become `load_mode = cdc`, source `csv`, landing in `ct_master.scwt_pallet_raw/_current` and `scwt_pallet_detail_raw/_current` with `v_`/`vh_` views, and `rv_`/`rh_` after step 10. Converting in place (as `scripts/convert_feeds_to_csv.py` does, with a backup) keeps the feed names (they are unique, so a new feed of the same name cannot be added beside the old one), the keys (`cpy_cd, facl, whse, pallet_seq`; detail `cpy_cd, facl, whse, pld_seq, pallet_seq`) and the column mapping. `add_feeds_from_catalog.py` needs a DB2 catalogue extract, which is no longer available. `keep_history = true`.
* **D2. For these two feeds the change source is the audit table, not the drop.** Their `source_config` names the audit file (below). `ct-csv-feed` does not diff the `SCWT_PALLET*` drops of an audit-sourced feed; a drop is used only to check the replica (D6). Two sources for one table would fight over versions.
* **D3. The starting state is derived backwards from a snapshot taken with the audit pull.** The first pull is the last 10 days of `SCWA_*` plus the `SCWT_*` tables extracted at the end of the same pull. For each key, its state at the window start `T0` (just before the earliest audit row) is:
  * earliest audit row `I`: the key did not exist at `T0`;
  * earliest audit row `UB` or `D`: that row image;
  * no audit rows: the snapshot row (the key did not change in the window).

  That is a complete `T0` state, published as inserts with `commit_ts = T0`. `T0` must be inside the audit retention, so it is also the earliest day an end-of-day position exists for.
* **D4. Changes are replayed in `AUDIT_ID` order, each at its own time.** `I` → insert, `UA` → update, `D` → delete; `UB` is used only by D3 and to detect a key change: when a `UB`/`UA` pair (consecutive `AUDIT_ID`s) has different keys, the old key is deleted and the new one inserted. `commit_ts` = `AUDIT_DATE + AUDIT_TIME` read as Africa/Johannesburg, stored in UTC. `commitseq` = `CSV_BAND | (epoch_seconds << 40) | AUDIT_ID`, so it rises with every change even within a second, stays in the CSV band (`>= 2^100`, `AUDIT_ID < 2^31 < 2^40`), and the `T0` seed (`AUDIT_ID` 0) sorts before every replayed change. `_current` is `ReplacingMergeTree(_commitseq, is_deleted)`, so the version alone decides; a tie would pick an arbitrary row, hence the `AUDIT_ID` in it.
* **D5. Replay goes through `ct.replica`, paced.** The envelope is the one `ct-csv-feed` already publishes (`publisher.py`), with `ct-csv-feed`'s high-water pacing, so a large pull cannot overrun the stream's 1,000,000-entry `MAXLEN`. The replica writers apply the mapping, stamp `tenant_id` and maintain both tables, as for every other feed. A new `ct-csv-feed` command: `python service.py audit-load <feed>`.
* **D6. Every pull is checked against its snapshot.** After the replay, `_current FINAL` must equal the `SCWT_*` snapshot key for key, on the mapped columns, after trimming (`python service.py reconcile <feed>`). A difference means audit rows are missing from the pull; the command lists the keys. On the first pull this also proves D3: replaying forward from the derived `T0` reproduces the snapshot.
* **D7. Later pulls continue from a watermark.** Each later pull (every one to two days) supplies `SCWA_*` rows after the last `AUDIT_ID` loaded, which `.state` records per feed (`data/csv/.state/`, kept across restarts like the CSV baselines); `audit-load` publishes only those, then `reconcile` checks the snapshot that came with it. That is the stream, delivered in batches; a live feed later replaces the batch with the same messages.
* **D8. End of day is computed from history by commit time.** The position at the end of day D is, per key, the latest version with `_commit_ts < D + 1 day` (Johannesburg midnight), unless that version is a delete. One parameterised view holds the query (`ct_master.pallet_detail_asof(cutoff)`, `pallet_asof(cutoff)`); a refreshable materialised view runs it at 00:30 Johannesburg for the day just ended and appends to `ct_master.pallet_detail_eod` / `pallet_eod`. The first pull's ten days are filled by running the same query for each past day. A late change or a missed night is fixed by running that day again.
* **D9. The end-of-day tables are ReplacingMergeTree on `(tenant_id, snapshot_date, key)`,** so running a day twice replaces rather than doubles it. Readers use `FINAL`, as `dv_inventory_position` already does. Three-year TTL on `snapshot_date` (FRD retention for history tables).
* **D10. The audit-only columns are not replicated for now.** Adding them later means adding them to the feed mapping and to the drop extract together, so the reconcile still compares like with like.
* **D11. CHAR values are right-trimmed for these two feeds only** (`source_config.trim_char = true`, applied in the seed, the replay and the reconcile). Trimming in `ct-csv-feed` for all 117 feeds at once would make every padded value differ from its saved baseline, so the next drop would republish nearly every row of every table, more than the stream holds. Other feeds can opt in one at a time, each with a re-seed and a new baseline. Until a feed trims, `dv_` joins trim both sides.
* **D12. The refresh times are UTC in the DDL.** ClickHouse Cloud runs schedules in UTC (checked: `timezone()` = UTC). 00:30 Johannesburg (UTC+2, no daylight saving) = 22:30 UTC, `OFFSET 22 HOUR 30 MINUTE`. A manual run after midnight Johannesburg computes the day that has just ended, which is the intent.
* **D13. Tenant policies.** The four new replica tables and both `_eod` tables carry `tenant_id`, so they need the `tenant_scope` row policy: run reporting step 70 `policies` after they exist (the nightly tenant check flags any table without one).
* **D14. Retire the two `snapshot_pallet*` tables** once `dv_inventory_position` reads `pallet_detail_eod` and a month of nights has passed: keep them for that month, then drop.

What this gives: an end-of-day position that is the state at midnight, built from the change times themselves, the same whether the changes arrive in a batch every two days or as a live stream. The window cannot go back further than the first audit pull.

## Feed configuration

```json
{
  "source": "csv",
  "file": "SCWT_PALLET_DETAIL.csv",
  "missing_rows": "delete",
  "trim_char": true,
  "audit": {
    "file": "SCWA_PALLET_DETAIL.csv",
    "id": "AUDIT_ID", "action": "AUDIT_ACTION", "date": "AUDIT_DATE", "time": "AUDIT_TIME",
    "timezone": "Africa/Johannesburg"
  }
}
```

`missing_rows = delete` is still right for pallets (a pallet absent from a full snapshot has gone), and it is what `reconcile` assumes: the `SCWT_*` extract must be complete, never a partial drop, or reconcile reports missing pallets that are really on hand.

## Objects

| Object | Engine | What |
|---|---|---|
| `ct_master.scwt_pallet_raw/_current`, `v_`, `vh_` | replica writers | pallet headers, every version |
| `ct_master.scwt_pallet_detail_raw/_current`, `v_`, `vh_` | replica writers | pallet lines, every version |
| `ct_master.pallet_asof`, `pallet_detail_asof` | parameterised view | the position at `cutoff`, from `vh_` |
| `ct_master.pallet_eod`, `pallet_detail_eod` | ReplacingMergeTree, by month | one row per pallet (line) per day |
| `ct_master.pallet_eod_mv`, `pallet_detail_eod_mv` | refreshable MV, APPEND, 00:30 | the day just ended |
| `ct_reporting.rv_scwt_pallet*`, `rh_scwt_pallet*` | step 10 | consumer views of the live tables |
| `ct_reporting.dv_inventory_position` | step 40, changed | reads `pallet_detail_eod` instead of `snapshot_pallet_detail` |
| `ct_reporting.dv_pallet_position` | step 40, new | one row per pallet per day from `pallet_eod` |

The `_eod` tables take their column list from `v_` at creation time (`CREATE TABLE … AS SELECT … WHERE 0`) with `snapshot_date` first. If the mapping gains a column, add it to the `_eod` table with `ALTER TABLE … ADD COLUMN` before the next refresh, or the refresh fails on a column-count mismatch (`system.view_refreshes` shows it).

## Steps

1. **Pull.** From CSnx: `SCWA_PALLET` and `SCWA_PALLET_DETAIL` for the last 10 days, then `SCWT_PALLET` and `SCWT_PALLET_DETAIL` straight after, all as CSV in the format of the other drops (header row, quoted strings), into `data/csv`.
2. **Build** (code, one PR): `audit-load` and `reconcile` in `ct-csv-feed`, `trim_char`, skipping the drop diff for audit-sourced feeds; tests for D3's derivation, D4's ordering and key changes, the watermark, trimming and the reconcile.
3. **Convert the feeds** (D1) with the `source_config` above; disable them while converting so nothing runs half-configured. Enable; wait for the writers to create the tables (about 90 s).
4. **Load.** `docker compose exec ct-csv-feed python service.py audit-load scwt_pallet_detail` (and `csnx-scwt_pallet`), then `reconcile` for each. Expect zero differences; otherwise go back to step 1 for the missing audit rows.
5. **End of day.** Run `clickhouse/snapshots/pallet_eod.sql` on Cloud as `default`: the as-of views, the `_eod` tables, the refreshes, and the fill of the window's past days.
6. **Step 70** `policies`, then `check` (D13).
7. **Step 10** for `rv_`/`rh_`; **step 40** with the repointed `dv_inventory_position`, the new `dv_pallet_position` and `dv_location.has_pallet` on `pallet_detail_eod` (section "Views"); **step 90**.
8. **Each later pull:** the new `SCWA_*` rows and the `SCWT_*` snapshot into `data/csv`, then `audit-load` and `reconcile`. Rerun the end-of-day fill for any day whose changes arrived after its 00:30 run.
9. **After one month:** drop `ct_master.snapshot_pallet` and `snapshot_pallet_detail` (D14).

## The position as of a moment

The as-of view, for pallet lines (headers the same on their key):

```sql
CREATE OR REPLACE VIEW ct_master.pallet_detail_asof AS
SELECT * EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM (
    SELECT *
    FROM ct_master.vh_scwt_pallet_detail
    WHERE _commit_ts < {cutoff:DateTime64(3)}
    ORDER BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, _commitseq DESC
    LIMIT 1 BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
)
WHERE _op != 'D';
```

Filling or redoing one day:

```sql
INSERT INTO ct_master.pallet_detail_eod
SELECT toDate('2026-10-20') AS snapshot_date, *
FROM ct_master.pallet_detail_asof(cutoff = toDateTime64('2026-10-21 00:00:00', 3, 'Africa/Johannesburg'));
```

The scan reads every version up to the cutoff, which is fine at this volume (a pull of 10 days plus the `T0` seed). If it grows, `day D = day D-1 + the changes during D` is the incremental form; not needed for the POC.

## Views (step 40 changes)

```sql
-- dv_inventory_position — one row per pallet line per end-of-day position.
-- snapshot_date is a mandatory grouping dimension (summing across dates counts the
-- same pallet once per day).
CREATE OR REPLACE VIEW ct_reporting.dv_inventory_position
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id, t.snapshot_date,
    t.cpy_cd AS company_code, t.facl AS facility_code, t.whse AS warehouse_code,
    t.item_owner, t.item_code,
    dictGet('ct_reporting.item_dict', 'item_desc',
            tuple(t.tenant_id, t.cpy_cd, t.item_owner, t.item_code)) AS item_description,
    t.current_location AS location_code,
    dictGet('ct_reporting.location_dict', 'whse_sect',
            tuple(t.tenant_id, t.cpy_cd, t.facl, t.whse, t.current_location)) AS section_code,
    t.inventory_stat AS inventory_status_code, t.inventory_type AS inventory_type_code,
    t.lot_code, t.pr AS receipt_no, t.pr_line AS receipt_line,
    t.pallet_seq AS pallet_id, t.pld_seq AS pallet_line,
    t.pallet_qty AS on_hand_qty, t.pallet_avail_qty AS available_qty,
    t.pallet_weight, 1 AS pallet_line_count,
    t.date_received, t.create_date AS pallet_created_date
FROM ct_master.pallet_detail_eod AS t FINAL;

-- dv_pallet_position — one row per pallet (header) per end-of-day position.
CREATE OR REPLACE VIEW ct_reporting.dv_pallet_position
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    t.tenant_id, t.snapshot_date,
    t.cpy_cd AS company_code, t.facl AS facility_code, t.whse AS warehouse_code,
    t.pallet_seq AS pallet_id, t.item_owner,
    t.curr_location AS location_code, t.whse_sect AS section_code,
    t.inventory_stat AS inventory_status_code, t.inventory_type AS inventory_type_code,
    t.container_type AS container_type_code, t.customer_code, t.ship_date, t.ship_route AS route,
    t.pallet_weight, t.pallet_cube, t.pallet_lines, t.pallet_cases, t.pallet_height,
    1 AS pallet_count,
    toUInt8(t.being_received NOT IN ('', 'N')) AS is_being_received,
    toUInt8(t.hold_reason != '') AS is_on_hold
FROM ct_master.pallet_eod AS t FINAL;
```

The location joins need no `trimRight` here because these two feeds trim on the way in (D11); `location_dict` is keyed on the location table's codes, which still need trimming on their side until that feed trims too. `dv_location.has_pallet` changes from `snapshot_pallet_detail` to `pallet_detail_eod` at its latest `snapshot_date`.

## Measures this unlocks

| FRD | Measure | Source |
|---|---|---|
| M-017 | reserve slots with a pallet (snapshot) | dv_location.has_pallet, now current |
| M-018 | items with available stock / items ranged (snapshot) | dv_inventory_position, available_qty > 0 |
| M-031 | pallets created for a receipt | `rh_scwt_pallet_detail` (every version, so pallets already gone are counted); `dv_inventory_position` only while on hand |
| M-061/062 | cube utilisation | dv_pallet_position.pallet_cube by location, against slot cube |
| — | stock on hand trend, days of cover | dv_inventory_position by snapshot_date |

## Open

1. Volume: how many audit rows a day, which sets how fast `audit-load` can publish (the high-water pacing handles any size, it only takes longer).
2. Warehouse 02 location codes: why only 1,406 of 18,339 detail rows match after trimming.
3. Whether to replicate the audit-only columns (D10).
4. Whether `ct-csv-feed` should pick up new `SCWA_*` files by itself, as it does drops, or keep `audit-load` a command for the POC.
