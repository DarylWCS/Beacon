# Budgets as measures

Date: 2026-10-16. Status: accepted and built, amended by the plan's review B1-B16 (`docs/superpowers/plans/2026-10-16-budgets-in-clickhouse.md`). Owner: Daryl. Supersedes `Control Tower/spec-targets-budgets.md` (17 Jul 2026) for the budget half; the metric-target half of that spec is already covered by `metrics.thresholds`, `kv__thresholds` and migration 014.

## Problem

The FRD compares actuals to plan: picks vs planned picks (M-047), received pallets vs plan (M-034, M-035), picks vs capacity (M-049), received cases vs weekly plan (M-039). Two of those plans come out of CSnx data (released shipment lines, PR lines). The rest are numbers Clicks decide: budgeted picks per day per warehouse, budgeted received pallets, picking capacity. Nothing holds them today. There is no table in ClickHouse Cloud or in `ct_config`, and the July spec was never built.

Measures have changed since July. A measure is now a ClickHouse view `ct_reporting.kv_<id>` built from a `dv_`/`rv_` source (`ct_api/app/metrics/ddl.py`, `builder.py`), and a metric is a formula over measure ids. The July design put budgets in Postgres and resolved them inside `GET /values`. That would be a second path for one kind of number. This design makes a budget an ordinary measure.

## Decisions

* **D1. A budget is a measure.** Budget rows land in a ClickHouse table, are exposed as `ct_reporting.dv_budget`, and a measure such as `budget_picks` is defined on it in the Config UI like any other. A comparison is a metric: `picks_shippers / budget_picks * 100`. `GET /values`, the formula engine, Power BI export and Beacon need no change.
* **D2. Postgres is the master copy.** Budgets are keyed in and uploaded in ct_config and stored in `ct_config.budgets`. ct-api pushes every saved row to ClickHouse. ClickHouse never holds a budget Postgres does not.
* **D3. Budgets are stored at the grain entered and spread to days in the view.** A row is a day, a week or a month. `dv_budget` turns a month row into one row per calendar day of that month with `budget_value / days_in_month`, and a week row into seven rows. A measure on `dv_budget` is therefore daily, and any card window sums correctly, month-to-date included. This is the July spec's prorating rule, done once in SQL instead of in Python.
* **D4. Calendar days, not working days, in phase one.** Spreading by working days needs a per-warehouse working calendar that does not exist. `dv_calendar.is_weekend` is available if Daryl wants a weekend-aware spread later; it is one line in the view.
* **D5. The budget vocabulary is a small table, not free text.** `budget_activities` lists what can be budgeted (`picks`, `pick_units`, `received_pallets`, `received_cases`, `pick_capacity`, `receiving_capacity`) with a unit and the measure id it is meant to be compared with. The UI offers these; it does not accept a new code without a row here.
* **D6. Tenant and company are carried, never stamped.** Every budget row holds `tenant_id` and `company_code`, as the 2026-10-11 design requires of every measure source. A budget is for one warehouse of one company of one tenant; `section_code` is optional.
* **D7. Capacities are budgets.** Picking capacity and receiving capacity (FRD Appendix C, C-001 and C-002) are rows with `activity_code = 'pick_capacity'` / `'receiving_capacity'`. They are usually entered once per month and spread like any budget. No separate capacity table.
* **D8. Parameters are not budgets.** The arrival tolerance for M-069 and similar single values are a different thing and stay out of this design. They go in a `parameters` table in a later change.

## Data model

### Postgres `ct_config.budget_activities`

| Column | Type | Notes |
|---|---|---|
| code | String(40) PK | `picks` |
| display_name | String(100) | Picks (shippers) |
| unit | String(20) | shippers, units, pallets, cases |
| compare_measure_id | String(100), nullable | the actual it is normally compared with, e.g. `picks_shippers`; display only |
| description | Text, nullable | |

Seed: `picks` (shippers, `picks_shippers`), `pick_units` (units, `picks_units`), `received_pallets` (pallets, `received_pallets`), `received_cases` (cases, `received_cases`), `pick_capacity` (shippers, `picks_shippers`), `receiving_capacity` (pallets, `received_pallets`).

### Postgres `ct_config.budgets`

| Column | Type | Notes |
|---|---|---|
| id | String(50) PK | `gen_uuid` |
| tenant_id | Integer, not null | FK tenants |
| company_code | String(10), not null | `cpy_cd` |
| facility_code | String(10), not null | |
| warehouse_code | String(10), not null | |
| section_code | String(10), not null, default `''` | `''` = whole warehouse |
| activity_code | String(40), not null | FK budget_activities.code |
| period_type | String(5), not null | `day`, `week`, `month` |
| period_start | Date, not null | the day; the Monday; the 1st. Checked on save. |
| budget_value | Numeric(18,4), not null | |
| source | String(10), not null, default `manual` | `manual`, `upload` |
| notes | Text, nullable | |
| updated_by | String(100), nullable | |
| created_at / updated_at | timestamptz | TimestampMixin |

Unique `(tenant_id, company_code, facility_code, warehouse_code, section_code, activity_code, period_type, period_start)`. Check `period_type IN ('day','week','month')`. Check that `period_start` is the first day of its period.

Migration `016_budgets.py`, modelled on `014_company_thresholds.py`.

### ClickHouse `ct_plan.budget_values`

```sql
CREATE DATABASE IF NOT EXISTS ct_plan
COMMENT 'Budgets keyed in by the customer. Master copy is ct_config.budgets; written only by ct-api.';

CREATE TABLE IF NOT EXISTS ct_plan.budget_values
(
    tenant_id       UInt16,
    company_code    LowCardinality(String),
    facility_code   LowCardinality(String),
    warehouse_code  LowCardinality(String),
    section_code    LowCardinality(String),
    activity_code   LowCardinality(String),
    period_type     LowCardinality(String),
    period_start    Date,
    budget_value    Decimal(18, 4),
    is_deleted      UInt8 DEFAULT 0,
    updated_at      DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(updated_at, is_deleted)
ORDER BY (tenant_id, company_code, facility_code, warehouse_code, section_code,
          activity_code, period_type, period_start);
```

ReplacingMergeTree on the natural key so a re-push of the same row replaces it, and a delete in Postgres becomes `is_deleted = 1`, as `<t>_current` already does. The table is small (hundreds of rows per warehouse per year); no partitioning.

### ClickHouse `ct_reporting.dv_budget` (step 40)

```sql
-- dv_budget — one row per budget per calendar day. A month row is spread over
-- its days, a week row over seven, a day row stands as it is (D3). Measures on
-- this view are daily. budget_value is additive over every dimension.
CREATE OR REPLACE VIEW ct_reporting.dv_budget
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    b.tenant_id                     AS tenant_id,
    b.company_code                  AS company_code,
    b.facility_code                 AS facility_code,
    b.warehouse_code                AS warehouse_code,
    b.section_code                  AS section_code,
    b.activity_code                 AS activity_code,
    b.period_type                   AS period_type,
    b.period_start                  AS period_start,
    c.calendar_date                 AS budget_date,
    b.budget_value / multiIf(
        b.period_type = 'month', toDayOfMonth(toLastDayOfMonth(b.period_start)),
        b.period_type = 'week',  7,
        1)                          AS budget_value,
    b.budget_value                  AS period_budget_value,
    1                               AS budget_row_count
FROM ct_plan.budget_values AS b FINAL
INNER JOIN ct_reporting.dv_calendar AS c
    ON  c.calendar_date >= b.period_start
    AND c.calendar_date <  multiIf(
        b.period_type = 'month', b.period_start + INTERVAL 1 MONTH,
        b.period_type = 'week',  b.period_start + INTERVAL 7 DAY,
        b.period_start + INTERVAL 1 DAY)
WHERE b.is_deleted = 0;
```

`FINAL` is written here because `budget_values` has no `v_` view; this is the same exception `dv_inventory_position` already makes. `period_budget_value` is for display only and must never be summed; its name says so like the `header_` columns elsewhere.

Grants: `ct_metric_builder` gets `SELECT ON ct_plan.*` (append to `clickhouse/access/ct_metric_builder.sql`). ct-api's write path uses the builder user, which gets `INSERT, ALTER DELETE ON ct_plan.budget_values` and `CREATE TABLE ON ct_plan.*`. No consumer role is granted `ct_plan`; they read `dv_budget`.

## Write path (ct-api)

`ct_api/app/budgets/` with `models/budget.py`, `schemas/budget.py`, `api/routes/budgets.py`, `budgets/sync.py`.

1. Create, update or delete in Postgres inside the request transaction.
2. After commit, `sync.push(rows)` inserts the rows into `ct_plan.budget_values` with `updated_at = now()` and `is_deleted` 0 or 1. Uses `metrics/ch_builder.py`'s client, so it lands on the server the measures are built on (decision D9 of the metric design).
3. If the push fails, the row stays in Postgres with `synced_at = NULL` and the API returns 207 with the error; `POST /api/v1/budgets/resync` pushes every unsynced row. Add `synced_at timestamptz` to `budgets` for this.
4. `sync.ensure()` runs the two `CREATE … IF NOT EXISTS` statements above on ct-api startup and before the first push, so a fresh server gets the table without a manual step.

Endpoints, house pattern:

```
GET/POST          /api/v1/budgets            ?activity_code=&warehouse_code=&period_type=&from=&to=
GET/PUT/DELETE    /api/v1/budgets/{id}
POST              /api/v1/budgets/bulk       upsert list, natural key wins; used by upload
POST              /api/v1/budgets/resync
GET/POST/PUT/DELETE /api/v1/budget-activities
```

## Config UI

New page group `budgets` beside `metrics`:

* **Budgets list**: filter by activity, warehouse, period type, date range; columns warehouse, section, activity, period, value, source, updated by.
* **Budget form**: warehouse (from `dv_warehouse`), section (optional), activity (from `budget_activities`), period type, period start (date picker snapped to Monday / 1st), value, notes.
* **Upload**: a CSV with the `budgets` columns minus id and audit; preview, then `POST /budgets/bulk`. Rows with a bad period start or unknown activity are listed and the upload stops.
* **Activities**: list and edit `budget_activities`.

No Beacon change in this phase. The July spec's chat maintenance is out of scope.

## Using it

After the table and view exist, the measures are made in the Config UI like any other:

| Measure | Source | Aggregate | Value | Time | Detail | Filter | Breakdowns |
|---|---|---|---|---|---|---|---|
| `budget_picks` | dv_budget | SUM | budget_value | budget_date | 1d | `activity_code = 'picks'` | warehouse_code, section_code |
| `budget_received_pallets` | dv_budget | SUM | budget_value | budget_date | 1d | `activity_code = 'received_pallets'` | warehouse_code |
| `pick_capacity` | dv_budget | SUM | budget_value | budget_date | 1d | `activity_code = 'pick_capacity'` | warehouse_code, section_code |

Metrics: `picks_vs_budget_pct = IF(budget_picks > 0, picks_shippers / budget_picks * 100, 0)` (M-049 with capacity, and the budget version Clicks asked for), `received_pallets_vs_budget_pct` (M-035).

A card on `picks_vs_budget_pct` over "Last 30d · daily" sums 30 daily budget slices and 30 days of picks; a bar card grouped by `section_code` works when the budget rows carry sections.

## Plan

1. Migration 016, models, schemas, routes, `sync.py`, grants file. Seed `budget_activities`.
2. `dv_budget` in `reporting_40_curated_views.sql`; smoke test in step 90; README count 20.
3. ct_config pages.
4. Enter one month of budgets for one warehouse, define `budget_picks`, bind `picks_vs_budget_pct` to a card, reconcile against the keyed value.

About three days.

## Open

1. Calendar days or working days for the spread (D4). Default calendar days.
2. Whether week budgets are needed at all, or month and day are enough.
3. Who at Clicks owns the numbers, so `updated_by` means something.
