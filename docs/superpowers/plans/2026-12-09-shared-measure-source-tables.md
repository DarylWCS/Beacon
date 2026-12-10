# Plan: Shared source tables for measure pre-aggregation

**Spec:** `docs/superpowers/specs/2026-12-09-shared-measure-source-tables-design.md`
**Server:** ClickHouse Cloud `eel0w2zdr2` (the reference target, `Clickhouse-Cloud`).

## Phase 1 — the machinery, switched off (9 Dec 2026, PR #93)

`app/metrics/sources.py` (the eligibility and pays-off rules), `ddl.build_source_ddl` /
`build_drop_source_ddl`, `DEPENDS ON` on a consuming measure, `builder.ensure_sources`,
and the new objects in the schema registry. The source set was empty by default, so no
ClickHouse object changed. 1,167 tests passed.

The one refinement to the spec: the **rollout gate**, the app setting
`measure_source_views`. Eligibility and cadence stay derived from the measures; the gate
only decides how much is switched on, and only ever narrows. Recorded in the spec.

## Phase 2 — `dv_assignment_line` (9 Dec 2026)

ct-api rebuilt from merged `main` and recreated (`--no-deps --force-recreate --no-build`),
`measure_source_views` set to `dv_assignment_line`, then
`POST /api/v1/accumulators/build?ids=pick_units,pick_units_picked,repicks_created,repicks_completed`.
272 s, `{"built": [all four], "errors": {}, "sources": {"built": ["dv_assignment_line"]}}`.

The derived plan was exactly as designed: cadence 30 min (the finest consumer,
`pick_units_picked`), all four measures as consumers, and **no shared time column** — the
four read `ship_date`, `picked_ts`, `picked_ts` and `assignment_created_date` — so the
source's sorting key is `(tenant_id, company_code)`.

### Cost

| measure | every | before | after (first pass) |
|---|---:|---:|---:|
| `pick_units` | 60 min | 749.3 s | 3.4 s |
| `pick_units_picked` | 30 min | 144.0 s **failing** | 3.0 s |
| `repicks_completed` | 60 min | 29.9 s **failing** | 1.1 s |
| `repicks_created` | 60 min | 8.4 s | 1.2 s |
| `src_dv_assignment_line_mv` | 30 min | — | 104.1 s |

```
before   749.3 + 144.0×2 + 29.9 + 8.4            = 1,075.5 MV-seconds/hour
after    104.1×2 + 3.4 + 3.0×2 + 1.1 + 1.2       =   219.9 MV-seconds/hour
```

The view side had degraded badly before this ran: `pick_units` was measured at 169.7 s,
then 358.2 s, then 749.3 s over two days, and two of the four were failing outright
(`Code: 241 … (total) memory limit exceeded`). Both are clean now.

The source table is **13,152,232 rows, ~366 MiB**, as the Phase 0 experiment measured.

**These are first-pass figures and they flatter the result.** The run straight after a
build is not representative. Watching real cycles at this cadence gave 44.0 s and 143.1 s
for the source and 8.7 / 9.1 / 4.9 / 8.0 s for the four measures, so the honest figure for
the 30-minute configuration is nearer 300 MV-seconds/hour than 219.9. Never take one
reading, least of all the build's own (spec R5).

### Correctness

The sum over the last 30 whole local days, from each `kv_` view before and after, and the
`agg_` row counts:

| measure | before | after | `agg_` rows |
|---|---:|---:|---:|
| `pick_units` | 25,076,712.00 | 25,076,712.00 | 417,556 → 417,556 |
| `pick_units_picked` | 25,211,149.00 | 25,211,149.00 | 659,357 → 659,357 |
| `repicks_created` | 87,700.00 | 87,700.00 | 1,982 → 1,982 |
| `repicks_completed` | 87,741.00 | 87,741.00 | 1,926 → 1,926 |

Identical on all four. Every `agg_<id>_mv` carries
`DEPENDS ON ct_metric.src_dv_assignment_line_mv`, reads `ct_metric.src_dv_assignment_line`,
does not mention `ct_reporting.dv_assignment_line`, and has no `RANDOMIZE FOR`.

### Schema check (reference target)

`drifted_generated: 0` — the new objects match what ct-api recorded; 1,342 objects ok.

- `tenant_table_without_policy` — count 0, so `src_dv_assignment_line` has its
  `tenant_scope` policy. This is the only confirmation available: `ct_metric_builder` has
  no `SELECT` on `system.row_policies` and cannot run `SHOW ROW POLICIES`.
- `refresh_failing` — count 0, where two of these four were failing before.

Pre-existing and untouched: `drifted_hand` lists `grant:_server.ct_metric_builder`,
`view:ct_reporting.dv_budget`, `view:ct_reporting.dv_movement`, and `dv_capacity_day` shows
as missing from `ct_plan` and extra in `ct_reporting`.

## Q1 — how a dependent of a different period is scheduled

**Answered on the server, 9 Dec 2026**, with the source on 30 minutes, one measure on 30
and three on 60. Observed at the hour boundary:

```
15:59:59  all four dependents  -> WaitingForDependencies
16:00:18  src_dv_assignment_line_mv -> Running
16:02:41  source done (143.1 s)
16:02:42  all four dependents  -> Running
16:03:03  all four Scheduled;  next = 16:30 (the 30-min measure), 17:00 (the three hourly)
```

1. **A dependent waits for the source's run in its own timeslot**, whatever the period
   ratio. The three hourly measures ignored the source's 15:27:58 run completely and waited
   for the 16:00 one.
2. **A dependent runs once per its own period**, not once per source run. No measure
   refreshed more often than it was configured to.
3. The matched-period measure behaved the same way: at 15:30 the source's 15:27:58 run had
   already finished, so it ran immediately (15:30:09).
4. **`WaitingForDependencies` is a real status**, although it appears in neither
   documentation page. The spec's R3 should be read with that in mind: it is observable, so
   a stuck dependent can be detected.
5. `SYSTEM REFRESH VIEW` followed by `SYSTEM WAIT VIEW` is **not** blocked by `DEPENDS ON` —
   the builder drove all four dependents during the build without waiting on the schedule.

So mismatched periods are safe, and the spec's R2 mitigation (forcing every consumer onto
the source's period) is not needed. This matters for Phase 3, where `dv_putaway_pallet` has
six consumers on 15 minutes and one on 60 — a 4:1 ratio.

One wrinkle worth knowing: the source keeps `RANDOMIZE FOR`, so its slot drifts (16:00:18
rather than 16:00:00) and its dependents sit in `WaitingForDependencies` for that drift plus
the build time — 2 m 42 s in the run above. Harmless, but it means a dependent's data is
always as fresh as the source's run that it waited for, never fresher.

## Phase 2b — all four moved to 15 minutes (9 Dec 2026)

At Daryl's request, every consumer moved to `refresh_minutes = 15`, which pulls the derived
source cadence to 15 as well. This was a freshness decision, not a correctness one: Q1 had
already shown mismatched periods to be safe.

The cost of it was stated before the change: the source rebuild is essentially the whole
bill (one full pass of all four measures is single-digit seconds against the source's
44–143 s), so quadrupling the source's cadence roughly doubles the total. Three of the four
measures are daily-bucket measures (`detail_level = 1d`), so a 15-minute refresh does not
make them finer-grained — it only makes today's running total more current.

Rebuild: 145 s, `{"built": [all four], "sources": {"built": ["dv_assignment_line"]}}`, no
errors. Afterwards:

- `src_dv_assignment_line_mv` — `REFRESH EVERY 15 MINUTE RANDOMIZE FOR 30 SECOND`
- all four `agg_*_mv` — `REFRESH EVERY 15 MINUTE DEPENDS ON ct_metric.src_dv_assignment_line_mv`
- all four 30-day totals unchanged again (25,076,712 / 25,211,149 / 87,700 / 87,741) and
  `agg_` row counts unchanged
- source table 13,152,232 rows, 367.42 MiB

### Steady-state cost at 15 minutes

Three consecutive cycles, 16:15 / 16:30 / 16:45 UTC. The four measures run concurrently
once the source releases them, so all four carry the same timestamp in each cycle.

| view | runs | mean | × 4/hour |
|---|---|---:|---:|
| `src_dv_assignment_line_mv` | 88.4, 80.9, 103.8 s | 91.0 s | 364.2 |
| `agg_pick_units_picked_mv` | 9.3, 9.3, 9.5 s | 9.4 s | 37.5 |
| `agg_pick_units_mv` | 8.3, 8.4, 9.4 s | 8.7 s | 34.9 |
| `agg_repicks_completed_mv` | 5.0, 5.5, 7.9 s | 6.1 s | 24.5 |
| `agg_repicks_created_mv` | 5.0, 5.3, 5.3 s | 5.2 s | 20.7 |
| **total** | | | **481.8** |

**1,075.5 → 481.8 MV-seconds/hour, a 55% cut** — against 80% at the 30-minute cadence. The
difference is almost entirely the source: 364.2 of the 481.8, rebuilding four times an hour
instead of twice.

Each cycle is about 91 s of source followed by about 9 s of measures, so roughly 100 s of
work in every 900 s window — an **11% duty cycle** for this one view. That is the figure to
compare against when deciding whether another view can afford its own source at the same
cadence.

Unlike the 30-minute phase, these readings are tight: the source stays within 81–104 s and
the measures barely move. The wider spread seen earlier — 44.0 s and 143.1 s — came from the
30-minute cadence, where the 143.1 s run was the one straight after a rebuild and the 44.0 s
run caught a quiet server. Spec R5 still applies to any *new* view, which has no readings at
all until it is calibrated.

## Phase 3 — `dv_putaway_pallet` and `dv_putaway_task`, 9 Dec 2026

Both enabled. `measure_source_views = dv_assignment_line,dv_putaway_pallet,dv_putaway_task`.

### Calibration

Both views have *every* consumer at 15 minutes, so a source has to rebuild four times an
hour: a source may never be staler than its finest consumer, so there is no cheaper cadence
to choose. That reduces the rule to one comparison per cycle.

| view | consumers | cycle on the view | must beat (30% margin) | build | table passes | cycle after |
|---|---:|---:|---:|---:|---:|---:|
| `dv_putaway_pallet` | 6 | 127.0 s | 88.9 s | 14.9 s | 5.5 s | **20.4 s** |
| `dv_putaway_task` | 2 | 112.9 s | 79.0 s | 73.6 s | 1.3 s | **74.9 s** |

`pays_off` returned True for both, using the *worst* of three build readings.

**The prediction before measuring was wrong, and the reason matters.** Both views looked
too expensive to materialise because they read 16.8 M and 31.3 M rows. They do not *emit*
them: `dv_putaway_pallet` produces 309,416 rows (8.96 MiB) and `dv_putaway_task` 601,102
(16.44 MiB) — a 50× reduction, where `dv_assignment_line` only went 17.6 M → 13.2 M. Read
volume says nothing about whether a view is worth materialising; the output does. Anything
calibrated from here should measure, not reason from the row counts in `view_refreshes`.

The first build reading of each was also a cold cache and roughly 5× the warm one
(`dv_putaway_task` 73.6 → 19.8 → 13.6 s; `dv_putaway_pallet` 14.9 → 6.7 → 6.6 s). Taking a
single reading would have been wrong in both directions on the same day.

### Verified

All eight measures: `DEPENDS ON` present, reading `ct_metric.src_*`, no reference to the
`ct_reporting` view left, and 30-day totals and `agg_` row counts byte-identical to the
values captured before the rebuild. `src_dv_assignment_line_mv` last ran at 17:30:14, before
the 17:33:52 build — the hash check correctly left Phase 2 alone.

### Steady-state cost

One full cycle under production load, which is the honest figure: the probes above ran
against an otherwise quiet server.

| | before | after | cut |
|---|---:|---:|---|
| `dv_putaway_pallet` + 6 measures | 507.8 | 162.7 | 68% |
| `dv_putaway_task` + 2 measures | 451.6 | 189.0 | 58% |
| both | **959.4** | **351.8** | **63%** |

The sources cost 30.7 s and 45.8 s in production against 6.6–14.9 s warm in isolation. Both
still clear the margin, but a calibration run alone on the server flatters a view by a
factor of three or four — treat the probe figure as a lower bound.

### A gap this found: sources were never recorded for the schema check

The check after the rollout reported `drifted_generated: 1` —
`materialized_view:ct_metric.src_dv_assignment_line_mv`. Not a build fault: `ensure_sources`
built the `src_` objects and never called `record_quietly`, which measures have always done.
So a source was only ever compared with whatever the first check happened to find, and
moving Phase 2 from 30 to 15 minutes left it reading as drift for ever, with nothing to
clear it. The two new sources looked clean only because that same check baselined them; they
would have drifted on their first rebuild.

Fixed in PR #96, which records every source a build leaves correct — rebuilt or skipped as
unchanged, since recording the skipped ones is what repairs a stale baseline. After
deploying it, `drifted_generated: 0`.

The remaining check items (`grant:_server.ct_metric_builder`, `dv_budget`, `dv_movement`,
and the `dv_capacity_day` missing/extra pair) were present before this work and are the
uncommitted capacity changes in the main checkout.

## The 2-minute default — 9 Dec 2026

Looking into `dv_received_pallet` found something larger, and corrected the premise.

### `dv_received_pallet` was never expensive

It costs **47.5 MV-seconds/hour** (mean of seven readings: 1.3–2.0 s per pass), not the 894
carried from Phase 0. It reads the same 11,860,985 rows every pass now as it did then, so
the view did not change — the server did. Phase 0 measured it while roughly 2,000
MV-seconds/hour of other work was in flight, the same contention that made the Phase 3
probes read three to four times faster than production. A single consumer also means a
shared source could never help it: that would add a build without removing a pass.

**The lesson is the same one Phase 3 taught from the other direction.** A duration in
`system.view_refreshes` is a measurement of the server, not of the view. Rank candidates by
it and the ranking changes as soon as anything else does.

### The real cost was the default cadence

The 2-minute tier held 11 views costing 449.6 MV-seconds/hour — 36% of the server's 1,262.3
— and not one of them was expensive; the dearest took 2.9 s. It was entirely the ×30
multiplier. Nor was it a decision: ten of the eleven had `refresh_minutes = NULL` and were
on the auto default, which picks 2 minutes for any measure whose time column is not a Date.
Only `task_act_minutes` had been set deliberately, also to 2.

Nine of the eleven fed no Beacon card: metrics defined, never put on a board. No `kv_` view
is published over OData (0 of 146 rows), so that path was clear too; one AI insight card
references `received_pallets`. **337.6 MV-seconds/hour was refreshing every two minutes for
numbers nobody was looking at.**

Those nine moved to 15 minutes first. `pick_minutes` and `picks_shippers` followed shortly
after, on a second decision: they carry 15 cards across Daily operations, Section Summary
and Outbound Main, so **those boards went from roughly 2-minute to roughly 15-minute
freshness**. That is a visible change and the only one in this plan; everything else here
is invisible to a viewer. Both values verified unchanged.

**No view on the server runs on a 2-minute cadence any more.** The tier is empty, and the
auto default is now the only thing that would put a new measure back into it — worth
remembering when the next measure is created, because nothing stops it.

All nine verified: 30-day totals and `agg_` row counts byte-identical, every MV on
`REFRESH EVERY 15 MINUTE`, `drifted_generated: 0`.

### Measured

Two cycles. **The first is not representative** — it was the one straight after the
rebuild, and shows the cold-cache pattern this plan has now hit three times
(`pick_cube` 11.3 s then 1.8; `received_pallets` 13.9 then 4.0; `tasks_completed` 5.9
then 1.1). The second cycle is the estimate to use.

| measure | was (MV-s/h) | cycle 1 | cycle 2 | at 15 min |
|---|---:|---:|---:|---:|
| `pick_lines` | 86.3 | 2.9 s | 2.8 s | 11.2 |
| `pick_cube` | 71.6 | 11.3 s | 1.8 s | 7.2 |
| `task_act_minutes` | 50.0 | 1.8 s | 1.1 s | 4.4 |
| `tasks_completed` | 43.3 | 5.9 s | 1.1 s | 4.4 |
| `received_pallets` | 40.2 | 13.9 s | 4.0 s | 16.0 |
| `receipts_turned_around` | 15.5 | 1.1 s | 0.5 s | 2.0 |
| `receipts_turnaround_ontime` | 12.0 | 0.8 s | 0.3 s | 1.2 |
| `bookings_arrived` | 10.6 | 1.2 s | 0.4 s | 1.6 |
| `bookings_ontime` | 8.1 | 0.4 s | 0.5 s | 2.0 |
| **total** | **337.6** | 39.3 s | 12.5 s | **50.0** |

So **337.6 → 50.0 MV-seconds/hour, a saving of about 288** — roughly 23% of the
server, for no visible change. Taking both cycles together would give 157.2, but that
averages in the post-build pass; by this plan's own rule that reading is discarded, not
averaged. Two cycles is still thin: treat 50 as the estimate and re-measure before
quoting it as settled.

Measured across all 76 refreshes afterwards: **868.1 MV-seconds/hour**, against 1,262.3
before.

**Do not trust that number, or the 1,262.3 either.** Three snapshots taken later, of a
configuration that had become *strictly cheaper* still (`pick_minutes` and `picks_shippers`
had since left the 2-minute tier, worth about 58 MV-seconds/hour), read 1,081.2, 1,081.2
and 1,099.4. The whole-server total is dominated by ambient load and moves far more than
the changes being measured, so a single reading of it means very little.

What is sound here is the **paired** measurement: a tier or a measure read before and after
a change, close together, which is how every per-measure figure in this plan was taken. The
whole-server figure is not that, and it was a mistake to quote one snapshot of it as a
result. The right statement is qualitative: the configuration is cheaper, by an amount the
paired readings quantify and the server-wide total cannot.

The same caution kills a claim made earlier in this section — that the total came in below
the arithmetic because relieving load makes everything else faster. That effect is real and
is what made Phase 0 rank `dv_received_pallet` at 894, but a quantity that swings by 25%
between readings cannot demonstrate it.

### This exercised the PR #96 fix

Nine materialized views changed cadence in one build. Before that fix the next check would
have reported nine drifted objects with nothing able to clear them; it reported none.

### What this does not decide

Lowering a cadence is reversible and invisible until somebody wants the freshness. These
metrics are not dead — nobody has boarded them yet. If one goes on a board and 15 minutes
is too slow, set `refresh_minutes` back.

There is no `api_audit_log` on this server, so a ct-query client reading these `kv_` views
directly would not show up in anything checked here. OData was ruled out; that path was not.

### Phase 4 for these two: calibrated and rejected

Moving all eleven measures to 15 minutes made `dv_assignment` (4 consumers) and `dv_task`
(2) *eligible*. Calibrated on the worst of three build readings:

| view | rows | build | consumers' view / table per cycle | before | after | verdict |
|---|---:|---:|---|---:|---:|---|
| `dv_assignment` | 1,260,930 | 2.5 s | 6.6 s / 3.9 s | 26.8 | 25.4 | **fails** — saves 5% |
| `dv_task` | 1,056,150 | 3.9 s | 2.2 s / 0.9 s | 8.7 | 19.3 | **fails** — costs 121% |

**The two levers are substitutes, not complements, and I had that wrong.** The reasoning
for moving all eleven included "it unlocks Phase 4 for `dv_assignment`, worth more than the
97 MV-seconds/hour it saves directly". It unlocked eligibility and nothing else: dropping
the cadence is what made these views cheap per pass, and once they are cheap per pass there
is nothing left for a shared source to recover. `dv_task` is the clearer case — two
consumers costing 2.2 s between them cannot amortise a 3.9 s build at any cadence.

This is the Phase 0 rule holding exactly as written. A cheap view with few consumers does
not qualify, and lowering a cadence makes a view cheaper per cycle by definition. Reach for
the cadence first; only then ask whether a source still pays.

## Still open

- **PR #96** must be merged and deployed, or the next source rebuild drifts again. The fix
  is live on the container; `main` does not have it.
- **`dv_assignment` and `dv_task` are closed, not pending.** Both became eligible once every
  consumer sat at 15 minutes, and both were then calibrated and **both fail**.
- **The source's sorting key** is `(tenant_id, company_code)` only, because the four
  measures read three different time columns. No time locality; worth revisiting if the
  measures' scan cost ever matters.
