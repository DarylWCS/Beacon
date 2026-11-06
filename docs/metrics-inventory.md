# Control Tower metrics and their ClickHouse objects

Generated 2026-10-28 from `ct_config` (`metrics`, `accumulators`, `schema_objects`, `schema_object_state`). Object status is from the last schema check (Cloud `test` and local `development`, 27 Oct 2026 00:45 UTC).

A **metric** is a formula over **measures**. Each measure is built as a `ct_reporting.kv_<id>` view; measures used by a metric are pre-aggregated into `ct_metric.agg_<id>` (MergeTree) by the refreshable materialized view `ct_metric.agg_<id>_mv`, with a `tenant_scope` row policy on the table, and `kv_<id>` reads that table.

**31 metrics · 39 measures · 153 per-measure ClickHouse objects · 4 shared support views**

## Summary

| Metric | Name | Unit | Formula | Measures |
|---|---|---|---|---|
| [`arrived_on_time_pct`](#arrived_on_time_pct) | Arrived on time % | % | `IF(bookings_arrived > 0, bookings_ontime / bookings_arrived * 100, 0)` | [`bookings_arrived`](#measure-bookings_arrived), [`bookings_ontime`](#measure-bookings_ontime) |
| [`budget_picks_m`](#budget_picks_m) | Budget picks | shippers | `budget_picks` | [`budget_picks`](#measure-budget_picks) |
| [`fill_rate_qty`](#fill_rate_qty) | Fill Rate by Qty | % | `IF(order_qty > 0, shipped_qty / order_qty * 100, 0)` | [`order_qty`](#measure-order_qty), [`shipped_qty`](#measure-shipped_qty) |
| [`lines_per_hour`](#lines_per_hour) | Lines Per Hour | lines/hr | `IF(pick_minutes > 0, pick_lines / (pick_minutes / 60), 0)` | [`pick_minutes`](#measure-pick_minutes), [`pick_lines`](#measure-pick_lines) |
| [`open_picks_m`](#open_picks_m) | Open pick assignments | assignments | `open_picks` | [`open_picks`](#measure-open_picks) |
| [`orders_shipped_count`](#orders_shipped_count) | Orders Shipped (count) | orders | `orders_shipped` | [`orders_shipped`](#measure-orders_shipped) |
| [`pick_capacity_m`](#pick_capacity_m) | Picking capacity | shippers | `pick_capacity` | [`pick_capacity`](#measure-pick_capacity) |
| [`pick_rate`](#pick_rate) | Pick rate | shippers / hr | `IF(pick_minutes > 0, picks_shippers / (pick_minutes / 60), 0)` | [`pick_minutes`](#measure-pick_minutes), [`picks_shippers`](#measure-picks_shippers) |
| [`pick_shippers_m`](#pick_shippers_m) | Pick (shippers) | Shippers | `picks_shippers` | [`picks_shippers`](#measure-picks_shippers) |
| [`pick_shippers_ship_m`](#pick_shippers_ship_m) | Picks (shippers) by ship date | shippers | `picks_shippers_ship` | [`picks_shippers_ship`](#measure-picks_shippers_ship) |
| [`pick_slot_utilization_pct`](#pick_slot_utilization_pct) | Pick slot utilization | % | `IF(pick_slots_total > 0, pick_slots_assigned / pick_slots_total * 100, 0)` | [`pick_slots_total`](#measure-pick_slots_total), [`pick_slots_assigned`](#measure-pick_slots_assigned) |
| [`picking_pct_compl`](#picking_pct_compl) | Picking Percent Complete | % | `IF(plan_pick_shippers > 0, picks_shippers_ship / plan_pick_shippers * 100, 0)` | [`plan_pick_shippers`](#measure-plan_pick_shippers), [`picks_shippers_ship`](#measure-picks_shippers_ship) |
| [`picks_cube_m`](#picks_cube_m) | Picked cube | liters | `pick_cube` | [`pick_cube`](#measure-pick_cube) |
| [`picks_released`](#picks_released) | Picks released | shippers | `released_shippers` | [`released_shippers`](#measure-released_shippers) |
| [`picks_units_m`](#picks_units_m) | Picks (units) | units | `pick_units` | [`pick_units`](#measure-pick_units) |
| [`picks_vs_budget_pct`](#picks_vs_budget_pct) | Picks vs budget | % | `IF(budget_picks > 0, picks_shippers / budget_picks * 100, 0)` | [`budget_picks`](#measure-budget_picks), [`picks_shippers`](#measure-picks_shippers) |
| [`plan_pick_shippers_m`](#plan_pick_shippers_m) | Planned picks | shippers | `plan_pick_shippers` | [`plan_pick_shippers`](#measure-plan_pick_shippers) |
| [`plan_pick_units_m`](#plan_pick_units_m) | Planned pick units | units | `plan_pick_units` | [`plan_pick_units`](#measure-plan_pick_units) |
| [`putaway_tasks_m`](#putaway_tasks_m) | Putaways | tasks | `putaway_tasks` | [`putaway_tasks`](#measure-putaway_tasks) |
| [`receipts_due_m`](#receipts_due_m) | Receipts due | receipts | `receipts_due` | [`receipts_due`](#measure-receipts_due) |
| [`receipts_late_pct`](#receipts_late_pct) | Receipts arrived late % | % | `IF(receipts_arrived > 0, receipts_late_arrival / receipts_arrived * 100, 0)` | [`receipts_arrived`](#measure-receipts_arrived), [`receipts_late_arrival`](#measure-receipts_late_arrival) |
| [`received_pallets_m`](#received_pallets_m) | Received pallets | pallets | `received_pallets` | [`received_pallets`](#measure-received_pallets) |
| [`received_pallets_pct_of_plan`](#received_pallets_pct_of_plan) | Received pallets % of plan | % | `IF(planned_pallets > 0, received_pallets_sched / planned_pallets * 100, 0)` | [`planned_pallets`](#measure-planned_pallets), [`received_pallets_sched`](#measure-received_pallets_sched) |
| [`received_shippers_m`](#received_shippers_m) | Received Shippers | shippers | `received_shippers` | [`received_shippers`](#measure-received_shippers) |
| [`received_shippers_pct_of_plan`](#received_shippers_pct_of_plan) | Received shippers % of plan | % | `IF(expected_shippers > 0, received_shippers_sched / expected_shippers * 100, 0)` | [`expected_shippers`](#measure-expected_shippers), [`received_shippers_sched`](#measure-received_shippers_sched) |
| [`reserve_slot_utilization_pct`](#reserve_slot_utilization_pct) | Reserve slot utilization | % | `IF(reserve_slots_total > 0, reserve_slots_occupied / reserve_slots_total * 100, 0)` | [`reserve_slots_total`](#measure-reserve_slots_total), [`reserve_slots_occupied`](#measure-reserve_slots_occupied) |
| [`scratch_pct`](#scratch_pct) | Scratch % | % | `IF(plan_pick_shippers > 0, scratched_shippers / plan_pick_shippers * 100, 0)` | [`plan_pick_shippers`](#measure-plan_pick_shippers), [`scratched_shippers`](#measure-scratched_shippers) |
| [`shipment_lines_open_m`](#shipment_lines_open_m) | Shipment lines open | lines | `shipment_lines_open` | [`shipment_lines_open`](#measure-shipment_lines_open) |
| [`shipments_closed_pct`](#shipments_closed_pct) | Shipments closed % | % | `IF(shipments_due > 0, shipments_closed / shipments_due * 100, 0)` | [`shipments_due`](#measure-shipments_due), [`shipments_closed`](#measure-shipments_closed) |
| [`tasks_per_labour_hour`](#tasks_per_labour_hour) | Tasks per Labour Hour | tasks/h | `IF(labour_minutes > 0, tasks_completed / (labour_minutes / 60), 0)` | [`labour_minutes`](#measure-labour_minutes), [`tasks_completed`](#measure-tasks_completed) |
| [`units_per_hour`](#units_per_hour) | Pick Units per Hour | units / hr | `IF(pick_minutes > 0, pick_units_picked / (pick_minutes / 60), 0)` | [`pick_minutes`](#measure-pick_minutes), [`pick_units_picked`](#measure-pick_units_picked) |

## Metrics

### arrived_on_time_pct

**Arrived on time %**

- Formula: `IF(bookings_arrived > 0, bookings_ontime / bookings_arrived * 100, 0)`
- Unit: %
- Thresholds: red `< 95`, green `>= 95`
- Standard ref M-069

| Measure | ClickHouse objects |
|---|---|
| [`bookings_arrived`](#measure-bookings_arrived) | `ct_reporting.kv_bookings_arrived`<br>`ct_metric.agg_bookings_arrived`<br>`ct_metric.agg_bookings_arrived_mv`<br>row policy `tenant_scope` on `ct_metric.agg_bookings_arrived` |
| [`bookings_ontime`](#measure-bookings_ontime) | `ct_reporting.kv_bookings_ontime`<br>`ct_metric.agg_bookings_ontime`<br>`ct_metric.agg_bookings_ontime_mv`<br>row policy `tenant_scope` on `ct_metric.agg_bookings_ontime` |

### budget_picks_m

**Budget picks** — Shippers budgeted to be picked, keyed in ct-config Budgets. The target for pick_shippers_m cards.

- Formula: `budget_picks`
- Unit: shippers

| Measure | ClickHouse objects |
|---|---|
| [`budget_picks`](#measure-budget_picks) | `ct_reporting.kv_budget_picks`<br>`ct_metric.agg_budget_picks`<br>`ct_metric.agg_budget_picks_mv`<br>row policy `tenant_scope` on `ct_metric.agg_budget_picks` |

### fill_rate_qty

**Fill Rate by Qty** — Units shipped as a share of units ordered.

- Formula: `IF(order_qty > 0, shipped_qty / order_qty * 100, 0)`
- Unit: %
- Thresholds: red `< 95`, amber `< 98`, green `>= 98`
- Standard ref M-073; owner Daryl

| Measure | ClickHouse objects |
|---|---|
| [`order_qty`](#measure-order_qty) | `ct_reporting.kv_order_qty`<br>`ct_metric.agg_order_qty`<br>`ct_metric.agg_order_qty_mv`<br>row policy `tenant_scope` on `ct_metric.agg_order_qty` |
| [`shipped_qty`](#measure-shipped_qty) | `ct_reporting.kv_shipped_qty`<br>`ct_metric.agg_shipped_qty`<br>`ct_metric.agg_shipped_qty_mv`<br>row policy `tenant_scope` on `ct_metric.agg_shipped_qty` |

### lines_per_hour

**Lines Per Hour** — Lines picked per hour

- Formula: `IF(pick_minutes > 0, pick_lines / (pick_minutes / 60), 0)`
- Unit: lines/hr
- Standard ref M-074

| Measure | ClickHouse objects |
|---|---|
| [`pick_minutes`](#measure-pick_minutes) | `ct_reporting.kv_pick_minutes`<br>`ct_metric.agg_pick_minutes`<br>`ct_metric.agg_pick_minutes_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_minutes` |
| [`pick_lines`](#measure-pick_lines) | `ct_reporting.kv_pick_lines`<br>`ct_metric.agg_pick_lines`<br>`ct_metric.agg_pick_lines_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_lines` |

### open_picks_m

**Open pick assignments** — Selection-pick assignments not yet complete.

- Formula: `open_picks`
- Unit: assignments

| Measure | ClickHouse objects |
|---|---|
| [`open_picks`](#measure-open_picks) | `ct_reporting.kv_open_picks`<br>`ct_metric.agg_open_picks`<br>`ct_metric.agg_open_picks_mv`<br>row policy `tenant_scope` on `ct_metric.agg_open_picks` |

### orders_shipped_count

**Orders Shipped (count)** — Distinct orders with at least one unit shipped.

- Formula: `orders_shipped`
- Unit: orders
- Owner Daryl

| Measure | ClickHouse objects |
|---|---|
| [`orders_shipped`](#measure-orders_shipped) | `ct_reporting.kv_orders_shipped`<br>`ct_metric.agg_orders_shipped`<br>`ct_metric.agg_orders_shipped_mv`<br>row policy `tenant_scope` on `ct_metric.agg_orders_shipped` |

### pick_capacity_m

**Picking capacity** — Shippers the pick team can pick, keyed in ct-config Budgets.

- Formula: `pick_capacity`
- Unit: shippers

| Measure | ClickHouse objects |
|---|---|
| [`pick_capacity`](#measure-pick_capacity) | `ct_reporting.kv_pick_capacity`<br>`ct_metric.agg_pick_capacity`<br>`ct_metric.agg_pick_capacity_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_capacity` |

### pick_rate

**Pick rate** — The rate of picking

- Formula: `IF(pick_minutes > 0, picks_shippers / (pick_minutes / 60), 0)`
- Unit: shippers / hr
- Standard ref M-002

| Measure | ClickHouse objects |
|---|---|
| [`pick_minutes`](#measure-pick_minutes) | `ct_reporting.kv_pick_minutes`<br>`ct_metric.agg_pick_minutes`<br>`ct_metric.agg_pick_minutes_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_minutes` |
| [`picks_shippers`](#measure-picks_shippers) | `ct_reporting.kv_picks_shippers`<br>`ct_metric.agg_picks_shippers`<br>`ct_metric.agg_picks_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_picks_shippers` |

### pick_shippers_m

**Pick (shippers)** — Shippers picked on completed selection-pick assignments, dated by when the pick was completed (picking ahead counts on the day it was done). Use this against budgets and for pick rates; against the plan use Picks (shippers) by ship date.

- Formula: `picks_shippers`
- Unit: Shippers
- Standard ref M-001/M-044

| Measure | ClickHouse objects |
|---|---|
| [`picks_shippers`](#measure-picks_shippers) | `ct_reporting.kv_picks_shippers`<br>`ct_metric.agg_picks_shippers`<br>`ct_metric.agg_picks_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_picks_shippers` |

### pick_shippers_ship_m

**Picks (shippers) by ship date** — Shippers picked, dated by the shipment's ship date: work picked ahead counts on the day it ships. Compare this with the plan (plan_pick_shippers_m). For budgets and pick rates use Picks (shippers), dated by when the pick was completed.

- Formula: `picks_shippers_ship`
- Unit: shippers
- Standard ref M-044

| Measure | ClickHouse objects |
|---|---|
| [`picks_shippers_ship`](#measure-picks_shippers_ship) | `ct_reporting.kv_picks_shippers_ship`<br>`ct_metric.agg_picks_shippers_ship`<br>`ct_metric.agg_picks_shippers_ship_mv`<br>row policy `tenant_scope` on `ct_metric.agg_picks_shippers_ship` |

### pick_slot_utilization_pct

**Pick slot utilization**

- Formula: `IF(pick_slots_total > 0, pick_slots_assigned / pick_slots_total * 100, 0)`
- Unit: %
- Standard ref M-016

| Measure | ClickHouse objects |
|---|---|
| [`pick_slots_total`](#measure-pick_slots_total) | `ct_reporting.kv_pick_slots_total`<br>`ct_metric.agg_pick_slots_total`<br>`ct_metric.agg_pick_slots_total_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_slots_total` |
| [`pick_slots_assigned`](#measure-pick_slots_assigned) | `ct_reporting.kv_pick_slots_assigned`<br>`ct_metric.agg_pick_slots_assigned`<br>`ct_metric.agg_pick_slots_assigned_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_slots_assigned` |

### picking_pct_compl

**Picking Percent Complete** — Shippers picked for a ship date as a percentage of the shippers planned for it. Both sides are dated by ship date, so picking ahead counts towards the day the work ships.

- Formula: `IF(plan_pick_shippers > 0, picks_shippers_ship / plan_pick_shippers * 100, 0)`
- Unit: %
- Standard ref M-047

| Measure | ClickHouse objects |
|---|---|
| [`plan_pick_shippers`](#measure-plan_pick_shippers) | `ct_reporting.kv_plan_pick_shippers`<br>`ct_metric.agg_plan_pick_shippers`<br>`ct_metric.agg_plan_pick_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_plan_pick_shippers` |
| [`picks_shippers_ship`](#measure-picks_shippers_ship) | `ct_reporting.kv_picks_shippers_ship`<br>`ct_metric.agg_picks_shippers_ship`<br>`ct_metric.agg_picks_shippers_ship_mv`<br>row policy `tenant_scope` on `ct_metric.agg_picks_shippers_ship` |

### picks_cube_m

**Picked cube**

- Formula: `pick_cube`
- Unit: liters
- Standard ref M-014

| Measure | ClickHouse objects |
|---|---|
| [`pick_cube`](#measure-pick_cube) | `ct_reporting.kv_pick_cube`<br>`ct_metric.agg_pick_cube`<br>`ct_metric.agg_pick_cube_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_cube` |

### picks_released

**Picks released** — Shippers released to pick for the ship date. Compared with Planned picks (plan_pick_shippers_m) on a progress card; its thresholds are percent of plan.

- Formula: `released_shippers`
- Unit: shippers
- Thresholds: red `< 80`, amber `< 95`, green `>= 95`

| Measure | ClickHouse objects |
|---|---|
| [`released_shippers`](#measure-released_shippers) | `ct_reporting.kv_released_shippers`<br>`ct_metric.agg_released_shippers`<br>`ct_metric.agg_released_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_released_shippers` |

### picks_units_m

**Picks (units)** — Units picked on completed assignment lines, dated by the shipment's ship date: the like-for-like actual for Planned pick units. Units dated by when they were picked are the measure pick_units_picked.

- Formula: `pick_units`
- Unit: units
- Standard ref M-050

| Measure | ClickHouse objects |
|---|---|
| [`pick_units`](#measure-pick_units) | `ct_reporting.kv_pick_units`<br>`ct_metric.agg_pick_units`<br>`ct_metric.agg_pick_units_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_units` |

### picks_vs_budget_pct

**Picks vs budget** — Shippers picked, dated by when the pick was completed, as a percentage of the budget keyed in ct-config Budgets.

- Formula: `IF(budget_picks > 0, picks_shippers / budget_picks * 100, 0)`
- Unit: %
- Standard ref M-047

| Measure | ClickHouse objects |
|---|---|
| [`budget_picks`](#measure-budget_picks) | `ct_reporting.kv_budget_picks`<br>`ct_metric.agg_budget_picks`<br>`ct_metric.agg_budget_picks_mv`<br>row policy `tenant_scope` on `ct_metric.agg_budget_picks` |
| [`picks_shippers`](#measure-picks_shippers) | `ct_reporting.kv_picks_shippers`<br>`ct_metric.agg_picks_shippers`<br>`ct_metric.agg_picks_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_picks_shippers` |

### plan_pick_shippers_m

**Planned picks** — Shippers on the plan lines for a ship date (shipments not cancelled). Compare with Picks (shippers) by ship date; Picks released counts only what has been released.

- Formula: `plan_pick_shippers`
- Unit: shippers
- Standard ref M-045

| Measure | ClickHouse objects |
|---|---|
| [`plan_pick_shippers`](#measure-plan_pick_shippers) | `ct_reporting.kv_plan_pick_shippers`<br>`ct_metric.agg_plan_pick_shippers`<br>`ct_metric.agg_plan_pick_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_plan_pick_shippers` |

### plan_pick_units_m

**Planned pick units** — Units accepted on the plan lines for a ship date (shipments not cancelled). Compare with Pick units (picks_units_m), which is dated by ship date too.

- Formula: `plan_pick_units`
- Unit: units

| Measure | ClickHouse objects |
|---|---|
| [`plan_pick_units`](#measure-plan_pick_units) | `ct_reporting.kv_plan_pick_units`<br>`ct_metric.agg_plan_pick_units`<br>`ct_metric.agg_plan_pick_units_mv`<br>row policy `tenant_scope` on `ct_metric.agg_plan_pick_units` |

### putaway_tasks_m

**Putaways**

- Formula: `putaway_tasks`
- Unit: tasks
- Standard ref M-068

| Measure | ClickHouse objects |
|---|---|
| [`putaway_tasks`](#measure-putaway_tasks) | `ct_reporting.kv_putaway_tasks`<br>`ct_metric.agg_putaway_tasks`<br>`ct_metric.agg_putaway_tasks_mv`<br>row policy `tenant_scope` on `ct_metric.agg_putaway_tasks` |

### receipts_due_m

**Receipts due** — Receipts scheduled for the day.

- Formula: `receipts_due`
- Unit: receipts

| Measure | ClickHouse objects |
|---|---|
| [`receipts_due`](#measure-receipts_due) | `ct_reporting.kv_receipts_due`<br>`ct_metric.agg_receipts_due`<br>`ct_metric.agg_receipts_due_mv`<br>row policy `tenant_scope` on `ct_metric.agg_receipts_due` |

### receipts_late_pct

**Receipts arrived late %** — Of the receipts that arrived, the share later than the arrival tolerance.

- Formula: `IF(receipts_arrived > 0, receipts_late_arrival / receipts_arrived * 100, 0)`
- Unit: %

| Measure | ClickHouse objects |
|---|---|
| [`receipts_arrived`](#measure-receipts_arrived) | `ct_reporting.kv_receipts_arrived`<br>`ct_metric.agg_receipts_arrived`<br>`ct_metric.agg_receipts_arrived_mv`<br>row policy `tenant_scope` on `ct_metric.agg_receipts_arrived` |
| [`receipts_late_arrival`](#measure-receipts_late_arrival) | `ct_reporting.kv_receipts_late_arrival`<br>`ct_metric.agg_receipts_late_arrival`<br>`ct_metric.agg_receipts_late_arrival_mv`<br>row policy `tenant_scope` on `ct_metric.agg_receipts_late_arrival` |

### received_pallets_m

**Received pallets**

- Formula: `received_pallets`
- Unit: pallets
- Standard ref M-031

| Measure | ClickHouse objects |
|---|---|
| [`received_pallets`](#measure-received_pallets) | `ct_reporting.kv_received_pallets`<br>`ct_metric.agg_received_pallets`<br>`ct_metric.agg_received_pallets_mv`<br>row policy `tenant_scope` on `ct_metric.agg_received_pallets` |

### received_pallets_pct_of_plan

**Received pallets % of plan**

- Formula: `IF(planned_pallets > 0, received_pallets_sched / planned_pallets * 100, 0)`
- Unit: %
- Standard ref M-034

| Measure | ClickHouse objects |
|---|---|
| [`planned_pallets`](#measure-planned_pallets) | `ct_reporting.kv_planned_pallets`<br>`ct_metric.agg_planned_pallets`<br>`ct_metric.agg_planned_pallets_mv`<br>row policy `tenant_scope` on `ct_metric.agg_planned_pallets` |
| [`received_pallets_sched`](#measure-received_pallets_sched) | `ct_reporting.kv_received_pallets_sched`<br>`ct_metric.agg_received_pallets_sched`<br>`ct_metric.agg_received_pallets_sched_mv`<br>row policy `tenant_scope` on `ct_metric.agg_received_pallets_sched` |

### received_shippers_m

**Received Shippers**

- Formula: `received_shippers`
- Unit: shippers
- Standard ref M-036

| Measure | ClickHouse objects |
|---|---|
| [`received_shippers`](#measure-received_shippers) | `ct_reporting.kv_received_shippers`<br>`ct_metric.agg_received_shippers`<br>`ct_metric.agg_received_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_received_shippers` |

### received_shippers_pct_of_plan

**Received shippers % of plan**

- Formula: `IF(expected_shippers > 0, received_shippers_sched / expected_shippers * 100, 0)`
- Unit: %
- Standard ref M-039

| Measure | ClickHouse objects |
|---|---|
| [`expected_shippers`](#measure-expected_shippers) | `ct_reporting.kv_expected_shippers`<br>`ct_metric.agg_expected_shippers`<br>`ct_metric.agg_expected_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_expected_shippers` |
| [`received_shippers_sched`](#measure-received_shippers_sched) | `ct_reporting.kv_received_shippers_sched`<br>`ct_metric.agg_received_shippers_sched`<br>`ct_metric.agg_received_shippers_sched_mv`<br>row policy `tenant_scope` on `ct_metric.agg_received_shippers_sched` |

### reserve_slot_utilization_pct

**Reserve slot utilization**

- Formula: `IF(reserve_slots_total > 0, reserve_slots_occupied / reserve_slots_total * 100, 0)`
- Unit: %
- Standard ref M-017

| Measure | ClickHouse objects |
|---|---|
| [`reserve_slots_total`](#measure-reserve_slots_total) | `ct_reporting.kv_reserve_slots_total`<br>`ct_metric.agg_reserve_slots_total`<br>`ct_metric.agg_reserve_slots_total_mv`<br>row policy `tenant_scope` on `ct_metric.agg_reserve_slots_total` |
| [`reserve_slots_occupied`](#measure-reserve_slots_occupied) | `ct_reporting.kv_reserve_slots_occupied`<br>`ct_metric.agg_reserve_slots_occupied`<br>`ct_metric.agg_reserve_slots_occupied_mv`<br>row policy `tenant_scope` on `ct_metric.agg_reserve_slots_occupied` |

### scratch_pct

**Scratch %**

- Formula: `IF(plan_pick_shippers > 0, scratched_shippers / plan_pick_shippers * 100, 0)`
- Unit: %
- Thresholds: red `> 0.1`, green `<= 0.1`
- Standard ref M-005

| Measure | ClickHouse objects |
|---|---|
| [`plan_pick_shippers`](#measure-plan_pick_shippers) | `ct_reporting.kv_plan_pick_shippers`<br>`ct_metric.agg_plan_pick_shippers`<br>`ct_metric.agg_plan_pick_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_plan_pick_shippers` |
| [`scratched_shippers`](#measure-scratched_shippers) | `ct_reporting.kv_scratched_shippers`<br>`ct_metric.agg_scratched_shippers`<br>`ct_metric.agg_scratched_shippers_mv`<br>row policy `tenant_scope` on `ct_metric.agg_scratched_shippers` |

### shipment_lines_open_m

**Shipment lines open** — Plan lines released and not yet shipped.

- Formula: `shipment_lines_open`
- Unit: lines

| Measure | ClickHouse objects |
|---|---|
| [`shipment_lines_open`](#measure-shipment_lines_open) | `ct_reporting.kv_shipment_lines_open`<br>`ct_metric.agg_shipment_lines_open`<br>`ct_metric.agg_shipment_lines_open_mv`<br>row policy `tenant_scope` on `ct_metric.agg_shipment_lines_open` |

### shipments_closed_pct

**Shipments closed %** — Planned shipments for the day whose released units have all shipped.

- Formula: `IF(shipments_due > 0, shipments_closed / shipments_due * 100, 0)`
- Unit: %

| Measure | ClickHouse objects |
|---|---|
| [`shipments_due`](#measure-shipments_due) | `ct_reporting.kv_shipments_due`<br>`ct_metric.agg_shipments_due`<br>`ct_metric.agg_shipments_due_mv`<br>row policy `tenant_scope` on `ct_metric.agg_shipments_due` |
| [`shipments_closed`](#measure-shipments_closed) | `ct_reporting.kv_shipments_closed`<br>`ct_metric.agg_shipments_closed`<br>`ct_metric.agg_shipments_closed_mv`<br>row policy `tenant_scope` on `ct_metric.agg_shipments_closed` |

### tasks_per_labour_hour

**Tasks per Labour Hour** — Completed tasks per paid labour hour. Stand-in for M-074 until the pick task types are confirmed.

- Formula: `IF(labour_minutes > 0, tasks_completed / (labour_minutes / 60), 0)`
- Unit: tasks/h
- Owner Daryl

| Measure | ClickHouse objects |
|---|---|
| [`labour_minutes`](#measure-labour_minutes) | `ct_reporting.kv_labour_minutes`<br>`ct_metric.agg_labour_minutes`<br>`ct_metric.agg_labour_minutes_mv`<br>row policy `tenant_scope` on `ct_metric.agg_labour_minutes` |
| [`tasks_completed`](#measure-tasks_completed) | `ct_reporting.kv_tasks_completed`<br>`ct_metric.agg_tasks_completed`<br>`ct_metric.agg_tasks_completed_mv`<br>row policy `tenant_scope` on `ct_metric.agg_tasks_completed` |

### units_per_hour

**Pick Units per Hour** — Retail units picked per hour of picking. Units and minutes are both dated by when the pick was done.

- Formula: `IF(pick_minutes > 0, pick_units_picked / (pick_minutes / 60), 0)`
- Unit: units / hr
- Standard ref M-075

| Measure | ClickHouse objects |
|---|---|
| [`pick_minutes`](#measure-pick_minutes) | `ct_reporting.kv_pick_minutes`<br>`ct_metric.agg_pick_minutes`<br>`ct_metric.agg_pick_minutes_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_minutes` |
| [`pick_units_picked`](#measure-pick_units_picked) | `ct_reporting.kv_pick_units_picked`<br>`ct_metric.agg_pick_units_picked`<br>`ct_metric.agg_pick_units_picked_mv`<br>row policy `tenant_scope` on `ct_metric.agg_pick_units_picked` |

## Measures

### Measure: bookings_arrived

**Bookings arrived**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_booking` |
| Time column | `truck_arrived_ts` |
| Filter | `is_arrived = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `trader_code`, `trader_type_code` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:23 UTC |
| Refresh | 2 min |
| Standard ref | M-069 |
| Used by metrics | `arrived_on_time_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_bookings_arrived` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_bookings_arrived` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_bookings_arrived_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_bookings_arrived` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: bookings_ontime

**Bookings On Time**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_booking` |
| Time column | `truck_arrived_ts` |
| Filter | `is_arrived = 1 AND is_on_time = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `trader_code`, `trader_type_code` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:23 UTC |
| Refresh | 2 min |
| Standard ref | M-069 |
| Used by metrics | `arrived_on_time_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_bookings_ontime` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_bookings_ontime` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_bookings_ontime_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_bookings_ontime` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: budget_picks

**Budget picks (shippers)** — Shippers budgeted to be picked, keyed in ct-config Budgets and spread to days.

| Property | Value |
|---|---|
| Aggregation | SUM of `budget_value` |
| Source | `ct_reporting.dv_budget` |
| Time column | `budget_date` |
| Filter | `activity_code = 'picks'` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:23 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-047 |
| Used by metrics | `budget_picks_m`, `picks_vs_budget_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_budget_picks` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_budget_picks` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_budget_picks_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_budget_picks` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: expected_shippers

**Expected shippers**

| Property | Value |
|---|---|
| Aggregation | SUM of `expected_shippers` |
| Source | `ct_reporting.dv_receipt_line` |
| Time column | `header_scheduled_date` |
| Filter | `expected_qty > 0` |
| Breakdowns | `facility_code`, `warehouse_code`, `header_from_trader` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:23 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-037 |
| Used by metrics | `received_shippers_pct_of_plan` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_expected_shippers` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_expected_shippers` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_expected_shippers_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_expected_shippers` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: labour_minutes

**Labour Minutes** — Paid minutes of employee activity sessions, dated by session start.

| Property | Value |
|---|---|
| Aggregation | SUM of `paid_minutes` |
| Source | `ct_reporting.dv_labour_session` |
| Time column | `started_ts` |
| Breakdowns | `company_code`, `facility_code`, `warehouse_code`, `department_code` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:24 UTC |
| Refresh | 2 min |
| Used by metrics | `tasks_per_labour_hour` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_labour_minutes` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_labour_minutes` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_labour_minutes_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_labour_minutes` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: open_picks

**Open pick assignments** — Selection-pick (SLT) assignments not yet complete, by the day they were assigned.

| Property | Value |
|---|---|
| Aggregation | SUM of `assignment_count` |
| Source | `ct_reporting.dv_open_assignment` |
| Time column | `assign_date` |
| Filter | `work_type = 'SLT'` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:24 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `open_picks_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_open_picks` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_open_picks` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_open_picks_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_open_picks` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: order_qty

**Order Qty** — Units ordered on shipment lines, dated by the shipment's ship date.

| Property | Value |
|---|---|
| Aggregation | SUM of `order_qty` |
| Source | `ct_reporting.dv_shipment_line` |
| Time column | `header_ship_date` |
| Breakdowns | `company_code`, `facility_code`, `warehouse_code`, `customer_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:24 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-073 |
| Used by metrics | `fill_rate_qty` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_order_qty` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_order_qty` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_order_qty_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_order_qty` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: orders_shipped

**Orders Shipped** — Distinct orders with at least one unit shipped, dated by ship date.

| Property | Value |
|---|---|
| Aggregation | DISTINCT of `order_number` |
| Source | `ct_reporting.dv_shipment_line` |
| Time column | `header_ship_date` |
| Filter | `shipped_qty > 0` |
| Breakdowns | `company_code`, `facility_code`, `warehouse_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:24 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `orders_shipped_count` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_orders_shipped` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_orders_shipped` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_orders_shipped_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_orders_shipped` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_capacity

**Picking capacity (shippers)** — Shippers the warehouse can pick, keyed in ct-config Budgets and spread to days.

| Property | Value |
|---|---|
| Aggregation | SUM of `budget_value` |
| Source | `ct_reporting.dv_budget` |
| Time column | `budget_date` |
| Filter | `activity_code = 'pick_capacity'` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:24 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-049 |
| Used by metrics | `pick_capacity_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_capacity` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_capacity` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_capacity_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_capacity` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_cube

**Pick Cube**

| Property | Value |
|---|---|
| Aggregation | SUM of `pack_cube` |
| Source | `ct_reporting.dv_assignment` |
| Time column | `completed_ts` |
| Filter | `work_type = 'SLT' AND is_complete = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `section_code`, `shift_code`, `employee_code` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:24 UTC |
| Refresh | 2 min |
| Standard ref | M-014 |
| Used by metrics | `picks_cube_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_cube` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_cube` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_cube_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_cube` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_lines

**Pick Lines**

| Property | Value |
|---|---|
| Aggregation | SUM of `line_qty` |
| Source | `ct_reporting.dv_assignment` |
| Time column | `completed_ts` |
| Filter | `work_type = 'SLT' AND is_complete = 1` |
| Breakdowns | `warehouse_code`, `facility_code`, `section_code`, `employee_code`, `order_type` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:25 UTC |
| Refresh | 2 min |
| Standard ref | M-074 |
| Used by metrics | `lines_per_hour` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_lines` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_lines` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_lines_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_lines` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_minutes

**Pick Minutes**

| Property | Value |
|---|---|
| Aggregation | SUM of `actual_minutes` |
| Source | `ct_reporting.dv_assignment` |
| Time column | `completed_ts` |
| Filter | `work_type = 'SLT' AND is_complete = 1` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `shift_code` as `shift`, `employee_code` as `employee` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:25 UTC |
| Refresh | 2 min |
| Standard ref | M-002 |
| Used by metrics | `lines_per_hour`, `pick_rate`, `units_per_hour` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_minutes` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_minutes` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_minutes_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_minutes` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_slots_assigned

**Pick slots with item, assigned**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_location` |
| Time column | `as_at` |
| Filter | `is_pick_face = 1 AND has_item_assigned = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `section_code`, `aisle`, `slot_type_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:25 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-016 |
| Used by metrics | `pick_slot_utilization_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_slots_assigned` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_slots_assigned` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_slots_assigned_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_slots_assigned` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_slots_total

**Pick Slots**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_location` |
| Time column | `as_at` |
| Filter | `is_pick_face = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `section_code`, `aisle`, `slot_type_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:25 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-057 |
| Used by metrics | `pick_slot_utilization_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_slots_total` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_slots_total` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_slots_total_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_slots_total` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_units

**Pick Units** — Units picked on completed assignment lines, dated by the shipment's ship date: the like-for-like actual for plan_pick_units. For rates and budgets use pick_units_picked (dated by pick time).

| Property | Value |
|---|---|
| Aggregation | SUM of `picked_units` |
| Source | `ct_reporting.dv_assignment_line` |
| Time column | `ship_date` |
| Filter | `is_complete = 1` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `customer_code` as `customer`, `order_type` as `ordertype` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 19:05 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-050 |
| Used by metrics | `picks_units_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_units` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_units` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_units_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_units` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: pick_units_picked

**Pick units by pick time** — Units picked on completed assignment lines, dated by the time they were picked. The basis for unit pick rates and budgets; for comparison with plan_pick_units use pick_units (dated by ship date).

| Property | Value |
|---|---|
| Aggregation | SUM of `picked_units` |
| Source | `ct_reporting.dv_assignment_line` |
| Time column | `picked_ts` |
| Filter | `is_complete = 1` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `customer_code` as `customer`, `order_type` as `ordertype` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 19:04 UTC |
| Refresh | 2 min |
| Standard ref | M-050 |
| Used by metrics | `units_per_hour` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_pick_units_picked` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_units_picked` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_pick_units_picked_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_pick_units_picked` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: picks_shippers

**Picks (shippers)** — Shippers picked on completed selection-pick (SLT) assignments, dated by when the pick was completed. The actual for budgets and pick rates; against the plan use picks_shippers_ship (dated by ship date).

| Property | Value |
|---|---|
| Aggregation | SUM of `case_qty` |
| Source | `ct_reporting.dv_assignment` |
| Time column | `completed_ts` |
| Filter | `work_type = 'SLT' AND is_complete = 1` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `employee_code` as `employee` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 19:05 UTC |
| Refresh | 2 min |
| Standard ref | M-001/M-044 |
| Used by metrics | `pick_rate`, `pick_shippers_m`, `picks_vs_budget_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_picks_shippers` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_picks_shippers` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_picks_shippers_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_picks_shippers` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: picks_shippers_ship

**Picks (shippers) by ship date** — Shippers picked on completed selection-pick (SLT) assignments, dated by the shipment's ship date, so work picked ahead counts on the day it ships. The like-for-like actual for plan_pick_shippers; for budgets and pick rates use picks_shippers (dated by pick completion).

| Property | Value |
|---|---|
| Aggregation | SUM of `case_qty` |
| Source | `ct_reporting.dv_assignment` |
| Time column | `ship_date` |
| Filter | `work_type = 'SLT' AND is_complete = 1` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `order_type` as `ordertype` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 19:02 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-044 |
| Used by metrics | `pick_shippers_ship_m`, `picking_pct_compl` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_picks_shippers_ship` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_picks_shippers_ship` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_picks_shippers_ship_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_picks_shippers_ship` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: plan_pick_shippers

**Plan Pick Shippers** — The planned number of shippers that will be picked

| Property | Value |
|---|---|
| Aggregation | SUM of `order_shippers` |
| Source | `ct_reporting.dv_planned_shipment_line` |
| Time column | `ship_date` |
| Filter | `header_shipment_status_code != '4'` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `order_type` as `ordertype` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:27 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-045 |
| Used by metrics | `picking_pct_compl`, `plan_pick_shippers_m`, `scratch_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_plan_pick_shippers` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_plan_pick_shippers` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_plan_pick_shippers_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_plan_pick_shippers` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: plan_pick_units

**Planned Pick Units**

| Property | Value |
|---|---|
| Aggregation | SUM of `accepted_units` |
| Source | `ct_reporting.dv_planned_shipment_line` |
| Time column | `ship_date` |
| Filter | `header_shipment_status_code != '4'` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `order_type` as `ordertype` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:27 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-045 |
| Used by metrics | `plan_pick_units_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_plan_pick_units` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_plan_pick_units` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_plan_pick_units_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_plan_pick_units` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: planned_pallets

**Planned Pallets**

| Property | Value |
|---|---|
| Aggregation | SUM of `planned_pallets` |
| Source | `ct_reporting.dv_receipt_line` |
| Time column | `header_scheduled_date` |
| Filter | `expected_qty > 0` |
| Breakdowns | `facility_code`, `warehouse_code`, `header_from_trader` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:27 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-032 |
| Used by metrics | `received_pallets_pct_of_plan` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_planned_pallets` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_planned_pallets` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_planned_pallets_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_planned_pallets` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: putaway_act_time

**Putaway actual time**

| Property | Value |
|---|---|
| Aggregation | SUM of `total_act_time` |
| Source | `ct_reporting.dv_task` |
| Time column | `completed_ts` |
| Filter | `task_type_code = 'P' AND is_complete = 1 AND completed_ts < '2100-01-01'` |
| Breakdowns | `facility_code`, `warehouse_code`, `department_code`, `employee_code` |
| Detail level | 1h |
| Build | live / view, built 2026-10-29 14:27 UTC |
| Refresh | n/a (plain view) |
| Standard ref | M-068 |
| Used by metrics | — (not used by any metric) |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_putaway_act_time` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |

### Measure: putaway_tasks

**Putaway tasks completed**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_task` |
| Time column | `completed_ts` |
| Filter | `task_type_code = 'P' AND is_complete = 1 AND completed_ts < '2100-01-01'` |
| Breakdowns | `facility_code`, `warehouse_code`, `department_code`, `employee_code` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:27 UTC |
| Refresh | 2 min |
| Standard ref | M-068 |
| Used by metrics | `putaway_tasks_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_putaway_tasks` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_putaway_tasks` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_putaway_tasks_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_putaway_tasks` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: receipts_arrived

**Receipts arrived** — Receipts scheduled for the day whose truck has arrived.

| Property | Value |
|---|---|
| Aggregation | SUM of `is_arrived` |
| Source | `ct_reporting.dv_receipt_due` |
| Time column | `scheduled_date` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:27 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `receipts_late_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_receipts_arrived` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_receipts_arrived` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_receipts_arrived_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_receipts_arrived` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: receipts_due

**Receipts due** — Receipts (PRs) scheduled for the day.

| Property | Value |
|---|---|
| Aggregation | SUM of `receipt_count` |
| Source | `ct_reporting.dv_receipt_due` |
| Time column | `scheduled_date` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:27 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `receipts_due_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_receipts_due` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_receipts_due` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_receipts_due_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_receipts_due` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: receipts_late_arrival

**Receipts arrived late** — Receipts whose truck arrived later than the arrival tolerance after the schedule.

| Property | Value |
|---|---|
| Aggregation | SUM of `is_late_arrival` |
| Source | `ct_reporting.dv_receipt_due` |
| Time column | `scheduled_date` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:28 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `receipts_late_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_receipts_late_arrival` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_receipts_late_arrival` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_receipts_late_arrival_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_receipts_late_arrival` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: received_pallets

**Received Pallets**

| Property | Value |
|---|---|
| Aggregation | SUM of `received_pallets_calc` |
| Source | `ct_reporting.dv_receipt_line` |
| Time column | `header_received_date` |
| Filter | `received_qty > 0` |
| Breakdowns | `facility_code`, `warehouse_code`, `header_receipt_type_code`, `header_delivery_method`, `header_receive_door` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:28 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-031 |
| Used by metrics | `received_pallets_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_received_pallets` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_pallets` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_pallets_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_received_pallets` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: received_pallets_sched

**Received Pallets (by scheduled date)**

| Property | Value |
|---|---|
| Aggregation | SUM of `received_pallets_calc` |
| Source | `ct_reporting.dv_receipt_line` |
| Time column | `header_scheduled_date` |
| Filter | `received_qty > 0` |
| Breakdowns | `facility_code`, `warehouse_code`, `header_from_trader` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:28 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-034 |
| Used by metrics | `received_pallets_pct_of_plan` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_received_pallets_sched` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_pallets_sched` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_pallets_sched_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_received_pallets_sched` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: received_shippers

**Received shippers**

| Property | Value |
|---|---|
| Aggregation | SUM of `received_shippers` |
| Source | `ct_reporting.dv_receipt_line` |
| Time column | `header_received_date` |
| Filter | `received_qty > 0` |
| Breakdowns | `facility_code`, `warehouse_code`, `header_receipt_type_code`, `header_from_trader`, `item_owner` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:28 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-036 |
| Used by metrics | `received_shippers_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_received_shippers` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_shippers` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_shippers_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_received_shippers` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: received_shippers_sched

**Received shippers (by scheduled date)**

| Property | Value |
|---|---|
| Aggregation | SUM of `received_shippers` |
| Source | `ct_reporting.dv_receipt_line` |
| Time column | `header_scheduled_date` |
| Filter | `received_qty > 0` |
| Breakdowns | `facility_code`, `warehouse_code`, `header_from_trader` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:28 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-039 |
| Used by metrics | `received_shippers_pct_of_plan` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_received_shippers_sched` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_shippers_sched` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_received_shippers_sched_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_received_shippers_sched` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: released_shippers

**Released shippers** — Shippers released to pick on the day's plan lines, by ship date: the like-for-like actual for plan_pick_shippers (KPI value card plan K2).

| Property | Value |
|---|---|
| Aggregation | SUM of `released_shippers` |
| Source | `ct_reporting.dv_planned_shipment_line` |
| Time column | `ship_date` |
| Filter | `header_shipment_status_code != '4'` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse`, `section_code` as `section`, `order_type` as `ordertype` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:29 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `picks_released` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_released_shippers` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_released_shippers` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_released_shippers_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_released_shippers` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: reserve_slots_occupied

**Reserve slots with a pallet**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_location` |
| Time column | `as_at` |
| Filter | `is_reserve = 1 AND has_pallet = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `section_code`, `aisle`, `location_type_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:29 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-017 |
| Used by metrics | `reserve_slot_utilization_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_reserve_slots_occupied` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_reserve_slots_occupied` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_reserve_slots_occupied_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_reserve_slots_occupied` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: reserve_slots_total

**Reserve slots**

| Property | Value |
|---|---|
| Aggregation | COUNT |
| Source | `ct_reporting.dv_location` |
| Time column | `as_at` |
| Filter | `is_reserve = 1` |
| Breakdowns | `facility_code`, `warehouse_code`, `section_code`, `aisle`, `slot_type_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:29 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-058 |
| Used by metrics | `reserve_slot_utilization_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_reserve_slots_total` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_reserve_slots_total` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_reserve_slots_total_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_reserve_slots_total` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: scratched_shippers

**Scratched Shippers** — the number of shippers that were scratched

| Property | Value |
|---|---|
| Aggregation | SUM of `scratched_shippers` |
| Source | `ct_reporting.dv_planned_shipment_line` |
| Time column | `ship_date` |
| Filter | `header_shipment_status_code != '4'` |
| Breakdowns | `facility_code`, `warehouse_code`, `section_code`, `order_type` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:29 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-005 |
| Used by metrics | `scratch_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_scratched_shippers` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_scratched_shippers` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_scratched_shippers_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_scratched_shippers` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: shipment_lines_open

**Shipment lines open** — Plan lines with units released and not yet shipped.

| Property | Value |
|---|---|
| Aggregation | SUM of `lines_open` |
| Source | `ct_reporting.dv_shipment_due` |
| Time column | `ship_date` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:29 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `shipment_lines_open_m` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_shipment_lines_open` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipment_lines_open` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipment_lines_open_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_shipment_lines_open` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: shipments_closed

**Shipments closed** — Planned shipments whose released units have all shipped.

| Property | Value |
|---|---|
| Aggregation | SUM of `is_closed` |
| Source | `ct_reporting.dv_shipment_due` |
| Time column | `ship_date` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:29 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `shipments_closed_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_shipments_closed` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipments_closed` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipments_closed_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_shipments_closed` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: shipments_due

**Shipments due** — Planned shipments with that ship date.

| Property | Value |
|---|---|
| Aggregation | SUM of `shipment_count` |
| Source | `ct_reporting.dv_shipment_due` |
| Time column | `ship_date` |
| Breakdowns | `facility_code` as `facility`, `warehouse_code` as `warehouse` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:30 UTC |
| Refresh | 60 min (daily measure) |
| Used by metrics | `shipments_closed_pct` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_shipments_due` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipments_due` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipments_due_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_shipments_due` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: shipped_qty

**Shipped Qty** — Units shipped on shipment lines, dated by the shipment's ship date.

| Property | Value |
|---|---|
| Aggregation | SUM of `shipped_qty` |
| Source | `ct_reporting.dv_shipment_line` |
| Time column | `header_ship_date` |
| Breakdowns | `company_code`, `facility_code`, `warehouse_code`, `customer_code` |
| Detail level | 1d |
| Build | live / preagg, built 2026-10-29 14:30 UTC |
| Refresh | 60 min (daily measure) |
| Standard ref | M-073 |
| Used by metrics | `fill_rate_qty` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_shipped_qty` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipped_qty` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_shipped_qty_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_shipped_qty` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

### Measure: tasks_completed

**Tasks Completed** — Warehouse tasks completed, all task types, dated by completion time. No department breakdown: department_code on tasks is ** or blank for nearly every row.

| Property | Value |
|---|---|
| Aggregation | SUM of `is_complete` |
| Source | `ct_reporting.dv_task` |
| Time column | `completed_ts` |
| Breakdowns | `company_code`, `facility_code`, `warehouse_code`, `task_type_code` |
| Detail level | 1h |
| Build | live / preagg, built 2026-10-29 14:30 UTC |
| Refresh | 2 min |
| Used by metrics | `tasks_per_labour_hour` |

| ClickHouse object | Kind | Role | Cloud (test) | Local (dev) |
|---|---|---|---|---|
| `ct_reporting.kv_tasks_completed` | view | Measure view (read by `GET /values`, OData, Power BI) | ✅ ok | ✅ ok |
| `ct_metric.agg_tasks_completed` | table | Pre-aggregated store (MergeTree) | ✅ ok | ✅ ok |
| `ct_metric.agg_tasks_completed_mv` | materialized_view | Refreshable MV that fills the agg_ table | ✅ ok | ✅ ok |
| `tenant_scope` ON `ct_metric.agg_tasks_completed` | row_policy | Tenant row policy on the agg_ table | ✅ ok | ✅ ok |

## Shared measure support views

Regenerated on every measure or metric save.

| ClickHouse object | Kind | Cloud (test) | Local (dev) |
|---|---|---|---|
| `ct_reporting.kv__catalog` | view | ✅ ok | ✅ ok |
| `ct_reporting.kv__metrics` | view | ✅ ok | ✅ ok |
| `ct_reporting.kv__status` | view | ✅ ok | ✅ ok |
| `ct_reporting.kv__thresholds` | view | ✅ ok | ✅ ok |
