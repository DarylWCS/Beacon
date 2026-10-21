# Pallet tables: a change stream from the audit tables, and end-of-day positions from history

Date: 2026-10-17 (revised the same day). Status: built 17 Oct (see "Built" at the end). Owner: Daryl. DDL: `clickhouse/snapshots/pallet_eod.sql`.

## Problem

`SCWT_PALLET` and `SCWT_PALLET_DETAIL` are the only two tables still on the old path: `db2` source, `snapshot_append` load mode, landing in `ct_master.snapshot_pallet` and `snapshot_pallet_detail`. Checked on Cloud 16-17 Oct 2026:

* Each table holds exactly two snapshot dates, 18 Sep and 6 Oct, with identical row counts (58,155 pallets; 65,953 detail rows). That is two manual Seed Now runs, not a nightly job. `dv_inventory_position` reads `snapshot_pallet_detail`.
* There is no `scwt_pallet_current` / `scwt_pallet_detail_current`, so the live pallet tables are not replicated at all. `scwt_shipped_pallet*` is despatched pallets only.
* `current_location` carries trailing spaces (`'MA04B4         '`), as do other CHAR codes (`release_cycle '40 '`); the key columns are not padded (`"CLICK"`, `"1"`, `"01"`, numeric sequences). Against the location dictionary (`ct_reporting.location_dict`, keyed on `tenant_id, cpy_cd, loc_facl, loc_whse, location`), trimming the pallet side gives 47,612 of 47,614 warehouse 01 detail rows but only **1,406 of 18,339** in warehouse 02. The reason (checked 17 Oct): warehouse 02's **location** codes are stored padded to 14 characters (`'AA01A         '`, 23,566 of its 25,791 locations), warehouse 01's trimmed. The dictionary keeps the stored code, so a trimmed pallet location cannot find a padded warehouse 02 one. Trimming both sides matches every location in both warehouses (15,752 of 15,752 distinct in 02). Fix: D15.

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

### The first pull (profiled 17 Oct)

| | `SCWA_PALLET` | `SCWA_PALLET_DETAIL` |
|---|---|---|
| rows | 5,147,467 | 5,035,116 |
| window | 6 Oct 00:00:01 → 17 Oct 20:27 | 6 Oct 00:00:01 → 17 Oct 20:37 |
| per weekday / weekend day | 520–600k / 11–39k | 505–590k / 10–39k |
| I / UB / UA / D | 86,216 / 2,488,452 / 2,485,432 / 87,367 | 93,425 / 2,425,070 / 2,422,050 / 94,571 |
| keys | 139,524 | 147,269 |
| facility / warehouse | 1/01, 1/02, 2/01, 3/08 | the same |

What the data says about replaying it:

* **The files are not in `AUDIT_ID` order** (about half a million places where the id steps back) and the ids have gaps (14.8M ids for 5.1M rows: the identity is shared with other audit tables). Neither matters: every change carries its own version (D4), so the writers keep the latest whatever order the messages arrive in, and D3 takes the lowest `AUDIT_ID` per key.
* **A UB is not always followed by its UA at the next id**: 99.4% are; the rest interleave with other statements (a multi-row update writes its befores first) or sit next to another table's id. So nothing pairs UB with UA by id. And **there are no key changes**: every UA has a UB of the same key before it.
* **3,020 keys in each table end on a UB** with nothing after it: always a `PUSH` transaction (`SCWPALA`, `SCWPALS`, `SCWPALR`), 748 in facility 1 and 2,272 in facility 3. A pushed pallet is removed without an audited delete. Checked against the 15 Oct snapshot: of the 549 facility-1 keys whose final UB is before it, none is in it; of the 199 after it, 6 are (they left after the snapshot). So a UB that nothing follows means the key has gone (D4).
* Volume for the stream: about 550k audit rows per table per weekday, of which only I, UA and D are published, so roughly 280k changes per table a day, about 5.3M for both tables over this first pull.

Every column of the current CSV drops is present in the audit tables. The audit tables also carry columns the drops do not: pallet `BOND_QTY`, `BOND_ROTATION_CODE`, `BOND_STAT`, `LOAD_LEVEL`, `LOAD_POSITION`, `PARENT_PALLET_SEQ`, `ROUTE_VERIFIED`, `ROUTE_VERIFY_USER`; detail `DAMAGED_QTY`, `NET_COST`, `ORIG_PALLET_QTY`, `RELEX_IFLAG`. They are left out (D10) so the audit and the drop describe the same columns.

## Decisions

* **D1. One cdc feed per table, converted in place.** The existing `csnx-scwt_pallet` and `scwt_pallet_detail` feeds become `load_mode = cdc`, source `csv`, landing in `ct_master.scwt_pallet_raw/_current` and `scwt_pallet_detail_raw/_current` with `v_`/`vh_` views, and `rv_`/`rh_` after step 10. Converting in place (as `scripts/convert_feeds_to_csv.py` does, with a backup) keeps the feed names (they are unique, so a new feed of the same name cannot be added beside the old one), the keys (`cpy_cd, facl, whse, pallet_seq`; detail `cpy_cd, facl, whse, pld_seq, pallet_seq`) and the column mapping. `add_feeds_from_catalog.py` needs a DB2 catalogue extract, which is no longer available. `keep_history = true`.
* **D2. For these two feeds the change source is the audit table, not the drop.** Their `source_config` names the audit file (below). `ct-csv-feed` does not diff the `SCWT_PALLET*` drops of an audit-sourced feed; a drop is used only to check the replica (D6). Two sources for one table would fight over versions.
* **D3. The starting state is derived backwards from a snapshot taken with the audit pull.** The first pull is the last 10 days of `SCWA_*` plus the `SCWT_*` tables extracted at the end of the same pull. For each key, its state at the window start `T0` (just before the earliest audit row) is:
  * earliest audit row `I`: the key did not exist at `T0`;
  * earliest audit row `UB` or `D`: that row image;
  * no audit rows: the snapshot row (the key did not change in the window).

  That is a complete `T0` state, published as inserts with `commit_ts = T0`. `T0` must be inside the audit retention, so it is also the earliest day an end-of-day position exists for. The snapshot may be from any time inside the window (the first pull's is 15 Oct, two days before its end); the rule holds because a key with audit rows takes its state from its earliest one, and a key without any was unchanged throughout. A snapshot must cover every facility in the audit, or a pallet that did not change in the window is missing; until one does (the first pull's covers facility 1 only, while the audit has facilities 2 and 3 as well), the uncovered facilities load from the audit alone and are complete only for the pallets that changed, and adding a full snapshot later adds the rest at `T0`.
* **D4. Changes are replayed per key in `AUDIT_ID` order, each at its own time.** `I` → insert, `UA` → update, `D` → delete. A `UB` publishes nothing, with one exception: a `UB` that is a key's last row, with no `UA` or `D` after it, is a delete at the `UB`'s time (a pushed pallet, see "The first pull"). UB and UA are not paired by id (they interleave), and none is needed: the profile found no key changes. Should one appear (a UA whose key had no UB before it), it is an insert of the new key, and the old key's unanswered UB deletes it, so the same two rules cover it. `commit_ts` = `AUDIT_DATE + AUDIT_TIME` read as Africa/Johannesburg, stored in UTC. `commitseq` = `CSV_BAND | (epoch_seconds << 40) | AUDIT_ID`, so it rises with every change even within a second, stays in the CSV band (`>= 2^100`, `AUDIT_ID < 2^31 < 2^40`), and the `T0` seed (`AUDIT_ID` 0) sorts before every replayed change. `_current` is `ReplacingMergeTree(_commitseq, is_deleted)`, so the version alone decides; a tie would pick an arbitrary row, hence the `AUDIT_ID` in it.
* **D5. Replay goes through `ct.replica`, paced, as part of the CSV feed process.** `ct-csv-feed` already watches `data/csv` for drops; for an audit-sourced feed it watches the feed's `SCWA_*` file the same way and loads it when it appears or changes (D7). The envelope is the one it already publishes (`publisher.py`), with its high-water pacing, so a large pull cannot overrun the stream's 1,000,000-entry `MAXLEN`. The replica writers apply the mapping, stamp `tenant_id` and maintain both tables, as for every other feed. `python service.py audit-load <feed>` and `reconcile <feed>` do the same by hand (first load, reruns, checks).
* **D6. Every pull is checked against its snapshot, as of the snapshot's extract time.** After the replay, the position as of the moment the `SCWT_*` snapshot was extracted (the as-of query of D8) must equal the snapshot key for key, per facility the snapshot covers, on the mapped columns, after trimming (`python service.py reconcile <feed>`). The extract time comes with the pull; without it, reconcile tries each minute around the file's time and reports the one with fewest differences. A difference means audit rows are missing from the pull; the command lists the keys. On the first pull this also proves D3: replaying forward from the derived `T0` reproduces the snapshot.
* **D7. Later pulls continue from a watermark, picked up automatically.** `.state` records the last `AUDIT_ID` loaded per feed (`data/csv/.state/`, kept across restarts like the CSV baselines). When a new `SCWA_*` file lands, `ct-csv-feed` publishes only the rows after the watermark (a pull may overlap the previous one; rows at or below it are skipped), advances the watermark, and then, if a `SCWT_*` snapshot newer than the last check is there, reconciles against it and logs the result. With no watermark yet (the first pull) it derives the start of the window (D3) and needs the snapshot to be present; without one it waits and logs why. That is the stream, delivered in batches every one to two days; a live feed later replaces the batch with the same messages.
* **D8. End of day is computed from history by commit time.** The position at the end of day D is, per key, the latest version with `_commit_ts < D + 1 day` (Johannesburg midnight), unless that version is a delete. One parameterised view holds the query (`ct_master.pallet_detail_asof(cutoff)`, `pallet_asof(cutoff)`); a refreshable materialised view runs it at 00:30 Johannesburg and appends to `ct_master.pallet_detail_eod` / `pallet_eod` every day from the latest one stored up to the day just ended (since 20 Oct, schema change `20261020161906`: a night that failed or was skipped is filled by the next run; `refresh_retries = 3`; invariants `pallet_eod_behind` and `refresh_failing` alert through the nightly schema check). The first pull's ten days are filled by running the same query for each past day. A late change or a missed night is fixed by running that day again.
* **D9. The end-of-day tables are ReplacingMergeTree on `(tenant_id, snapshot_date, key)`,** so running a day twice replaces rather than doubles it. Readers use `FINAL`, as `dv_inventory_position` already does. Three-year TTL on `snapshot_date` (FRD retention for history tables).
* **D10. The audit-only columns are not replicated** (decided 17 Oct: not needed). If that changes, add them to the feed mapping and to the drop extract together, so the reconcile still compares like with like.
* **D11. CHAR values are right-trimmed for these two feeds only** (`source_config.trim_char = true`, applied in the seed, the replay and the reconcile). Trimming in `ct-csv-feed` for all 117 feeds at once would make every padded value differ from its saved baseline, so the next drop would republish nearly every row of every table, more than the stream holds. Other feeds can opt in one at a time, each with a re-seed and a new baseline. Until a feed trims, `dv_` joins trim both sides.
* **D12. The refresh times are UTC in the DDL.** ClickHouse Cloud runs schedules in UTC (checked: `timezone()` = UTC). 00:30 Johannesburg (UTC+2, no daylight saving) = 22:30 UTC, `OFFSET 22 HOUR 30 MINUTE`. A manual run after midnight Johannesburg computes the day that has just ended, which is the intent.
* **D13. Tenant policies.** The four new replica tables and both `_eod` tables carry `tenant_id`, so they need the `tenant_scope` row policy: run reporting step 70 `policies` after they exist (the nightly tenant check flags any table without one).
* **D15. Location codes are trimmed where the dictionary loads them.** `location_dict`'s source query (reporting step 20) selects `trimRight(location)`, and `dv_location` joins on trimmed codes, so a trimmed pallet location finds its location in either warehouse. That fixes lookups now; trimming the location feed itself (D11, with a re-seed) is the lasting fix, done with that feed's own change. Separately, the location replica's history disagrees with its live table: a reload at 14:04 on 4 Oct reached `location_current` but not `location_raw`, so `vh_location` shows 21,830 warehouse 02 locations deleted that `v_location` still has. History-based queries on locations are wrong until that table is rebuilt (`scripts/rebuild_replica_tables.py`); nothing in this design reads location history.
* **D16. A full snapshot also corrects the replay** (added 20 Oct, from the second pull; `ct_csv_feed/trueup.py`, `scripts/pallet_true_up.py`). The audit tables do not see everything: CSnx builds customer pallets at picking (inventory status `C`, `SCWCSLA` / `RFMERGE`) and despatches them to `SCWT_SHIPPED_PALLET` with no audit row either way, and a pull can start later than the previous one ended. So after each pull, against a complete snapshot of every facility and as of its extract time (default: a second after the latest `MAINT_DATE/TIME` it holds), per key: a T0 seed created after T0 (a line's `CREATE_DATE/TIME`, a pallet's earliest line) is retracted (D at T0 with `AUDIT_ID` 1) and inserted again at its creation; a key the replica never had is inserted at its creation, or at T0 when older; a live key the snapshot lacks is deleted at its despatch time from `v_scwt_shipped_pallet`, else at the extract time; a key with a different `UPDATE_SERIAL`/`MAINT_DATE`/`MAINT_TIME` is updated at its `MAINT` time; a deleted key the snapshot has comes back. A correction is always at least a second after the key's latest version. This replaces D3's "a key with no audit rows did not change": a key with no audit rows did not change *through the audit*. The snapshot must be complete, or every pallet it leaves out is deleted: the routine `SCWT_PALLET*` drop (`where facl = '1' … fetch first 200000 rows only`, and inconsistent with itself: 696 line pallets without a header on 19 Oct) is not; the 19 Oct `Pallets` extract is (every pallet's `PALLET_LINES` adds up to its lines).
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
2. **Build** (code, one PR): in `ct-csv-feed`, picking up `SCWA_*` files for audit-sourced feeds, the `T0` derivation, the replay, the watermark, the reconcile and the two commands; `trim_char`; skipping the drop diff for audit-sourced feeds. Tests for D3's derivation, D4's ordering and key changes, the watermark and overlapping pulls, trimming, and the reconcile. Also D15 (step 20 dictionary source, step 40 `dv_location`).
3. **Convert the feeds** (D1) with the `source_config` above; disable them while converting so nothing runs half-configured. Enable; wait for the writers to create the tables (about 90 s).
4. **Load.** With the files in `data/csv`, `ct-csv-feed` loads both feeds on its next pass and logs the reconcile; or run `docker compose exec ct-csv-feed python service.py audit-load scwt_pallet_detail` (and `csnx-scwt_pallet`) and `reconcile` by hand. Expect zero differences; otherwise go back to step 1 for the missing audit rows.
5. **End of day.** Run `clickhouse/snapshots/pallet_eod.sql` on Cloud as `default`: the as-of views, the `_eod` tables, the refreshes, and the fill of the window's past days.
6. **Step 70** `policies`, then `check` (D13).
7. **Step 10** for `rv_`/`rh_`; **step 40** with the repointed `dv_inventory_position`, the new `dv_pallet_position` and `dv_location.has_pallet` on `pallet_detail_eod` (section "Views"); **step 90**.
8. **Each later pull:** put the full `SCWT_*` snapshot and then the new `SCWA_*` file into `data/csv` (the pull must start at or before the previous one's last row: overlap is fine, a gap is only mended by the true-up); `ct-csv-feed` loads it. When the writers have caught up, `python scripts/pallet_true_up.py plan`, then `apply` (D16), and `plan` again should find only the few keys changed in the seconds between the audit's end and the extract. Then delete and refill the end-of-day days the pull and the corrections touched (section 4 of the DDL), since their changes arrived after those days' 00:30 runs.
9. **After one month:** drop `ct_master.snapshot_pallet` and `snapshot_pallet_detail` (D14).

## The position as of a moment

The as-of view, for pallet lines (headers the same on their key):

```sql
CREATE OR REPLACE VIEW ct_master.pallet_detail_asof AS
SELECT h.* EXCEPT (_op, _commitseq, _intentseq, _commit_ts, _captured_at, _ingested_at)
FROM ct_master.vh_scwt_pallet_detail AS h
INNER JOIN (
    SELECT tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq, max(_commitseq) AS cs
    FROM ct_master.vh_scwt_pallet_detail
    WHERE _commit_ts < {cutoff:DateTime64(3)}
    GROUP BY tenant_id, cpy_cd, facl, whse, pld_seq, pallet_seq
) AS l
ON  h.tenant_id = l.tenant_id AND h.cpy_cd = l.cpy_cd AND h.facl = l.facl AND h.whse = l.whse
AND h.pld_seq = l.pld_seq AND h.pallet_seq = l.pallet_seq AND h._commitseq = l.cs
WHERE h._commit_ts < {cutoff:DateTime64(3)} AND h._op != 'D'
LIMIT 1 BY h.tenant_id, h.cpy_cd, h.facl, h.whse, h.pld_seq, h.pallet_seq;
```

The latest version per key comes from the narrow key and `_commitseq` columns, and a join fetches the row. The first form (`ORDER BY … LIMIT 1 BY` over whole rows) ran Cloud out of memory (7 GiB) on the fill: twelve days of 2.7M versions sorted with every column. The nightly refreshes write the same query out rather than calling the view, because a refresh runs on the old interpreter, which does not resolve parameterised views.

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

1. **The gap between the first two pulls**, 17 Oct 20:27 → 18 Oct 00:03 Johannesburg (about 800 audit rows per table on a Saturday evening). The true-up mended every key it left wrong as of 19 Oct 20:06, so the positions are right from then on; within the gap's end-of-day (17 Oct) a key changed only in those hours shows its earlier state. A pull of `SCWA_*` for 17 Oct from 20:00 would close it: load it by hand (its ids are below the watermark, so `ct-csv-feed` skips it) and refill 17 Oct. Later pulls must start at or before the previous one's last row.
2. **The routine `SCWT_PALLET*` export** is facility 1 only with a row limit, and is not internally consistent; each audit pull needs the full extract that came with the 19 Oct pull (`Oct19/Pallets`). The routine drop must not be in `data/csv` when the true-up runs, or every pallet it misses is deleted.

Settled 20 Oct: the 15 Oct snapshot's extract time and the ~5.4k rows it lacked were customer pallets despatched without an audited delete, and pallets it left out (24.5k stock pallets untouched since before 6 Oct; that routine extract was incomplete); both are corrected by D16. Facilities 2 and 3 have a full snapshot (19 Oct).

Settled 17 Oct: volume (about 550k audit rows per table per weekday, "The first pull"); warehouse 02 locations (padded codes, D15); audit-only columns not replicated (D10); `ct-csv-feed` picks up audit files itself (D5, D7); facilities 2 and 3 are kept (they join the other tables too).

## Built (17 Oct)

* **Code:** `ct_csv_feed/audit.py` and the audit path in `service.py` (D3–D7), `trim_char` (D11), 14 tests in `ct_csv_feed/tests/test_audit.py`; `scripts/convert_pallet_feeds_to_audit.py` (D1); step 20 `location_dict` on trimmed codes and step 40 `dv_location`, `dv_inventory_position`, the new `dv_pallet_position` (D8, D15).
* **Load:** both feeds converted and enabled 22:55 UTC; ct-csv-feed seeded the state at 6 Oct 00:00 Johannesburg (56,280 pallets, 118,159 lines) and replayed 2,662,035 and 2,613,066 changes in about 28 minutes, paced by the stream's high water. Watermarks: `AUDIT_ID` 372890225 (pallets), 354160295 (lines). `<t>_raw` holds exactly seed + changes (2,718,315 and 2,731,225 versions).
* **Check:** the live tables equal the state derived offline from the audit files, per facility: 52,109 pallets (1: 38,715, 2: 12,746, 3: 648) and 113,993 lines (1: 100,572, 2: 12,773, 3: 648). Against the 15 Oct snapshot (facility 1 only) the derivation has 0 missing and 0 different rows, and about 5.4k rows per table the snapshot lacks (see "Open").
* **End of day:** `pallet_eod.sql` applied; the fill wrote 6–17 Oct (17 Oct = the live table); both refreshes ran once by hand and are scheduled for 22:30 UTC.
* **Steps:** 70 (280 of 280 tables with a policy), 20, 40, 10 (the `rv_`/`rh_` pallet views), 90 (every ASSERT empty). `dv_location.has_pallet` in warehouse 02 went from about 1,400 matching pallet lines to 12,068 occupied locations. Every pallet line finds its location; the blank sections are locations without one (types 36, DL, 10 …). Facilities 2 and 3 have no location rows yet, so no section.
* **Column names:** the pallet header carries both `pallet_id` (the pallet's own number) and `pallet_seq` (the key the lines join on); the dv_ views expose both under those names.


## Second pull and true-up (20 Oct)

* **Pull:** `SCWA_PALLET*` 18 Oct 00:03 → 19 Oct 20:05 Johannesburg (524,604 / 512,427 rows, AUDIT_ID 372896390 → 374385183 and 354166586 → 355422057), with a full `SCWT_PALLET*` extract of all four facilities taken at 20:06 (97,809 pallets, 97,817 lines). ct-csv-feed loaded it from the watermarks: 272,168 and 267,047 changes. Against the snapshot the keys the pull touched matched (36,140 of 36,386 pallets; the rest changed in the minutes between the audit's end and the extract).
* **What the snapshot showed:** the replica held 53,484 pallets against 97,809. Missing: 46,314 pallets and 45,680 lines untouched since before 6 Oct (facilities 2 and 3, and 24.5k facility-1 stock pallets the 15 Oct extract had left out). Extra: 3,045 pallets and 64,384 lines gone without an audited delete, 2,828 / 63,451 of them found in `SCWT_SHIPPED_PALLET` (despatched, mostly 15 Oct). And 2,972 pallets / 64,315 lines seeded at T0 had been created on 15 Oct (customer pallets: status `C`, `SCWCSLA` / `RFMERGE`, never audited).
* **True-up** (D16): 55,656 pallet and 238,900 line corrections published; afterwards `plan` finds nothing, so the replica equals the snapshot at its extract time for every key. End of day deleted and refilled for 6–19 Oct: about 98k pallets a day (was 52–56k), 19 Oct equal to the snapshot; step 90's one-row-per-key checks hold.
