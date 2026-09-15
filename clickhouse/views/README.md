# ClickHouse views

Derived, read-only definitions over the event tables (`ct_events`) and the CDC
replicas (`ct_master`). These replace the retired `ct-entity` service: entity
lifecycles and milestone timings are aggregates over history the platform already
holds, so they are views, not a stream processor with a row per entity.

Design: `docs/superpowers/specs/2026-09-13-measures-and-lifecycles-in-clickhouse-design.md`.

## Convention

- One view per file, named `<database>.<view>.sql`, containing a single
  `CREATE OR REPLACE VIEW <database>.<view> AS ...` statement.
- Database-qualified everywhere; no `USE`.
- Idempotent: re-applying is a no-op. Column additions on the underlying tables
  need a re-apply (ClickHouse fixes a view's column list when it is created).

## Apply

```bash
scripts/ch_apply_views.sh          # applies every file, stops on the first error
```

## Views

| View | Source | What it answers |
|---|---|---|
| `ct_master.v_task_cycle_times` | `ct_master.v_scwt_task` (CDC replica) | Per task: ready, started, completed times and the wait / work / cycle durations. No event stitching -- `SCWT_TASK` carries its own milestone columns. |
| `ct_events.v_pr_lifecycle` | `pr_booked_raw`, `pr_arrived_raw`, `pallet_received_raw` | Per planned receipt: booked, arrived, first/last pallet, pallets received, and the durations between milestones. The composite-entity pattern. |

If a view becomes hot, the same `SELECT` becomes a refreshable materialized view
into an `AggregatingMergeTree` keyed by the entity -- the same mechanism as
measure pre-aggregation.
