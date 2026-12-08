# Change: make the `bucket_date` filter use the sort order in `kv_` views

*8 December 2026 — Daryl Fisher. Copy of the Claude doc <https://claude.ai/artifact/2sApBJLwM2npm4YTsnPQnu>, the design of record for this change. The implementation plan is `docs/superpowers/plans/2026-12-08-kv-bucket-date-sort-order.md`.*

## Summary

A filter on `bucket_date` reads every row of a pre-aggregated measure table. Two changes fix it for every dashboard, Beacon card and Power BI report at once.

1. **Generator.** In `ct_api/app/metrics/ddl.py`, `build_preagg_ddl` writes the `kv_` view so it returns `toDate(bucket) AS bucket_date` instead of the stored `bucket_date` column.
2. **Existing views.** After the code is deployed, rebuild all measures through the builder. For a measure whose table has not changed, the builder only re-creates the `kv_` view. No data is rebuilt.

Measured on ClickHouse Cloud on 8 December 2026: the same one-day query on the largest measure table reads 16,384 rows instead of 659,357, and returns the same answer.

Repo: `worldwidechainstores/control-tower-poc`. The code quoted here was read at commit `61ac6398`.

## Problem and evidence

The date filter cannot use the sort order of the measure tables, so ClickHouse reads each table in full.

- Each pre-aggregated measure has a table `ct_metric.agg_<id>`, filled by a refreshable materialized view, and a view `ct_reporting.kv_<id>` that selects from the table.
- The table is created with `ORDER BY (tenant_id, company_code, bucket, <breakdowns>)`. It has no partition key.
- `bucket_date` is a stored `Date` column. It is not in the `ORDER BY` and has no index.
- The `kv_` view selects the stored `bucket_date` column. Every consumer filters on `bucket_date`.
- 72 of the 76 `kv_` views in `ct_reporting` carry `bucket_date`, and all 72 select from a `ct_metric.agg_` table. The other four are the support views (`kv__catalog`, `kv__metrics`, `kv__status`, `kv__thresholds`).

Measurements on `agg_pick_units_picked` (659,357 rows), company CLICK:

| Query | `bucket_date` read from | Rows read | Rows returned | Sum of `total` |
|---|---|---|---|---|
| One day, 2 Nov 2026 | Stored column (today) | 659,357 | 8,300 | 1,286,736 |
| One day, 2 Nov 2026 | `toDate(bucket)` | 16,384 | 8,300 | 1,286,736 |
| 28 days to 2 Nov 2026 | Stored column (today) | 659,357 | 189,582 | 24,326,599 |
| 28 days to 2 Nov 2026 | `toDate(bucket)` | 196,608 | 189,582 | 24,326,599 |

The `toDate(bucket)` rows were measured with a subquery that has the shape of the proposed view:

```sql
SELECT count() AS row_count, sum(total) AS units
FROM (
    SELECT tenant_id, company_code, bucket, toDate(bucket) AS bucket_date,
           facility, warehouse, section, total, n
    FROM ct_metric.agg_pick_units_picked
)
WHERE company_code = 'CLICK' AND bucket_date = toDate('2026-11-02')
```

`toDate` is monotonic, so ClickHouse turns the `bucket_date` condition into a range on `bucket` and uses the primary key.

`bucket_date` equals `toDate(bucket)` on every row checked: 782,433 rows across 17 measure tables, 0 differences. The generator already defines it that way (`toDate(_b) AS bucket_date` in `build_select`), so the two can never differ.

The Cross Warehouse Dashboard reads about 1.4 to 1.5 million rows per load for this reason. That is the total row count of the tables it touches.

## Change 1: the view generator

Change one statement in `build_preagg_ddl` in `ct_api/app/metrics/ddl.py`. It returns three statements: the table, the refreshable materialized view, and the `kv_` view. Only the third changes.

Today:

```python
        f"CREATE OR REPLACE VIEW {view_name(spec)}\n"
        f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
        f"SELECT {cols}\nFROM {agg_table(spec)}",
```

Proposed:

```python
    # bucket_date is worked out from bucket, not read from the stored column. bucket is in
    # the table's ORDER BY and toDate is monotonic, so a filter on bucket_date uses the
    # primary key. The stored column is not in the key and forces a full read.
    view_cols = ", ".join(
        "toDate(bucket) AS bucket_date" if n == "bucket_date" else n for n in names)
    ...
        f"CREATE OR REPLACE VIEW {view_name(spec)}\n"
        f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
        f"SELECT {view_cols}\nFROM {agg_table(spec)}",
```

A view built this way reads, for example:

```sql
CREATE OR REPLACE VIEW ct_reporting.kv_tasks_created
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT tenant_id, company_code, bucket, toDate(bucket) AS bucket_date, facility_code, warehouse_code, task_type_code, warehouse_key, n
FROM ct_metric.agg_tasks_created
```

Rules for the change:

1. Leave the table statement and the materialized view statement exactly as they are. They keep using `cols` and `typed`, and the table keeps its stored `bucket_date` column.
2. Keep the column order of the view. `bucket_date` stays in fourth place.
3. Do not touch `build_view_ddl` or `build_select`. A measure that is not pre-aggregated already gets `toDate(_b) AS bucket_date`.
4. Update the module docstring and the `build_preagg_ddl` docstring to say the view computes `bucket_date`.

Unit tests to add or change in `ct_api/tests/test_metric_ddl.py`, in the test that calls `ddl.build_preagg_ddl(spec, SHIP, out)`:

- `"toDate(bucket) AS bucket_date"` is in `kv`.
- `kv` no longer contains `"bucket, bucket_date,"`.
- `"bucket_date Date"` is still in `table`.
- The `SELECT` list in `mv` still has the plain `bucket_date`.
- `table` and `mv` are byte-for-byte what they were before the change. This protects the hash described in the next section.

## Change 2: the existing views

Rebuild every measure through the builder after Change 1 is deployed. Do not write a migration file and do not edit the views by hand. The `kv_` views are generated, and the Schema Manager cannot apply a hand-written migration.

Why the rebuild is cheap. `_deploy` in `ct_api/app/metrics/builder.py` hashes the table statement and the materialized view statement only:

```python
    table_ddl, mv_ddl, kv_ddl = ddl.build_preagg_ddl(spec, columns, out_cols)
    digest = _ddl_hash([table_ddl, mv_ddl])
    if _deployed_mv_hash(builder, spec) == digest:
        builder.command(kv_ddl)               # already built and filling: just make sure kv_ reads it
        acc.built_mode = "preagg"
        return
```

Change 1 leaves both of those statements unchanged, so the hash matches. The builder runs only `CREATE OR REPLACE VIEW` for the `kv_` view. No table is dropped and no data is refilled.

Steps:

1. Deploy ct-api with Change 1. Rebuild the image. `--force-recreate` alone can leave the old code running.
2. Call the rebuild-all route in `ct_api/app/api/routes/accumulators.py`. It calls `mb.build_many(db, builder, ch, wanted)`. Leave `ids` empty to rebuild every measure.
3. Check the response. `errors` must be empty. `built` must list every measure.
4. Run this SQL. It lists any `kv_` view that still reads the stored column. It must return no rows.

```sql
SELECT name
FROM system.tables
WHERE database = 'ct_reporting'
  AND engine = 'View'
  AND startsWith(name, 'kv_')
  AND position(create_table_query, 'FROM ct_metric.agg_') > 0
  AND position(create_table_query, 'toDate(bucket) AS bucket_date') = 0
ORDER BY name
```

5. Run this SQL. It counts the views that were changed. Today it returns 0. After the rebuild it must return 72, unless measures have been added or removed since 8 December 2026.

```sql
SELECT count()
FROM system.tables
WHERE database = 'ct_reporting'
  AND engine = 'View'
  AND startsWith(name, 'kv_')
  AND position(create_table_query, 'toDate(bucket) AS bucket_date') > 0
```

Things to check in the repo before the rebuild:

- **Schema Manager.** `build_measure` records what was built for the schema check (`_record_for_schema_check`). Find where the Schema Manager produces the expected SQL for a `kv_` view (`app/schema/registry.py`, `measure_objects`, and the measure generator under `app/schema/generators/`). If it calls `build_preagg_ddl`, nothing more is needed. If it holds its own copy of the view SQL, change it the same way, or the schema check will report every `kv_` view as different.
- **Other writers of `kv_` views.** Search the repo for other places that write `SELECT ... FROM ct_metric.agg_`, such as `scripts/clickhouse/reporting/reporting_60_metrics.py` and the bootstrap and snapshot code. Each one must produce the same view text as `build_preagg_ddl`.
- **A fresh server.** A new target built by the Schema Manager runs `build_many`, so it gets the new view with no extra step.

## What must not change

- **Column names, order and types of every `kv_` view.** `bucket_date` stays a non-nullable `Date` in fourth place. Power BI models, the OData service and the dashboards depend on this.
- **The values.** `toDate(bucket)` gives the same date as the stored column on every row.
- **The `agg_` tables.** Keep the stored `bucket_date` column, the `ORDER BY`, and the data. The materialized view keeps writing the column.
- **The materialized view text.** Its hash in the `COMMENT` must stay the same, or every measure is rebuilt and refilled.
- **Security.** The view keeps `DEFINER = CURRENT_USER SQL SECURITY DEFINER`, built by `ct_metric_builder`. The `tenant_scope` row policy on each `agg_` table is not touched.
- **`group_columns` and the OData key.** `bucket_date` stays in the list that `group_columns` returns.
- **Views that are not pre-aggregated.** `build_view_ddl` is unchanged.
- **The support views.** `kv__catalog`, `kv__metrics`, `kv__status` and `kv__thresholds` are unchanged.
- **Queries in ct-api.** `app/metrics/sql.py` filters on `bucket` and uses `bucket_date` for the latest-date rule on stock measures. Neither needs a change.

## Tests and acceptance SQL

Run these on ClickHouse Cloud before and after the rebuild. Use `kv_pick_units_picked` and `kv_tasks_created`.

1. **Same columns.** Save the output before the rebuild and compare after. It must be identical.

```sql
SELECT table, position, name, type
FROM system.columns
WHERE database = 'ct_reporting' AND startsWith(table, 'kv_')
ORDER BY table, position
```

2. **Same answers.** Run before and after. The numbers must match. On 8 December 2026 the first query returned 8,300 rows and 1,286,736 units.

```sql
SELECT count() AS row_count, sum(total) AS units
FROM ct_reporting.kv_pick_units_picked
WHERE company_code = 'CLICK' AND bucket_date = toDate('2026-11-02')
```

```sql
SELECT bucket_date, count() AS row_count, sum(total) AS units
FROM ct_reporting.kv_pick_units_picked
WHERE company_code = 'CLICK'
  AND bucket_date BETWEEN toDate('2026-10-06') AND toDate('2026-11-02')
GROUP BY bucket_date
ORDER BY bucket_date
```

3. **Fewer rows read.** Run the first query in step 2 and read `rows_read` from the query statistics. Before: 659,357. After: about 16,384.

4. **The key is used.** After the rebuild, this must show the primary key with a condition on `bucket` and far fewer granules selected than the table holds.

```sql
EXPLAIN indexes = 1
SELECT sum(total)
FROM ct_reporting.kv_pick_units_picked
WHERE company_code = 'CLICK' AND bucket_date = toDate('2026-11-02')
```

5. **The other filter shapes still use the key.** Repeat step 3 with each of these conditions. Each must read far fewer rows than the whole table.

```sql
bucket_date >= toDate('2026-11-01')
bucket_date IN (toDate('2026-11-01'), toDate('2026-11-02'))
bucket_date = (SELECT max(bucket_date) FROM ct_reporting.kv_pick_units_picked WHERE company_code = 'CLICK')
```

6. **No table was rebuilt.** The creation time of every `agg_` table and materialized view must be older than the rebuild.

```sql
SELECT name, engine, metadata_modification_time
FROM system.tables
WHERE database = 'ct_metric' AND startsWith(name, 'agg_')
ORDER BY metadata_modification_time DESC
LIMIT 10
```

7. **A reader in one tenant still sees only that tenant.** Run the first query in step 2 as a tenant-scoped user and as a user with no tenant. The second must return 0 rows.

8. **Unit tests pass.** `pytest ct_api/tests/test_metric_ddl.py ct_api/tests/test_odata_views.py ct_api/tests/test_metric_sql.py`.

9. **Schema check is clean.** Run the Schema Manager check. It must not report any `kv_` view as different.

## Rollout and rollback

Rollout:

1. Make Change 1 and the unit tests on a branch. Open a pull request.
2. Run the "before" SQL from the tests section on ClickHouse Cloud and save the output.
3. Merge and deploy ct-api.
4. Rebuild all measures (Change 2, steps 2 and 3). Do it outside the refresh minutes (:00, :15, :30, :45) so the build does not wait for CPU.
5. Run the two checks in Change 2 (steps 4 and 5) and the "after" SQL from the tests section.
6. Run the Schema Manager check.

Readers are not interrupted. `CREATE OR REPLACE VIEW` swaps the view in one step, and the columns do not change.

Rollback:

1. Revert the commit and deploy ct-api.
2. Rebuild all measures again. The builder puts back the old view text. No data is touched in either direction.

One view can be put back by hand in an emergency. Take its old text from the "before" output or from this pattern, and run it as `ct_metric_builder`:

```sql
CREATE OR REPLACE VIEW ct_reporting.kv_<id>
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT <the same column list, with plain bucket_date>
FROM ct_metric.agg_<id>
```

The next build of that measure writes the generated text again.

## Open questions

1. **Schema Manager.** Does it build the expected `kv_` view text from `build_preagg_ddl`, or from its own copy? Not checked. See the first check under Change 2.
2. **Rebuild route.** The exact path and method of the rebuild-all route were not read. It is in `ct_api/app/api/routes/accumulators.py`.
3. **`app/metrics/sql.py`.** Only part of this file was read. Confirm that no query in it depends on `bucket_date` being a stored column.
4. **Views built on top of `kv_` views.** If any `dv_`, `rv_` or Power BI query wraps a `kv_` view and filters on `bucket_date`, confirm with test 3 that it also reads fewer rows.
5. **Drop the stored column later?** Once every view computes `bucket_date`, the stored column in the `agg_` tables is no longer read by the views. Removing it changes the table and materialized view text, so every measure would be rebuilt and refilled. It is out of scope here.
6. **Tables with a nullable sort key.** The tables are created with `allow_nullable_key = 1`. `bucket` itself is not nullable, so the key should still be used. Test 4 confirms it per view.

*Questions 1 to 4 were answered from the code on 8 December 2026 — see the design review in the implementation plan.*

## Related quick fix

The Cross Warehouse Dashboard (CSNX-15343) now adds a range on `bucket` next to each `bucket_date` filter in its own queries. That fix can stay after this change. It does no harm.
