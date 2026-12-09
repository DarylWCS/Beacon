# Spec: Shared source tables for measure pre-aggregation

**Date:** 2026-12-09 · **Author:** Daryl Fisher
**Measurements:** ClickHouse Cloud `eel0w2zdr2` (the reference target), 8–9 Dec 2026.
**Plan:** `docs/superpowers/plans/2026-12-09-shared-measure-source-tables.md`
**Status:** Phases 1 and 2 are built. `dv_assignment_line` is materialised on the
reference server; every other view still reads live.

## Summary

Every pre-aggregated measure refreshes by re-running its whole `SELECT` against a
`ct_reporting` view — join and all — on its own schedule. Where several measures read the
same view, that join is computed several times an hour from the same rows.

This spec proposes a **shared source table**: for a qualifying view `V`, one refreshable
materialized view materialises `V` into `ct_metric.src_<V>` once per cycle, and the
measures that read `V` read that table instead, with `DEPENDS ON` ordering them after it.

What this is not: it is not a change to what any measure means, to any `kv_` view's
columns, or to how `GET /values` reads them. A measure's `kv_` view, its `agg_` table and
its arithmetic are untouched. Only the `FROM` of its refresh `SELECT`, and the schedule it
runs on, change.

Measured on `dv_assignment_line` (4 measures): **one materialisation costs 74.8 s** and
replaces four full passes; the four aggregations then cost 1.0–8.8 s each instead of
5.3 s to "cannot complete". See [Measurements](#measurements).

## Why

### Cost

73 refreshable views in `ct_metric` cost **2,523 MV-seconds per hour** over **1.63 bn rows
per hour** — 0.70 refreshes running at any moment, on a server whose total memory ceiling
is 10.37 GiB.

98% of that time sits on views read by more than one measure. Grouped by source view
(only views above 15 MV-s/hour shown):

| source view | measures | MV-s/hour | finest cadence |
|---|---:|---:|---:|
| `dv_received_pallet` | 1 | 894.2 | 2 min |
| `dv_putaway_pallet` | 7 | 832.8 | 15 min |
| `dv_assignment_line` | 4 | 696.3 | 30 min |
| `dv_putaway_task` | 2 | 400.6 | 15 min |
| `dv_task` | 5 | 329.0 | 2 min |
| `dv_shipment_due` | 3 | 191.2 | 60 min |
| `dv_planned_shipment_line` | 4 | 179.4 | 60 min |
| `dv_assignment` | 6 | 178.2 | 2 min |
| `dv_receipt_line` | 5 | 129.4 | 60 min |
| `dv_booking` | 2 | 104.1 | 2 min |
| `dv_shipment_line` | 5 | 101.7 | 60 min |
| `dv_receipt_due` | 5 | 100.5 | 30 min |
| `dv_putaway_by_receipt` | 2 | 99.2 | 2 min |
| `dv_cycle_count` | 4 | 66.7 | 60 min |
| `dv_dock_to_stock` | 2 | 62.1 | 60 min |
| `dv_location` | 7 | 24.7 | 60 min |

### Memory

Cost is not the worst of it. Two of the four `dv_assignment_line` measures **cannot
complete against the view inside a 5 GiB budget at all**: `pick_units` and
`pick_units_picked` both failed with `Query memory limit exceeded: would use 5.01 GiB`
with no other refresh running, and failed again at 3 GiB. Against the materialised table
both finished inside the same 5 GiB in 2.8 s and 8.8 s.

The server ceiling is 10.37 GiB in total. Two refreshes each wanting more than 5 GiB,
overlapping, is exactly how `agg_pick_units_picked_mv` came to be carrying a refresh
exception. Materialising turns the expensive step from an aggregation over a join (high
water mark) into a streaming insert (flat).

## Measurements

Experiment run 8 Dec 2026 against Cloud, through `ct_metric_builder`. Every query on both
sides used identical settings — `max_memory_usage = 5 GiB`, `join_algorithm = grace_hash`,
`max_bytes_before_external_group_by = 2 GiB`, `max_threads = 4` — so the comparison is
like-for-like and the absolute numbers are conservative (production refreshes run
uncapped).

`ct_reporting.dv_assignment_line` reads 17,635,725 rows to produce 13,152,232. Materialised
it is **360 MiB on disk** and takes **74.8 s** to build.

| measure | against the view | against the table |
|---|---:|---:|
| `pick_units` | could not complete (> 5 GiB) | 2.8 s |
| `pick_units_picked` | could not complete (> 5 GiB) | 8.8 s |
| `repicks_created` | 5.3 s | 1.0 s |
| `repicks_completed` | 13.4 s | 1.4 s |

Applying the real cadences (one measure every 30 min, three every 60 min), with the source
refreshed at the finest consumer cadence of 30 min:

```
now:      474 MV-s/hour   (reading A)   …   696 MV-s/hour (reading B, one hour later)
proposed: 74.8 × 2  +  (2.8 + 8.8×2 + 1.4 + 1.0)  =  149.6 + 22.8  =  172 MV-s/hour
```

A 64% cut against reading A, 75% against reading B. The two readings of the *same* four
measures an hour apart differ by 47%, which is itself a finding: see R5.

## The qualification rule

Sharing a view is **not** sufficient. The source must be rebuilt at the *finest* cadence of
any consumer — otherwise some measure becomes staler than it is today — so a view read by
six cheap measures every 2 minutes costs far more to materialise than to re-read.

Materialise `V` only when

```
build_cost × 60/min(p_i)  +  SUM(table_cost_i × 60/p_i)   <   SUM(view_cost_i × 60/p_i) × (1 − margin)
```

with at least two consuming measures and a margin of 30% to absorb the variance in R5.

Against the current estimates that admits three views and rejects the rest:

| view | verdict | why |
|---|---|---|
| `dv_assignment_line` | **qualifies** (measured) | 696 → 172 MV-s/h |
| `dv_putaway_pallet` | **likely** (projected) | 7 measures, 6 of them every 15 min at 29–37 s each |
| `dv_putaway_task` | **marginal** (projected) | 2 measures every 15 min at ~50 s each |
| `dv_assignment` | rejected | 6 measures but the view costs ~1 s; a 2-min source swamps it |
| `dv_task`, `dv_booking`, `dv_putaway_by_receipt` | rejected | same shape: cheap view, 2-min cadence |
| `dv_received_pallet` | out of scope | 894 MV-s/h but **one** consumer — nothing to share |
| everything at or below 191 MV-s/h | not worth it yet | revisit after the three above |

Realistic whole-server saving if all three land: **roughly 1,000–1,200 MV-s/hour of 2,523,
or 40–48%**. Only `dv_assignment_line` is measured; the other two are projections from
their current pass costs and must be calibrated before they are enabled.

`dv_received_pallet` deserves its own ticket. It is the single most expensive refresh on
the server and this design does nothing for it.

## What gets built

For a qualifying view `V` in `ct_reporting`:

### `ct_metric.src_<V>`

```sql
CREATE TABLE IF NOT EXISTS ct_metric.src_dv_assignment_line
(<every column of V, name and type, written out>)
ENGINE = MergeTree ORDER BY (tenant_id, company_code, <date column>)
SETTINGS allow_nullable_key = 1
```

The name keeps the view's own prefix (`src_dv_...`, `src_rv_...`) so a `dv_x` and an `rv_x`
can never collide. Columns come from `DESCRIBE (SELECT * FROM V)` and are written out in
full — never `*` — for the same reason `build_preagg_ddl` writes them out today (R7): a
`*` would silently mis-map if the view's column order drifted.

### `ct_metric.src_<V>_mv`

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.src_dv_assignment_line_mv
REFRESH EVERY 30 MINUTE RANDOMIZE FOR 5 MINUTE
SETTINGS refresh_retries = 3
TO ct_metric.src_dv_assignment_line (<typed columns>)
AS SELECT <columns> FROM ct_reporting.dv_assignment_line
COMMENT 'ddl:<hash>'
```

Non-`APPEND`, so each refresh **atomically replaces** the table. Readers never see a
partial table — at worst they see the previous complete contents.

### The consuming measures

Each consumer's `agg_<id>_mv` gains a dependency and changes its `FROM`:

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.agg_pick_units_mv
REFRESH EVERY 60 MINUTE DEPENDS ON ct_metric.src_dv_assignment_line_mv
SETTINGS refresh_retries = 3
TO ct_metric.agg_pick_units (...)
AS SELECT ... FROM ( ... FROM ct_metric.src_dv_assignment_line ... ) AS measure
```

Per the ClickHouse grammar, `DEPENDS ON` sits after `RANDOMIZE FOR` and before `SETTINGS`,
and names **the view**, not the table it writes to. A dependent view's refresh starts only
after its dependencies' refreshes complete.

### Row policy

`ct_metric` is under tenant scope. `src_` tables carry `tenant_id`, so each one needs the
standard policy — `ddl.build_tenant_policy_ddl(...)`, exactly as `_deploy` already applies
one to every `agg_` table. Without it the nightly `tenant_table_without_policy` invariant
fires. Refreshes run as `currentUser() = ''`, a service user, so the policy does not
restrict the build.

## Code changes in control-tower-poc

| File | Change |
|---|---|
| `ct_api/app/metrics/ddl.py` | `_sources()` returns the `src_` table when the measure's view is materialised; new `build_source_ddl()` / `build_drop_source_ddl()`; `build_preagg_ddl()` emits `DEPENDS ON` |
| `ct_api/app/metrics/sources.py` *(new)* | the qualification rule, the consumer set per view, and the chosen cadence |
| `ct_api/app/metrics/builder.py` | build the source before its consumers, drop it after them; hash the source DDL in its `COMMENT` the same way `_deploy` already does |
| `ct_api/app/schema/registry.py` | register `src_<V>` and `src_<V>_mv` as generated objects so drift is checked and bootstrap builds them |
| `ct_api/tests/test_metric_ddl.py` | byte-for-byte assertions on the new DDL, as the existing pre-agg tests do |

The source set is **derived, not configured**: it is recomputed from the measures on every
measure or metric save, the way `catalog.regenerate()` already recomputes the support
views. A view that falls below the threshold — because a measure was deleted or its
cadence changed — has its `src_` objects dropped and its measures re-pointed at the view.

**The rollout gate** (added when Phase 1 was built). What is *derived* is which views are
eligible and at what cadence. What is *switched on* is held back by the app setting
`measure_source_views`, because a view cannot be admitted until it has been timed on the
server:

| value | meaning |
|---|---|
| unset or empty | nothing is materialised — the default, and all of Phase 1 |
| `dv_a,dv_b` | exactly these views, and only if they are eligible |
| `auto` | every view the rule admits (Phase 4) |

The gate only ever narrows. It cannot make an ineligible view eligible, and it never
changes a measure's cadence or its set of consumers.

Build order is source first, then consumers; drop order is the reverse. A measure whose
source build fails must fall back to reading the view, not fail: the existing
`_PreaggFailed` path already has the right shape for this.

## Freshness

No measure becomes staler than it is today, because the source refreshes at the finest
cadence of any consumer and `DEPENDS ON` runs each consumer after it in the same timeslot.

For a consumer whose period is a *multiple* of the source's, the documentation only
describes the matching-period case, and explicitly says neither side is guaranteed to run
once per the other's run. A 60-minute measure depending on a 30-minute source may
therefore read data up to one source period old. That is still no worse than today, where
a 60-minute measure reads data up to 60 minutes old — but it is undocumented behaviour and
Phase 2 must confirm it. See Q1.

Snapshot measures (`is_snapshot`) pick the latest `bucket_date` with a `max()` subquery.
Over a materialised source that latest date is the source's last refresh rather than now —
again no worse than the consumer's own cadence, but it should be checked explicitly in
Phase 2 as it is the case most likely to surprise.

## Rollout

| Phase | What |
|---|---|
| 0 | Measure. **Done** — this spec. |
| 1 | Build the machinery with an empty source set. No behaviour change; the schema check must stay clean. **Done** — `app/metrics/sources.py`, `build_source_ddl`, `ensure_sources`, registry entries, tests. |
| 2 | Enable `dv_assignment_line` only. Confirm `reconcile()` agrees for each of the four measures, capture before/after MV-seconds, and confirm the freshness questions above. **Done** — 1,075.5 → 219.9 MV-s/hour, all four values identical, both failing refreshes cleared, Q1 answered. All four then moved to a 15-minute cadence on request: 481.8 MV-s/hour over three cycles. |
| 3 | Calibrate `dv_putaway_pallet` and `dv_putaway_task` by timing one materialisation and one table-side pass each, then enable the ones that clear the margin. **Done** — both cleared on the worst of three build readings and both are enabled; 959.4 → 351.8 MV-s/hour under production load. It also found that `ensure_sources` never recorded its objects for the schema check (PR #96). Detail in the plan. |
| 4 | Review the rest. Consider cadence tiers (Q2) and raise a separate ticket for `dv_received_pallet`. |

### What calibration must measure

Read volume does not predict whether a view is worth materialising; **output** does.
`dv_putaway_pallet` and `dv_putaway_task` read 16.8 M and 31.3 M rows and look far too
expensive, but emit 309 K and 601 K — a 50× reduction, against `dv_assignment_line`'s
17.6 M → 13.2 M. Both materialise cheaply and both qualified.

Two further rules the Phase 3 readings forced:

- **Never take one build reading.** The first of each was a cold cache and roughly 5× the
  warm one (73.6 → 19.8 → 13.6 s; 14.9 → 6.7 → 6.6 s). Decide on the worst.
- **A probe on a quiet server flatters the view**, here by three to four times (6.6–14.9 s
  warm against 30.7 s and 45.8 s in production). The probe figure is a lower bound, so a
  view that only just clears the margin in calibration has not really cleared it.

### Rollback

Drop `src_<V>_mv` and `src_<V>` and rebuild the affected measures. `POST
/api/v1/accumulators/build` already rebuilds every measure from its definition, and the
`kv_` views are unchanged throughout, so nothing downstream — Power BI, OData, Beacon —
sees a rollback at all.

## Risks

- **R1 `RANDOMIZE FOR` with `DEPENDS ON`.** The grammar allows both; the documentation does
  not say whether randomization still applies to a dependent view. Mitigation: randomize
  the source only, and give dependents no `RANDOMIZE FOR`.
- **R2 Mismatched periods.** ~~Coupling between a 30-minute source and a 60-minute consumer
  is undocumented.~~ **Closed 9 Dec 2026**: measured, and each consumer keeps its own period
  while waiting for the source run in its own timeslot. No mitigation needed (Q1).
- **R3 Failure propagation is undocumented.** It is not stated whether a failed source
  releases or blocks its dependents. Because refreshes are atomic replacements, the worst
  case is a consumer recomputing from stale-but-consistent data, which is acceptable — but
  it must not be silent. `MissingDependencies` (a typo or a non-refreshable name in
  `DEPENDS ON`) means the view **never refreshes**: add it to the `refresh_failing`
  invariant and to `kv__status`.
- **R4 `ALTER TABLE ... MODIFY REFRESH` drops `DEPENDS ON` when it is omitted.** These views
  must only ever be replaced wholesale by the builder, never altered in place. The builder
  already drops and recreates.
- **R5 Run-to-run variance.** The same four measures measured 474 and 696 MV-s/hour an hour
  apart. The qualification rule must use several readings, not one, and keep the 30% margin.
- **R6 Storage.** +360 MiB for `dv_assignment_line`; the other two candidates are of similar
  scale. Small against the saving, but it is new storage that did not exist before.

## Rejected

- **`APPEND INCREMENTAL` for the source build.** It requires a single plain MergeTree source
  table with `enable_block_number_column` and `enable_block_offset_column`, and rejects
  `JOIN`, `UNION`, subqueries and views. A `dv_` view is a join over views, so this cannot
  apply. It cannot apply to `src_` to `agg_` either: measures group into time buckets whose
  contents change retroactively, so each refresh must recompute, not append.
- **Simply lowering cadences.** Cutting refresh frequency would save more than this design
  for less work, but it changes what users see. That is a product decision, not an
  engineering one, and it is not in scope here.
- **Materialising every shared view.** Rejected by the measurements: for cheap views on
  fine cadences it costs more than it saves.

## Open questions

1. **Q1 — answered 9 Dec 2026.** A dependent waits for its source's run *in its own
   timeslot* and refreshes once per its own period, whatever the period ratio: three
   hourly measures ignored a 15:27:58 source run and waited for the 16:00 one, sitting in
   `WaitingForDependencies` (a real status, in neither documentation page) until it
   finished. Mismatched periods are safe, so R2's mitigation is not needed and Phase 3's
   4:1 ratio on `dv_putaway_pallet` is not a blocker. Detail in the plan.
2. **Q2** Cadence tiers: for `dv_task` and `dv_assignment`, is it worth materialising for
   the coarse consumers only and leaving the 2-minute ones on the live view? It would widen
   the rule's reach but means a view's measures no longer all read the same thing.
3. **Q3** Where does the qualification measurement come from — a calibration run at build
   time, or smoothed history from `system.view_refreshes`? The latter is free but only
   exists once a measure is already running.
4. **Q4** Should `kv__status` surface source staleness separately, so a stale measure can
   be told apart from a stale source?
