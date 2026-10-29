# Metric Definitions in ClickHouse — one definition for Beacon and Power BI — Design

**Status:** Draft — decisions D1–D7 settled 3 Oct 2026; build from the implementation plan docs/superpowers/plans/2026-10-02-metric-definitions.md
**Date:** 2026-09-30
**Owner:** Daryl
**Related:**
- `2026-09-13-measures-and-lifecycles-in-clickhouse-design.md` — the measure and metric model this extends
- `2026-06-28-metrics-serving-layer-design.md` — the `GET /values` path
- `2026-09-14-sql-backed-chart-cards-design.md` — query cards, which stay for one-off tables
- `2026-07-16-ct-query-api-design.md` — the API-key read path for BI tools
- `scripts/clickhouse/reporting/` — the `ct_reporting` build (steps 00–95)
- *ClickHouse Database Architecture v1.0* (15 Sep 2026) and *View Layer Specification v0.1*
- `Control Tower/CT_Metrics_Consolidated_v1.xlsx` — the 78 customer metrics (M-001 to M-078)

## 1. Goal

Define each measure once, in the Config UI.
On save, turn it into a ClickHouse view in `ct_reporting`.
Beacon cards and Power BI both read that view.

Three results:

1. **Simple to configure.** A measure is a form: source, aggregate, column, date column, filter, breakdowns. No SQL.
2. **Fast.** Every query reads a view that is already grouped by time bucket. A slow measure can be switched to a pre-aggregated table with one tick box. Consumers do not change.
3. **Same number everywhere.** Beacon and Power BI read the same view. Metric formulas are written once and also exported as Power BI (DAX) measures.

## 2. Non-goals

- A general metrics server or an off-the-shelf metrics layer (Cube and similar). See Section 12.
- Changing `ct_master`, the replica writer, or steps 00–50 of the reporting build.
- Replacing query cards. They stay for one-off tables. Charts and KPI tiles move to metrics.
- Fixed per-warehouse values such as capacity (M-035, M-049). Covered by the targets and budgets spec, not here.
- Metrics from sources not yet in ClickHouse (FarEye, MMS, SAP).

## 3. Words used in this document

| Word | Meaning |
|---|---|
| **Measure** | One number from one source. An aggregate of one column, with a filter. Stored today in the `accumulators` table. |
| **Metric** | What a user sees on a card. A formula over one or more measures, with a unit and thresholds. Stored in the `metrics` table. |
| **Measure view** | The ClickHouse view built from a measure: `ct_reporting.kv_<measure_id>`. |
| **Detail level** | The time bucket a measure view is grouped by: 1 minute, 15 minutes, hour or day. |
| **Breakdown** | A column a measure can be split by, such as `warehouse_code`. |

## 4. What exists today (checked 30 Sep 2026)

- **Measures** (`ct_api/app/models/accumulator.py`): `id`, `display_name`, `type`, `event_sources`, `filter`, `group_by`, `preaggregate`. `preaggregate` exists but nothing uses it.
- **Metrics** (`ct_api/app/models/metric.py`): `id`, `display_name`, `description`, `formula`, `unit`, `thresholds`, `tags`, `benchmarks`.
- **`GET /values`** (`ct_api/app/metrics/service.py`, `sql.py`) builds SQL at request time. It only reads `ct_events.<type>_raw FINAL`. It applies the formula in Python (`formula.py`).
- **Replica data does not reach metrics.** The 14 `dv_` views and the `rv_`/`rh_` views in `ct_reporting` reach cards only through `query_binding` (hand-written SQL per card).
- **Power BI** has the `ct_powerbi_reader` role with `SELECT ON ct_reporting.*` (step 50). It never sees a metric formula.
- **The `dv_` views are already built for this.** View Layer Spec 7.2: one grain per view, every numeric column additive, flags as 0/1, ratios re-derived from components. Every measure in this design is a sum, count or distinct count of a `dv_` column.
- **`RATE`** is listed as a measure type but `sql.py` has no aggregate for it. The AI tool already rejects it.

## 5. Architecture

```
                 Config UI  (measure form, metric form)
                        │ save
                        ▼
                 ct_api ── validate ── generate SQL ── CREATE OR REPLACE VIEW
                        │                                   │
                  Postgres ct_config                        ▼
                  accumulators, metrics         ClickHouse ct_reporting.kv_<measure>
                                                  reads  dv_<view> / rv_<view>
                                                     or  ct_events.<type>_raw FINAL
                                                     or  ct_metric.agg_<measure>  (pre-aggregated)
                                                            │
                          ┌─────────────────────────────────┼──────────────────────────┐
                          ▼                                 ▼                          ▼
                 Beacon  GET /values             Power BI  (ClickHouse connector)    ct-query
                 sum over kv_ + formula          kv_ tables + DAX measures file      (later)
```

One definition. One view per measure. Every consumer reads the view.

## 6. Design decisions

### 6.1 One view per measure, not per metric

A metric can divide two measures from different sources. Example: tasks completed (from `dv_task`) per labour hour (from `dv_labour_session`). One view per metric would have to join the two at a fixed level. That breaks distinct counts and snapshots, and Power BI could not reuse the parts.

So each **measure** gets a view. The **metric** formula combines measures at the end:

- Beacon: `formula.py`, as today.
- Power BI: a DAX measure generated from the same formula (Section 8).

### 6.2 What a measure definition holds

Add these columns to `accumulators`. Existing columns keep their meaning.

| Column | Type | Meaning |
|---|---|---|
| `source_kind` | `event` \| `view` | `event` = today's behaviour. `view` = a `ct_reporting` view. |
| `source_view` | string | Name of a `dv_` or `rv_` view, when `source_kind = view`. |
| `value_column` | string | Column to aggregate, when `source_kind = view`. Not used for COUNT. |
| `time_column` | string | Date or DateTime column that places a row in time. `timestamp` for events. |
| `detail_level` | `1m` \| `15m` \| `1h` \| `1d` | Time bucket of the view. Default `1h`. A Date column forces `1d`. `1m` is allowed for event sources only. |
| `is_snapshot` | bool | The source holds a position on a date (stock, slots with stock). Over time, take the last date, not the sum. |
| `build_status` | `draft` \| `live` \| `error` | Result of the last build. |
| `build_error` | text | ClickHouse error text when `build_status = error`. |
| `built_at` | timestamp | Last successful build. |

`group_by` stays. Each entry is now `{"field": "<source column>", "as": "<conformed name>"}`. `as` is optional. It lets event fields such as `whse` appear as `warehouse_code`, the name every `dv_` view uses. A plain string entry is read as `{"field": s}`.

`filter` stays. It is validated by `predicate.py` as today. Today identifiers are checked against the fields shared by the measure's event types. For a view source they are checked against the view's columns, read from `system.columns`. The compiled filter moves into the view's `WHERE`, so it is no longer added at query time.

`RATE` is removed from the type list. A rate is a metric formula over two measures.

Migration: every existing measure gets `source_kind = 'event'`, `time_column = 'timestamp'`, `detail_level = '1h'`, `build_status = 'draft'`. It is then built once.

### 6.3 What the measure view looks like

Every measure view has the same shape:

- `bucket` — `DateTime`, start of the time bucket.
- `bucket_date` — `Date`, for joining `dv_calendar` in Power BI.
- One column per breakdown, under its conformed name.
- `warehouse_key` — added when the source has `company_code`, `facility_code` and `warehouse_code`. Value: `concat(company_code, '|', facility_code, '|', warehouse_code)`. Power BI relationships need one column.
- Value columns, by type:

| Type | Columns in the view | How Beacon totals them | Power BI base measure |
|---|---|---|---|
| COUNT | `n` = `count()` | `sum(n)` | `SUM(kv_x[n])` |
| SUM | `total` = `sum(col)`, `n` | `sum(total)` | `SUM(kv_x[total])` |
| AVG | `total`, `n` | `sum(total) / sum(n)` | `DIVIDE(SUM(kv_x[total]), SUM(kv_x[n]))` |
| MIN | `lo` = `min(col)` | `min(lo)` | `MIN(kv_x[lo])` |
| MAX | `hi` = `max(col)` | `max(hi)` | `MAX(kv_x[hi])` |
| DISTINCT | `distinct_key` = the column, `n` | `uniqExact(distinct_key)` | `DISTINCTCOUNT(kv_x[distinct_key])` |
| LAST | `last_value` = `argMax(col, time)`, `last_at` = `max(time)` | `argMax(last_value, last_at)` | generated `CALCULATE` on the latest `last_at` |

Rules:

1. **Never store a percentage or an average.** Store the parts. Averaging a daily percentage gives the wrong weekly figure.
2. **Distinct counts keep the key.** The DISTINCT view is grouped by bucket, breakdowns and `distinct_key`. Counting distinct keys over any set of rows is then correct. The view is still far smaller than the source.
3. **Snapshots take the last date.** For `is_snapshot = true`, Beacon and Power BI sum over breakdowns but take only the latest `bucket_date` in the period.
4. **Rows with no date are left out.** The generator always adds `<time_column> IS NOT NULL`. For a replica-view column it also adds `<time_column> > toDate('1980-01-01')` (a DateTime column: `> toDateTime('1980-01-01 23:59:59')`), because CSnx writes 1980-01-01 for "no date" and unset dates import as 1970-01-01, and `< toDate('2149-06-06')` for DB2 sentinels clamped on load. In the examples below this is the first `WHERE` line.

Example — SUM, one source (the numerator of M-073 Fill Rate by Qty):

```sql
CREATE OR REPLACE VIEW ct_reporting.kv_shipped_qty
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    toDateTime(header_ship_date)                               AS bucket,
    header_ship_date                                           AS bucket_date,
    company_code, facility_code, warehouse_code, customer_code,
    concat(company_code, '|', facility_code, '|', warehouse_code) AS warehouse_key,
    sum(shipped_qty)                                           AS total,
    count()                                                    AS n
FROM ct_reporting.dv_shipment_line
WHERE header_ship_date > toDate('1980-01-01')
GROUP BY bucket, bucket_date, company_code, facility_code, warehouse_code, customer_code;
```

Example — DISTINCT (orders shipped):

```sql
CREATE OR REPLACE VIEW ct_reporting.kv_orders_shipped
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    toDateTime(header_ship_date)                               AS bucket,
    header_ship_date                                           AS bucket_date,
    company_code, facility_code, warehouse_code,
    concat(company_code, '|', facility_code, '|', warehouse_code) AS warehouse_key,
    order_number                                               AS distinct_key,
    count()                                                    AS n
FROM ct_reporting.dv_shipment_line
WHERE header_ship_date > toDate('1980-01-01')
  AND (shipped_qty > 0)                                        -- the measure's filter
GROUP BY bucket, bucket_date, company_code, facility_code, warehouse_code, distinct_key;
```

Example — event source (today's `pick_qty`):

```sql
CREATE OR REPLACE VIEW ct_reporting.kv_pick_qty
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    toStartOfHour(toTimeZone(timestamp, 'Africa/Johannesburg')) AS bucket,   -- see 6.8
    toDate(bucket)             AS bucket_date,
    warehouse                  AS warehouse_code,
    section, assignment,
    sum(pick_qty)              AS total,
    count()                    AS n
FROM ct_events.perform_a_pick_raw FINAL
GROUP BY bucket, bucket_date, warehouse_code, section, assignment;
```

A measure with several event sources becomes a `UNION ALL` inside the view, as `sql.py` does today.

### 6.4 Views are built when a measure is saved

On save, `ct_api` does this, in order:

1. Validate the form. Source exists. Columns exist and have the right type. Filter passes `predicate.py`.
2. Generate the `SELECT`.
3. Run the `SELECT` with `LIMIT 0`. If ClickHouse rejects it, save with `build_status = error` and the message. **The old view is left in place.**
4. Run `CREATE OR REPLACE VIEW ct_reporting.kv_<id> …`.
5. Save `build_status = live` and `built_at`.

The SQL generator is one module, `ct_api/app/metrics/ddl.py`. It is used by the save path and by a new build step:

- **`scripts/clickhouse/reporting/reporting_60_metrics.py`** reads every measure from `GET /api/v1/accumulators` and recreates every `kv_` view. Run it after step 50 and before step 90. This matters because step 00 can drop `ct_reporting`, and every `kv_` view goes with it.
- **Step 90 gains two checks:** every `live` measure has an `kv_` view, and every `kv_` view has a measure. The second catches orphans.

Other rules:

- **The measure `id` never changes.** Power BI reports bind to the view name. The display name can change freely.
- **Delete** drops the view. It is refused while a metric uses the measure. The UI warns that Power BI reports may use it.
- **ClickHouse user:** `ct_api` builds views as a new user `ct_metric_builder`. It gets `CREATE VIEW` and `DROP VIEW` on `ct_reporting`, and `SELECT` on `ct_reporting`, `ct_events` and `ct_metric`. Nothing on `ct_master`. It is the definer of every `kv_` view.

### 6.5 Beacon reads the views

`sql.py` stops building SQL over `_raw` tables. It reads `ct_reporting.kv_<id>` instead:

```sql
-- total
SELECT sum(total) AS v FROM ct_reporting.kv_shipped_qty
WHERE bucket >= {start:DateTime} AND bucket < {end:DateTime};

-- series
SELECT toStartOfInterval(bucket, INTERVAL {n} SECOND) AS b, sum(total) AS v
FROM ct_reporting.kv_shipped_qty
WHERE bucket >= {start:DateTime} AND bucket < {end:DateTime}
GROUP BY b ORDER BY b WITH FILL …;

-- grouped
SELECT warehouse_code AS g, sum(total) AS v FROM ct_reporting.kv_shipped_qty
WHERE bucket >= {start:DateTime} AND bucket < {end:DateTime}
GROUP BY g ORDER BY v DESC;
```

- The value expression comes from the table in 6.3.
- A card's bucket must be a whole multiple of the measure's detail level. Otherwise `/values` returns 422 with the reason.
- Windows are rounded to whole buckets. "Last 24 hours" on an hour measure covers 24 whole hours.
- A metric can be broken down only by breakdowns that **all** its measures share. The metric form lists them.
- `/values` reads through the query connection (`get_ch_query`). Grant that ClickHouse user the `ct_app_reader` role so it can read `ct_reporting`.
- `formula.py` is unchanged.
- Card bindings are unchanged. `metric_binding` still names a metric id.

### 6.6 Pre-aggregation: a tick box, not a rewrite

A plain view is a saved query. It does the work each time it is read. Most measures will be fast enough this way.

When a measure is slow, tick **Pre-aggregate**. The generator then:

1. Creates `ct_metric.agg_<id>`, an `AggregatingMergeTree` with the same columns as the view.
2. Creates a refreshable materialized view `ct_metric.agg_<id>_mv`. It reads the same `SELECT` and refreshes every 15 minutes (a per-measure setting).
3. Recreates `ct_reporting.kv_<id>` as a plain `SELECT` over `ct_metric.agg_<id>`.

Beacon and Power BI see the same view name and the same columns. Nothing changes for them.

Rules carried from the 13 Sep measures design:

- Refreshable views only. Never an insert-triggered materialized view. Insert-triggered views fire before `ReplacingMergeTree` removes duplicates, so redelivered rows would be counted twice.
- Sources are read through `FINAL`. The `dv_`/`rv_` views already read `ct_master.v_<t>`, which applies it.

`ct_metric` is a new database. It is not granted to any consumer. Consumers only read `ct_reporting`, as Architecture v1.0 requires.

When to tick it: when a card's default window takes longer than 2 seconds at the 95th percentile. Measure it from `system.query_log` by view name (decision D4).

### 6.7 Tenancy

- A `kv_` view reads `dv_`, `rv_` or event views only. It adds no tenant logic of its own. It inherits the tenant filtering of the views it reads.
- **Pre-aggregated tables are the exception.** They store rows for every tenant, so they need a `tenant_id` column. The `dv_` views do not expose `tenant_id`. This must be settled before the first pre-aggregated measure (decision D5). It is not needed for the pilot.

### 6.8 Time zone

`dv_` date and time columns are CSnx local time (South Africa, UTC+2). Event `timestamp` is `DateTime64(3)` in UTC. If both are bucketed as stored, a day on an event measure and a day on a replica measure are two hours apart.

Rule: bucket every measure in the tenant's local time zone. Event sources use `toTimeZone(timestamp, 'Africa/Johannesburg')` before bucketing. The zone is a tenant setting (decision D7).

## 7. The Config UI

### 7.1 Measure form

| Field | Control | Notes |
|---|---|---|
| Name | text | Display name. |
| Id | text, fixed after first save | Becomes the view name `kv_<id>`. |
| Source | drop-down | `dv_` and `rv_` views, then event types. Read from `system.columns`. `kv_` views are not listed. |
| Aggregate | drop-down | Count, Sum, Average, Minimum, Maximum, Distinct count, Last value. |
| Column | drop-down | Numeric columns only for Sum, Average, Minimum, Maximum. Hidden for Count. |
| Date column | drop-down | Date and DateTime columns only. |
| Detail level | drop-down | 1 minute (events only), 15 minutes, hour, day. |
| Filter | text | Validated on save. Error shown under the field. |
| Breakdowns | multi-select | Columns of the source. Optional "show as" name. |
| Snapshot | tick box | For stock-type sources. |
| Pre-aggregate | tick box | See 6.6. |

Buttons:

- **Preview** shows the last 7 days total, the first 20 rows of the view, and the generated SQL.
- **Save** builds the view. The status chip shows Live, Error (with the message) or Draft.

### 7.2 Metric form

The form stays as it is. Add three things:

- The list of breakdowns the metric allows (shared by all its measures).
- A **Show last year** tick box. `/values` gains `compare=last_year`, and the DAX export adds `<metric> LY` and `<metric> YoY %`. This covers M-033, M-038, M-046, M-048, M-051 and M-052 without a new formula syntax.
- A read-only box showing the generated DAX.

## 8. Power BI

### 8.1 Tables

- Connect with the official ClickHouse connector for Power BI, as a named user with `ct_powerbi_reader`.
- Load the `kv_` views, `dv_calendar`, and the dimension views.
- Use Import for daily and weekly reports. Use DirectQuery for intraday pages.
- Relationships:
  - `kv_*[bucket_date]` → `dv_calendar[calendar_date]`. Mark `dv_calendar` as the date table.
  - `kv_*[warehouse_key]` → a warehouse dimension.
- **New view needed:** `ct_reporting.dv_warehouse`, one row per company, facility and warehouse, with `warehouse_key`. Add it to step 40. Without a shared warehouse table, Power BI cannot slice two measures from different sources by the same warehouse.

### 8.2 Measures

The generator writes one DAX file: `GET /api/v1/metrics/export/powerbi.dax`.

- One base measure per measure, from the table in 6.3.
- One measure per metric. The formula is translated from the `formula.py` syntax tree:

| formula.py | DAX |
|---|---|
| measure id | `[<measure display name>]` |
| `a / b` | `DIVIDE(a, b)` |
| `+ - *` | same |
| `IF(c, a, b)` | `IF(c, a, b)` |
| `MIN(a, b)`, `MAX(a, b)` | `MIN(a, b)`, `MAX(a, b)` |
| `ABS(x)` | `ABS(x)` |
| `CLAMP(x, lo, hi)` | `MIN(MAX(x, lo), hi)` |

- Snapshot measures:

```dax
Pick Slots With Stock =
VAR d = MAX ( kv_pick_slots_with_stock[bucket_date] )
RETURN CALCULATE ( SUM ( kv_pick_slots_with_stock[total] ), kv_pick_slots_with_stock[bucket_date] = d )
```

- **Show last year** adds:

```dax
<Metric> LY    = CALCULATE ( [<Metric>], SAMEPERIODLASTYEAR ( dv_calendar[calendar_date] ) )
<Metric> YoY % = DIVIDE ( [<Metric>] - [<Metric> LY], [<Metric> LY] )
```

First delivery is the DAX file. Paste it into a model, or load it with Tabular Editor. A full Power BI project template is a later step (decision D6).

### 8.3 ct-query

`ct-query` can list `kv_` views as Tier 1 datasets later. That is for API-key clients such as anyLogistix. It is not needed for Power BI.

## 9. Pilot

Four measures and four metrics. Each one proves a different path.

| Metric | Measures | Proves |
|---|---|---|
| **M-073 Fill Rate by Qty** = `shipped_qty / order_qty` | `shipped_qty` (SUM `dv_shipment_line.shipped_qty`), `order_qty` (SUM `dv_shipment_line.order_qty`), date `header_ship_date` | A ratio from one source |
| **Tasks completed per labour hour** (stand-in for M-074) = `tasks_completed / (labour_minutes / 60)` | `tasks_completed` (SUM `dv_task.is_complete`, date `completed_ts`), `labour_minutes` (SUM `dv_labour_session.paid_minutes`, date `started_ts`) | A ratio from two sources, the shared warehouse table, and breakdowns shared by both |
| **Orders shipped** | `orders_shipped` (DISTINCT `dv_shipment_line.order_number`) | Distinct count at any roll-up |
| **Pick quantity** (existing) | `pick_qty` (event source) | The event path still works after migration |

The pick task type codes for M-074 proper are not yet confirmed (`dv_task` header note). The pilot uses all completed tasks.

Done when:

1. All four views build from the Config UI with no hand-written SQL.
2. Each Beacon card shows the same figure as a direct query on the `dv_` view, for the same 30 days.
3. A Power BI report on the same four metrics shows the same figures as Beacon, by warehouse and by week.
4. Dropping and rebuilding `ct_reporting` (steps 00–90) brings all four views back.

## 10. Build plan

| Phase | Work | Where |
|---|---|---|
| 0 | Settle decisions D1–D7 | this document |
| 1 | New columns, added the way `preaggregate` was (startup `ALTER TABLE … ADD COLUMN IF NOT EXISTS` in `main.py`). `ddl.py`. Save path with test-then-replace. `ct_metric_builder` user. | `ct_api`, `clickhouse/users.d` |
| 2 | `sql.py` reads `kv_` views. Migrate existing measures. Grain check (422). | `ct_api/app/metrics` |
| 3 | Measure form, Preview, status chip. Metric form additions. | `ct_config` |
| 4 | `dv_warehouse` in step 40. `reporting_60_metrics.py`. Step 90 checks. | `scripts/clickhouse/reporting` |
| 5 | DAX export endpoint. Power BI pilot report. | `ct_api`, Power BI |
| 6 | Pilot and reconciliation (Section 9) | — |
| 7 | Pre-aggregation (6.6), only when a card is slow. Needs D5 first. | `ct_api`, `ct_metric` |

### Tests

- `ct_api/tests/test_metric_ddl.py` — expected SQL for every aggregate type, event and view sources, breakdown aliases, `warehouse_key`, Date columns forcing `1d`.
- `ct_api/tests/test_metric_dax.py` — every formula node, `DIVIDE` for every division, snapshot and last-year measures.
- `ct_api/tests/test_values.py` — reads `kv_`, 422 on a bucket finer than the detail level, breakdown not shared by all measures refused.
- Save path — a bad column leaves the old view in place and sets `build_status = error`.
- Reconciliation, in step 90 — for every live SUM or COUNT measure, `sum(total)` or `sum(n)` from the `kv_` view equals the same aggregate run directly on the source for the last 30 days.

## 11. Decisions for the owner

1. **D1 — View prefix.** `kv_` (KPI view), decided 3 Oct 2026. `rm_` read too close to `rv_` and `rh_`, and `mv_` would be confused with materialized views, which already end in `_mv`. Support views use `kv__`. Each `kv_` view holds one measure; the KPI is the metric formula over them.
2. **D2 — Default detail level.** Hour (default). 1 minute allowed for event sources only.
3. **D3 — When views are built.** On save in the Config UI, with step 60 for rebuilds (default). The other option is step 60 only, run by hand.
4. **D4 — When to pre-aggregate.** When a card's default window takes over 2 seconds at the 95th percentile (default).
5. **D5 — Tenant id in pre-aggregated tables.** Either add internal views that keep `tenant_id`, or build pre-aggregated tables straight from `ct_master.v_<t>`. Must be decided before phase 7.
6. **D6 — Power BI delivery.** DAX file first (default), full Power BI project template later.
7. **D7 — Time zone.** Bucket in the tenant's local zone, `Africa/Johannesburg` for Clicks (default).

## 12. Alternatives considered

- **Metric logic in the UI only.** Quickest. Rejected: Power BI would compute its own numbers and they would drift from Beacon.
- **Hand-written ClickHouse views only.** Fast and Power BI can read them. Rejected: every new measure needs a SQL change and a release.
- **An off-the-shelf metrics layer (Cube and similar).** Rejected for now. It adds a service and a second definition format, and Power BI support varies. Revisit if many BI tools need the same metrics.
- **One view per metric.** Rejected. See 6.1.
- **Insert-triggered materialized views.** Rejected. They double-count redelivered rows (6.6).
- **Store ratios and averages in the view.** Rejected. They cannot be added up across days or warehouses (6.3, rule 1).
