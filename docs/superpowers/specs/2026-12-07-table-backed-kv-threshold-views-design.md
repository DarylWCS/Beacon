# Spec: Table-backed `kv__thresholds` and `kv__metrics`

**Date:** 2026-12-07 · **Author:** Daryl Fisher
**Source:** the Claude doc <https://claude.ai/artifact/85JeCfrCdSxUVCwxYhXHS2>, copied here as the design of record.
**Plan:** `docs/superpowers/plans/2026-12-07-table-backed-kv-threshold-views.md`

## Summary

`ct_reporting.kv__thresholds` and `ct_reporting.kv__metrics` will read ClickHouse tables instead of holding their rows inside the view definition. ct-api will fill those tables from the Postgres database `ct_config` every time a metric or measure changes.

What stays the same:

- The view names, column names, column types and row contents. Power BI, OData and the DAX export need no change.
- Postgres `ct_config.metrics` is still the master copy. Thresholds are still changed in ct-config.

What this fixes:

- The values can be found in a table. Today they exist only as text inside the view definition.
- The view definitions stop changing on every metric save. The schema check then compares a fixed definition.
- A failed update is recorded and can be retried. Today a failure is only written to the ct-api log.
- Every past set of thresholds is kept, so a past value can be looked up.

Scope: the two views above. `kv__catalog` followed on the same day (plan Phase 7, Open question 1): it reads `ct_plan.measure_catalog` under the same `metric_sync_log`, so all three sets switch over together. `kv__status` stays a view over `kv__catalog`.

## How it works today

Both views are written by `regenerate()` in `ct_api/app/metrics/catalog.py`. It reads every metric and measure from Postgres and runs `CREATE OR REPLACE VIEW ... AS SELECT * FROM VALUES(...)` with the rows typed in as literals.

| View | Rows | Built from |
|---|---|---|
| `kv__thresholds` | One row per metric that has thresholds (`tenant_id` 0, `company_code` `''`), plus one row per company override. 5 rows on 7 Dec 2026. | `metrics.thresholds` and `metrics.company_thresholds`, parsed into operator and number |
| `kv__metrics` | One row per metric: formula, measures, shared breakdowns, unit, red / amber / green as text. | `metrics` plus the breakdowns of each measure in the formula |

`regenerate()` runs after a measure build, a measure delete, a metric save and a full rebuild (`POST /api/v1/accumulators/build`).

Who reads the views:

- Power BI: the status measures in the DAX export look up `kv__thresholds` (`ct_api/app/metrics/dax.py`).
- ct-odata: both views are served under the `odata:measures` scope.
- Schema manager: both are registered as generated support views (`SUPPORT_VIEWS` in `app/schema/registry.py`), built by bootstrap and checked by the smoke test.
- Beacon does not read them. `GET /values` takes thresholds straight from Postgres.

Problems with this:

- No table holds the values in ClickHouse.
- The view definition changes on every save, so its hash in the schema manager has to be re-recorded each time.
- `regenerate()` logs a failure and returns `False`. Nothing records that ClickHouse is behind Postgres, and nothing retries.
- There is no history. A replaced threshold is gone.
- Neither view has a tenant row policy, so every reader sees every tenant's company overrides.

## What changes

Three new tables in the ClickHouse database `ct_plan`, beside `budget_values` and `parameter_values`:

| Table | Holds |
|---|---|
| `ct_plan.metric_thresholds` | The rows `kv__thresholds` shows, one full set per update |
| `ct_plan.metric_definitions` | The rows `kv__metrics` shows, one full set per update |
| `ct_plan.metric_sync_log` | One row per update: its version number, when it ran, and how many rows it wrote |

How an update runs:

1. A metric or measure is saved in ct-config. ct-api commits it to Postgres.
2. ct-api builds the full list of threshold rows and metric rows from Postgres, with the same code as today (`threshold_rows()` and `metric_rows()`).
3. ct-api works out a checksum of those rows. If it equals the checksum of the last update in `metric_sync_log`, nothing is written.
4. Otherwise ct-api takes a new version number and inserts every row into the two tables with that number.
5. ct-api inserts one row into `metric_sync_log` with the same number. This is the last step.
6. The two views show only the rows whose version number is the newest one in `metric_sync_log`.

Why a full set each time, and not row-by-row updates like budgets:

- A reader never sees half an update. Both views switch to the new set at the same moment, when the log row lands.
- A deleted metric or a removed threshold needs no delete marker. It is simply not in the new set.
- Postgres `metrics` needs no new columns.
- The old sets stay in the tables as history. One set is about 55 rows.

Rules:

- The tables are written only by ct-api, signed in as `ct_metric_builder`.
- A row changed by hand in ClickHouse is not shown after the next update, because the next update writes a new set.
- The two views keep their names, columns and `DEFINER = ct_metric_builder SQL SECURITY DEFINER`.

## Table and view definitions

The data columns are the same names and types the views have today. Each table adds `sync_version` as its first column.

### `ct_plan.metric_sync_log`

```sql
CREATE TABLE IF NOT EXISTS ct_plan.metric_sync_log
(
    sync_version    UInt64,
    pushed_at       DateTime64(3, 'UTC'),
    content_hash    String,
    threshold_rows  UInt32,
    metric_rows     UInt32
)
ENGINE = MergeTree
ORDER BY sync_version
COMMENT 'One row per update of metric_thresholds and metric_definitions. The newest sync_version is the set the kv__ views show. Written only by ct-api.'
```

`sync_version` is the update time in milliseconds since 1970, so a later update always has a higher number.

### `ct_plan.metric_thresholds`

```sql
CREATE TABLE IF NOT EXISTS ct_plan.metric_thresholds
(
    sync_version        UInt64,
    metric_id           String,
    tenant_id           UInt16,
    company_code        String,
    warehouse_key       String,
    effective_from      Date,
    red_op              String,
    red_value           Nullable(Float64),
    amber_op            String,
    amber_value         Nullable(Float64),
    green_op            String,
    green_value         Nullable(Float64),
    definition_version  Int64
)
ENGINE = MergeTree
ORDER BY (sync_version, metric_id, tenant_id, company_code, warehouse_key, effective_from)
COMMENT 'Metric thresholds, parsed. Master copy is ct_config.metrics. Written only by ct-api.'
```

(The spec's draft wrote `ct_config.metrics; written only by ct-api`. Houseplant splits a migration on every `;`, including one inside a string, so the comment uses a full stop — `clickhouse/ch/README.md`.)

### `ct_plan.metric_definitions`

```sql
CREATE TABLE IF NOT EXISTS ct_plan.metric_definitions
(
    sync_version        UInt64,
    metric_id           String,
    display_name        String,
    description         String,
    formula             String,
    measures            String,
    breakdowns          String,
    unit                String,
    red                 String,
    amber               String,
    green               String,
    company_overrides   String,
    compare_last_year   UInt8,
    owner               String,
    standard_ref        String,
    definition_version  Int64,
    created_at          Nullable(DateTime),
    updated_at          Nullable(DateTime),
    changed_at          Nullable(DateTime)
)
ENGINE = MergeTree
ORDER BY (sync_version, metric_id)
COMMENT 'Metric definitions, a copy of ct_config.metrics. Written only by ct-api.'
```

### The two views

```sql
CREATE OR REPLACE VIEW ct_reporting.kv__thresholds
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT metric_id, tenant_id, company_code, warehouse_key, effective_from,
       red_op, red_value, amber_op, amber_value, green_op, green_value, definition_version
FROM ct_plan.metric_thresholds
WHERE sync_version = (SELECT max(sync_version) FROM ct_plan.metric_sync_log)
```

```sql
CREATE OR REPLACE VIEW ct_reporting.kv__metrics
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT metric_id, display_name, description, formula, measures, breakdowns, unit,
       red, amber, green, company_overrides, compare_last_year, owner, standard_ref,
       definition_version, created_at, updated_at, changed_at
FROM ct_plan.metric_definitions
WHERE sync_version = (SELECT max(sync_version) FROM ct_plan.metric_sync_log)
```

Before the first update the log is empty, `max` returns 0, and both views return no rows.

### Tenant row policy

`metric_thresholds` has a `tenant_id` column and sits in `ct_plan`, so the nightly schema check (`tenant_table_without_policy`) requires a `tenant_scope` row policy on it.

The standard policy would hide the default rows, because they carry `tenant_id` 0. This table needs a variant:

- A reader sees rows with `tenant_id = 0` (the metric's default thresholds).
- A reader sees company override rows for their own tenant only.
- Service users see every row, as on other tables.

This is a change for readers. Today every reader sees every tenant's company overrides.

`metric_definitions` and `metric_sync_log` have no `tenant_id` and need no policy.

### History query

Thresholds as they stood at each update:

```sql
SELECT l.pushed_at, t.metric_id, t.company_code, t.red_op, t.red_value, t.amber_op, t.amber_value, t.green_op, t.green_value
FROM ct_plan.metric_thresholds AS t
INNER JOIN ct_plan.metric_sync_log AS l ON l.sync_version = t.sync_version
WHERE t.metric_id = 'scratch_pct'
ORDER BY l.pushed_at DESC
```

## Updates from Postgres

### When ct-api updates the tables

| Trigger | Today | After this change |
|---|---|---|
| Metric saved or deleted | Views rewritten | Tables updated |
| Measure built or deleted | Views rewritten | Tables updated if the rows changed (a measure change can alter a metric's breakdowns) |
| `POST /api/v1/accumulators/build` | Views rewritten | Tables updated if the rows changed |
| ct-api startup | Nothing | Tables and views created if missing, then tables updated if the rows changed |
| `POST /api/v1/metrics/resync` (new) | Not available | Tables updated now; the reply says whether anything was written |

The startup update also catches a change made straight in Postgres while ct-api was down.

### Order of writes in one update

1. Insert the threshold rows into `ct_plan.metric_thresholds`.
2. Insert the metric rows into `ct_plan.metric_definitions`.
3. Insert one row into `ct_plan.metric_sync_log`.

If step 1 or 2 fails, no log row is written. The views keep showing the last complete set. The rows left behind by the failed update are never shown.

### Checksum

`content_hash` is a SHA-256 of the threshold rows and metric rows, in the order they are inserted. ct-api reads the newest `content_hash` from `metric_sync_log` before writing. If it matches, the update is skipped. A measure build that changes no metric therefore writes nothing.

The checksum is read from the ClickHouse server being written to. A new or restored server has an empty log and gets a full set on the first update.

### Failed updates

- The save in ct-config still succeeds. Postgres is the master copy.
- ct-api records the failure: the time and the error text, kept in `ct_config` as an app setting.
- ct-api raises the Beacon alert `metric-sync`. The alert clears on the next successful update.
- The next trigger in the table above retries. `POST /api/v1/metrics/resync` retries on demand.

### Nightly check

ct-api compares the rows it would write with the newest set in ClickHouse, at the same time as the schema check (`CT_SCHEMA_CHECK_AT`, 02:45). A difference raises the same `metric-sync` alert. This catches a table changed or emptied by hand.

### Which server

The update goes to the designated event ClickHouse connection, the same server the measure builder writes to. This is unchanged.

## Code changes in control-tower-poc

| File | Change |
|---|---|
| `ct_api/app/metrics/support_ddl.py` (new) | The three table definitions, the column lists for inserts, the two view definitions and `ensure_statements()`. Same layout as `app/budgets/ddl.py`. |
| `ct_api/app/metrics/support_sync.py` (new) | `ensure()`, `push()` (checksum, three inserts in order), `resync()` and the nightly compare. Same layout as `app/parameters/sync.py`. |
| `ct_api/app/metrics/catalog.py` | `build_thresholds_sql()`, `build_metrics_sql()` and (Phase 7) `build_catalog_sql()` return the fixed view definitions. `regenerate()` calls `support_sync.push()` in place of rewriting them. `threshold_rows()`, `metric_rows()` and `catalog_rows()` are not changed. `lit()` and `_values_view()` are deleted in Phase 7. `kv__status` is not changed. |
| `ct_api/app/metrics/ddl.py` | `build_tenant_policy_ddl()` writes the `OR tenant_id = 0` variant for `metric_thresholds` only. |
| `ct_api/app/api/routes/metrics.py` | New route `POST /api/v1/metrics/resync`. |
| `ct_api/app/main.py` | Startup calls `ensure()` then `push()`. The nightly job calls the compare. |
| `ct_api/app/schema/registry.py` | The three tables are hand objects (see R-A1); the untenanted exclusion is lifted out of `SERVICE_TABLES`. |
| `ct_api/app/schema/bootstrap.py` | A new server gets the three tables before the two views, then one update. |
| `ct_api/app/schema/smoke.py` | Checks that each view returns the row count in the newest `metric_sync_log` row. |
| `clickhouse/schema/invariants.sql` | New invariant `metric_sync_orphan_view`: a `kv__thresholds` or `kv__metrics` definition that still contains `VALUES`. |
| `scripts/clickhouse/reporting/reporting_60_metrics.py` | Its check accepts the new view definitions. |
| `docs/` and `CLAUDE.md` | The "Measure views (`kv_`)" note says the two views read `ct_plan` tables. |

No change is needed in:

- ct-odata: the view names, columns and keys in `ct_odata/catalog.py` stay as they are.
- `ct_api/app/metrics/dax.py`: the DAX reads the same view and columns.
- ct-config (the UI): thresholds are edited on the same page.
- Postgres: no new table or column, so no Alembic migration. The failure record uses the existing app settings.
- ClickHouse grants: `ct_metric_builder` already has `CREATE TABLE`, `INSERT`, `SELECT ON ct_plan.*`. Readers are granted the views, not the tables.

## Rollout

Run on the development container first, then on ClickHouse Cloud.

1. Save the current rows for comparison. Run both and keep the results:

   ```sql
   SELECT * FROM ct_reporting.kv__thresholds ORDER BY metric_id, tenant_id, company_code
   ```
   ```sql
   SELECT * FROM ct_reporting.kv__metrics ORDER BY metric_id
   ```

2. Deploy the new ct-api: `docker compose up -d --build ct-api`
3. At startup ct-api creates the three tables and the row policy, writes the first set, and replaces the two views. Check the log row:

   ```sql
   SELECT sync_version, pushed_at, threshold_rows, metric_rows FROM ct_plan.metric_sync_log ORDER BY sync_version DESC LIMIT 5
   ```

4. Run the two queries from step 1 again. The rows must be identical.
5. Check the views no longer hold the values:

   ```sql
   SELECT name, position(create_table_query, 'VALUES') > 0 AS still_values FROM system.tables WHERE database = 'ct_reporting' AND name IN ('kv__thresholds', 'kv__metrics')
   ```

   `still_values` must be 0 on both rows.
6. In ct-config, open Schema and press Check now. The three tables and two views must show no drift and no missing policy.
7. Change one threshold in ct-config, save, and check that `kv__thresholds` shows the new value and `metric_sync_log` has one more row. Change it back.
8. Refresh one Power BI report that uses a status measure. The colours must be the same as before.

### Rollback

1. Deploy the previous ct-api image.
2. Run `POST /api/v1/accumulators/build`. The old code rewrites both views with the values inside them.
3. Drop the three tables as a ClickHouse admin (`ct_metric_builder` has no DROP right on `ct_plan`):

   ```sql
   DROP TABLE IF EXISTS ct_plan.metric_thresholds
   ```
   ```sql
   DROP TABLE IF EXISTS ct_plan.metric_definitions
   ```
   ```sql
   DROP TABLE IF EXISTS ct_plan.metric_sync_log
   ```

No data is lost by a rollback. Postgres holds the master copy throughout.

## Tests

Unit tests in `ct_api/tests/` (extend `test_metric_catalog.py`, `test_metric_thresholds.py` and `test_company_thresholds.py`):

| Case | Expected |
|---|---|
| First update on empty tables | Rows in both tables, one log row, the views return those rows |
| Update with no change in Postgres | Nothing written; resync replies that nothing changed |
| Threshold changed | New set written; the view shows the new value; the old set is still in the table |
| Threshold removed from a metric | The metric has no row in `kv__thresholds`; it is still in `kv__metrics` |
| Metric deleted | The metric is in neither view |
| Company override added | One more row in `kv__thresholds` with that tenant and company |
| Every metric has no thresholds | `kv__thresholds` returns no rows; `kv__metrics` returns every metric |
| Insert into `metric_definitions` fails | No log row; the views show the previous set; the failure is recorded; the alert is raised |
| Next update after a failure | Succeeds; the alert clears |
| Threshold text that does not parse | That row is left out and a warning is logged, as today |
| Reader registered to tenant 1 | Sees `tenant_id` 0 rows and tenant 1 overrides; sees no other tenant's overrides |
| Reader not registered to a tenant | Sees `tenant_id` 0 rows only |

Existing checks that must still pass:

- `ct_odata/tests/test_catalog.py` and `test_edm.py`: the OData entity types of both views are unchanged.
- Reporting step 90 smoke tests and the schema manager smoke test.
- The nightly schema check, with the new tables registered and the row policy in place.
- Bootstrap of an empty server ends with the table-backed views returning rows.

## Open questions

| # | Question | Answer |
|---|---|---|
| 1 | Should `kv__catalog` (one row per measure) move to a table in the same change? | ~~Not in this change.~~ **Done on 7 Dec 2026, right after** (plan Phase 7): `ct_plan.measure_catalog`, written in the same update as the other two and under the same `metric_sync_log` row, so a reader can never see a measure's catalogue row without its metric row. `metric_sync_log` gained `catalog_rows`. No `VALUES`-backed view is left. |
| 2 | Full set per update, or one row per metric updated in place like budgets? | Full set. In-place rows need new columns and delete markers on Postgres `metrics`, and readers could see half an update. |
| 3 | Keep every past set, or remove old ones? | Keep every set. One set is about 55 rows. Removing old sets needs a DELETE right that `ct_metric_builder` does not have on `ct_plan`. |
| 4 | Should a reader stop seeing other tenants' company overrides? | Yes. The row policy in this spec does that. Today there is one tenant, so no reader loses rows they use. |
| 5 | Table names: `metric_thresholds`, `metric_definitions`, `metric_sync_log` in `ct_plan`? | As listed. `ct_plan` already holds the other tables ct-api keeps in step with Postgres. |
| 6 | Is a Jira ticket needed for this change? | Not raised. |

## Review — where the spec and the code disagreed

Found while planning on 2026-12-07 and carried into the build. The amendments are listed in full in the plan; the substantive ones:

- **R-A1** `ct_plan` tables are **hand objects** (one file under `clickhouse/schema/ct_plan/table/`), not `SERVICE_TABLES` entries. `SERVICE_TABLES` is for tables another service owns the DDL of.
- **R-A2** `registry.tenant_policies()` wants a policy on every table in a scoped database unless it is in `_UNTENANTED`, which was derived from `SERVICE_TABLES`. `metric_definitions` and `metric_sync_log` carry no `tenant_id`, so the exclusion is lifted into its own constant, `UNTENANTED_TABLES`.
- **R-A3** The `OR tenant_id = 0` variant lives **inside** `build_tenant_policy_ddl()`, keyed on a module constant, not in an option its callers pass: five callers build the DDL from a table list they discover from ClickHouse and none could know to pass it.
- **R-A4** Five call sites reach `regenerate()`, not two (`app/metrics/builder.py` has three, which is the path a metric save takes). `push()` goes inside `regenerate()`, so no call site changes.
- **R-A5** Before the first push the views return no rows, and the smoke test asserts rows: the views depend on the three tables, and bootstrap pushes once before the smoke step.
- **R-A6** `sync_version` is `max(now_ms, last + 1)`, so two pushes in one millisecond or a clock step cannot hide a set.
