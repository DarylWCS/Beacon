# Metric Definitions in ClickHouse — Review Against Control Tower and ClickHouse Practice

**Date:** 3 October 2026
**Reviewed:** Metric Definitions Plan (2 Oct 2026, artifact) and `docs/superpowers/specs/2026-09-30-metric-definitions-design.md`
**Owner:** Daryl
**Status:** Recommendations, not yet adopted

## Verdict

The approach is sound. Keep it: one view per measure, parts not ratios, refreshable not insert-triggered, test-then-replace, reconcile.

The changes below close the gaps against control tower practice (freshness, exceptions, period-to-date comparison) and ClickHouse practice (pre-aggregate for dashboards, Power BI types, refresh operations). They are in priority order.

## 1. Pre-aggregate by default for any measure bound to a card. Change D4.

Today every `rm_` read runs `FINAL` over the whole `_current` table (no time partition), then aggregates. That cost is paid per tile, per refresh, per user. ClickHouse's own Power BI guidance is to build an aggregate table per dashboard pattern rather than query views. "p95 over 2 s" is a reactive rule; concurrency will hit before single-query latency does.

1. D4 becomes: pre-aggregate on when a measure is bound to a card or exported to Power BI; plain view only for unbound or ad hoc measures.
2. Default `refresh_minutes` = 2 for `1m` / `15m` / `1h` measures, 60 for `1d` measures with a Date source.
3. When a full recompute takes longer than half the interval, split hot and cold:

```sql
-- hot: last 7 days, refreshed every 2 min
CREATE MATERIALIZED VIEW ct_metric.agg_<id>_hot_mv
REFRESH EVERY 2 MINUTE RANDOMIZE FOR 30 SECOND TO ct_metric.agg_<id>_hot AS
SELECT ... FROM (<measure select>) WHERE bucket >= toStartOfDay(now('<tz>') - INTERVAL 7 DAY);

-- cold: everything older, refreshed nightly
CREATE MATERIALIZED VIEW ct_metric.agg_<id>_cold_mv
REFRESH EVERY 1 DAY OFFSET 2 HOUR TO ct_metric.agg_<id>_cold AS
SELECT ... FROM (<measure select>) WHERE bucket <  toStartOfDay(now('<tz>') - INTERVAL 7 DAY);

-- rm_ view unions them; same columns, consumers unchanged
CREATE OR REPLACE VIEW ct_reporting.rm_<id> DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT * EXCEPT tenant_id FROM ct_metric.agg_<id>_cold
UNION ALL
SELECT * EXCEPT tenant_id FROM ct_metric.agg_<id>_hot;
```

## 2. Add a freshness signal. This is the biggest gap against control tower practice.

Nothing in the plan tells a user how old a tile is. Control tower guidance treats "data as of" and stale-feed warnings as mandatory. Power BI users get nothing either.

1. Add one status view, readable by `ct_app_reader` and `ct_powerbi_reader`:

```sql
CREATE OR REPLACE VIEW ct_reporting.rm__status DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    replaceOne(view, 'agg_', '')                 AS measure_id,
    status,
    last_success_time,
    last_refresh_time,
    next_refresh_time,
    exception                                    AS last_exception,
    dateDiff('second', last_success_time, now()) AS age_seconds
FROM system.view_refreshes
WHERE database = 'ct_metric';
```

2. `/values` returns `as_of` (max `bucket` seen, or `last_success_time`) and `age_seconds`.
3. Beacon shows "as of 10:42" on each tile and greys it when `age_seconds > 2 × refresh_minutes × 60`.
4. Step 60 `check` fails when any `last_exception` is non-empty. Run it nightly with the architecture's drift check, not only on demand.

## 3. D8: include the in-progress bucket, mark it partial, compare period-to-date.

Including the current hour is right for a live tile. But "vs previous window" then always reads low until the hour ends. Standard practice is like-for-like.

1. Response adds `partial_last_bucket: true`.
2. Previous-window total runs to the same elapsed point: `prev_end = prev_start + (now_local - cur_start)`, not `prev_start + window`.
3. Beacon draws the partial bucket hatched or lighter.

## 4. Make the generator emit Power BI-safe types. Use DirectQuery.

`count()` and `uniqExact()` return UInt64. ClickHouse documents that Power BI cannot load UInt64 without a manual type change. DB2 decimals summed become `Decimal128`, which Power BI also handles badly.

1. In `ddl.py` value columns: `toInt64(count(<col>)) AS n`, `toFloat64(sum(<col>)) AS total`, `toFloat64(min(<col>)) AS lo`, same for `hi`.
2. The Phase 7 `DESCRIBE` probe then inherits the safe types.
3. Task 15: connect with DirectQuery, not Import. Import is only for small volumes per ClickHouse's docs.

## 5. Store metric metadata and publish a catalogue.

Semantic layer practice: every metric has an owner, a plain definition, a grain and a change record. Power BI users and ct-query cannot see any of that today.

1. Add to `accumulators` and `metrics`:

```sql
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS owner              VARCHAR(100);
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS definition         TEXT;
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS standard_ref       VARCHAR(20);   -- WERC id, e.g. M-073
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS changed_at         TIMESTAMPTZ;
ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS owner              VARCHAR(100);
ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS standard_ref       VARCHAR(20);
ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS changed_at         TIMESTAMPTZ;
```

   Bump `definition_version` on any change to formula, filter, source, aggregate or time column.
2. Generate `ct_reporting.rm__catalog` on every build as a `VALUES`-backed view with columns: `measure_id, display_name, aggregate, source, time_column, detail_level, filter, definition, owner, standard_ref, definition_version, built_at`.
3. Put `definition_version` in the DAX file header comment per measure so a stale paste is visible.

## 6. Put thresholds and targets in ClickHouse, keyed the same way as `rm_`.

`metrics.thresholds` lives in Postgres, so Power BI will colour tiles differently from Beacon. Exception detection is the point of a control tower; both consumers must evaluate the same rule.

1. The targets spec is separate, but fix the keys now: `(metric_id, warehouse_key, effective_from Date)`, matching `rm_*[warehouse_key]` and `dv_calendar`.
2. Export `thresholds` into `ct_reporting.rm__thresholds` with the same shape.

## 7. Refreshable view operations.

ClickHouse warns that refreshable views not coordinated through Keeper all refresh at once after a restart. With 75 measures that is a restart storm.

1. Every MV gets `RANDOMIZE FOR` (as in item 1) and `SETTINGS refresh_retries = 3`.
2. On ClickHouse Cloud keep Keeper coordination on. On the Docker stack accept the storm and document it in the runbook.
3. Write explicit column lists in the MV `SELECT`, not `tenant_id, *`. Column order drift between view and table fails silently otherwise.

## 8. Turn on the query cache for Beacon reads.

Many users open the same board; the same card query runs once per user per refresh.

```sql
ALTER SETTINGS PROFILE ct_app_reader_profile SETTINGS
    use_query_cache = 1,
    query_cache_ttl = 30,
    query_cache_share_between_users = 1;
```

Window bounds are bound parameters, not `now()`, so the queries are cacheable.

## 9. Time zone: refuse DST zones until decided.

Naive local wall-clock buckets are fine for Africa/Johannesburg (no DST). For a tenant in a DST zone, the fall-back hour maps two UTC hours to one bucket and the spring-forward hour is empty.

1. In `tz.py`, reject a zone whose UTC offset differs between 1 January and 1 July, with the message "DST zones are not supported yet (D7)".
2. Settle the rule before the second tenant.

## 10. Calendar buckets for series.

`toStartOfInterval(bucket, INTERVAL n SECOND)` cannot align to weeks or months, and control tower boards want both.

1. Accept `1w` and `1M` in `window.py`.
2. Map them to `toStartOfWeek(bucket, 1)` and `toStartOfMonth(bucket)`; `WITH FILL STEP INTERVAL 1 WEEK` works the same way.

## 11. Put the tenant predicate on agg-backed `rm_` views from day one.

`SELECT * EXCEPT tenant_id FROM ct_metric.agg_<id>` with no `WHERE tenant_id = …` leaks the moment a second tenant is loaded.

1. Generate `WHERE tenant_id = toUInt16(<tenant>)` now, even while the value is a constant, so the second tenant needs no view rewrite.

## 12. Small hygiene.

1. Use `IDENTIFIED WITH sha256_password` for `ct_metric_builder` outside local.
2. Keep `n = count(<col>)` for SUM/AVG as planned; it is the correct additive form.

## What already matches good practice and should not change

- Parts, not ratios, in the views; ratios in one formula layer.
- `distinct_key` kept per bucket so distinct counts re-aggregate.
- Snapshot measures take the last date, not the sum.
- Refreshable rather than insert-triggered views over ReplacingMergeTree.
- Test-then-replace with the old view untouched on failure.
- A single restricted definer user.
- DAX generated from the same formula AST as Beacon.
- The reconcile step.

## Sources

- ClickHouse — Use materialized views: https://clickhouse.com/docs/best-practices/use-materialized-views
- ClickHouse — Refreshable materialized views: https://clickhouse.com/docs/en/materialized-view/refreshable-materialized-view
- ClickHouse — Power BI and ClickHouse: https://clickhouse.com/docs/integrations/connectors/data-visualization/powerbi-and-clickhouse
- How to use FINAL efficiently in ClickHouse: https://oneuptime.com/blog/post/2026-03-31-clickhouse-how-to-use-final-keyword-efficiently-in-clickhouse/markdown
- Control Tower Operating Model: https://umbrex.com/?p=244657
- Semantic layer for data engineers: https://dataengineeracademy.com/blog/semantic-layer-for-data-engineers-metrics-models-and-bi-consistency/
- Data freshness — how current your dashboard data really is: https://www.basedash.com/blog/data-freshness-how-current-your-dashboard-data-really-is
- Metric Definitions Plan artifact: https://claude.ai/artifact/JBx55U3qf65rafdzH5KnU5
