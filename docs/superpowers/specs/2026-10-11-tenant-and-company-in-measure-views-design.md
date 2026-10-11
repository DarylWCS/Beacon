# Tenant and company in every measure view

Date: 2026-10-11. Status: proposed; phase 0 done (section 6). Open questions answered the same day.

## Problem

When the app is finished, every user belongs to one tenant, and a tenant may own several
companies. A user must see only their own tenant's numbers. A user whose tenant has more
than one company must be able to see each company on its own and all of them together.

The measure views (`ct_reporting.kv_<id>`, built by `ct_api/app/metrics/ddl.py` and
`builder.py`) cannot do either today:

* **Tenant is a build-time constant, not data.** `builder.py` reads `TENANT_ID` from the
  environment. `build_preagg_ddl` writes `toUInt16(1) AS tenant_id` into `ct_metric.agg_<id>`,
  and the `kv_` view filters `WHERE tenant_id = 1` and drops the column. A view-mode
  (not pre-aggregated) `kv_` view has no tenant at all. One build serves one tenant.
* **Company is optional.** `company_code` is just a breakdown the measure author may or may
  not add (`WAREHOUSE_PARTS` in `definition.py`). Without it the company is summed away and
  cannot be recovered.
* **The sources don't carry both.**
  * `ct_reporting.rv_`/`rh_` hide `tenant_id` on purpose (`HIDDEN` in
    `reporting_10_generate_views.py`). They do expose `cpy_cd`.
  * The curated `dv_` views expose `company_code` but not `tenant_id`.
  * The event tables (`ct_events.<type>_raw`, `ct_writer/schema.py`) carry neither.
* **The time zone belongs to the whole system.** `tenant_tz()` reads one `app_settings` row
  and builds it into every event measure as a literal.

## Decisions

* **D1. One time zone per tenant.** Every company of a tenant uses the tenant's zone.
* **D2. The company is always `cpy_cd`.** It is exposed as `company_code`, as the `dv_`
  views already do. No per-tenant mapping.
* **D3. `tenant_id` and `company_code` are fixed columns of every `kv_` view**, like
  `bucket`. They are carried from the source rows, never stamped. They come first in the
  view and in the `agg_` sorting key. They are not breakdowns, and an author cannot remove
  them.
* **D4. One view per measure holds all tenants.** No per-tenant views: they would multiply
  the view count, and each refresh would scan the source once per tenant.
* **D5. Filter by the reader, not inside the view.** The `kv_` view filters nothing on
  tenant or company. Each read path restricts rows to the reader's scope: the API for
  Beacon, a ClickHouse mechanism for direct readers (Power BI). Phase 0 picks that
  mechanism.
* **D6. Tenant is the only access boundary.** A user never sees another tenant's rows and
  always sees every company of their own tenant. A company always belongs to one tenant and
  never moves (Q1, Q2 answered 2026-10-11). So company is a dimension to group and filter
  by, never an access restriction. There are no per-user company grants.
* **D7. Stored parts make the combined view exact.** `kv_` rows hold `total`/`n`/`lo`/`hi`/
  `distinct_key`/`last_value`, never ratios, so "all my companies" is the same
  re-aggregation as "one company" over more rows. That includes AVG, DISTINCT and metric
  ratios. No new maths.

## Design

### 1. Tenant registry and user scope (`ct_config`)

New tables, maintained through the API, seeded with today's single tenant:

| Table | Columns | Notes |
|---|---|---|
| `tenants` | `id` (smallint PK), `name`, `timezone`, `enabled` | `timezone` replaces the `tenant_timezone` app setting and `CT_TENANT_TZ`. Validated by `validate_zone` (DST zones still refused). |
| `tenant_companies` | `tenant_id`, `company_code` (PK together), `name`, `enabled` | One row per `cpy_cd` the tenant owns. Two tenants each have their own DB2 and may both have a company `01`, so a company is identified by the pair. A company never moves to another tenant. Used for display names and pickers, not for access. Filled from `dv_warehouse` by `POST /tenants/{id}/companies/discover`. |
| `user_tenants` | `user` (PK), `tenant_id` | One tenant per user (D6). |

`tenant_tz(db)` becomes `tenant_tz(db, tenant_id)`. `app/tenancy.py` has
`current_scope() -> Scope(tenant_id, tz)`, a FastAPI dependency. A user without a
tenant, or in a disabled one, gets a 403, never "all tenants". While there is no real
auth, the user is the seeded `maya` in tenant 1. That keeps the change additive, the same
way `owner` columns were added ahead of auth. The old `/settings/tenant-timezone`
endpoints now read and write the deployment tenant's row.

The registry is copied to ClickHouse as `ct_admin.tenant` and `ct_admin.tenant_of_user` (tables
plus dictionaries) for the direct-read path (section 6). ct-api rewrites them on every
change. They are copies; `ct_config` is the source of truth.

### 2. Sources carry `tenant_id` and `company_code`

* **`rv_` / `rh_`:** remove `tenant_id` from `HIDDEN` in `reporting_10_generate_views.py`
  and regenerate. `cpy_cd` stays as is; the builder maps it (section 3).
* **`dv_`** (`reporting_40_curated_views.sql`): add `tenant_id` next to `company_code` in
  every view. A `dv_` view that joins tables takes `tenant_id` from the same table as
  `company_code`, and the join adds `tenant_id` to its keys.
* **Events:**
  * `cdc-service` adds `tenant_id` (from `TENANT_ID`, the same value the replica writers
    stamp) and `company_code` to every business event.
    * They go at the top level beside `source`, not in `data`: they are platform fields
      every event type has, and `data` holds the type's own fields.
    * `company_code` is a mapped field or lookup named `company_code` if the mapping has
      one, else the CD row's `CPY_CD`, else `''`. CHAR padding is stripped.
  * The simulator stamps both as well.
  * `ct-writer` makes `tenant_id UInt16` and `company_code LowCardinality(String)` fixed,
    non-null columns of every `<type>_raw` table.
    * Both are in `RESERVED` and `build_create_table_sql`; an older table gets them by
      `ALTER ... ADD COLUMN` with defaults (1, `''`).
    * `<type>_current` carries both, with `tenant_id` leading its key. That key only
      applies to a newly created table, because `CREATE TABLE IF NOT EXISTS` keeps an
      old one.
  * The event store's `events` table gains both columns the same way.
  * **No backfill needed.** Checked 2026-10-11: every event table in `ct_events` (local
    ClickHouse) is empty, and Cloud has none. No measure reads events: all six read `dv_`
    views. The existing empty `<type>_current` tables and their MVs can be dropped so
    ct-writer recreates them with the tenant key.

### 3. Builder (`ddl.py`, `builder.py`, `definition.py`)

* `RESERVED_COLUMNS` gains `company_code`. `tenant_id` is already in it.
* **Company column per source:** `company_code` if the source has it, else `cpy_cd`, else
  `''`. A measure whose source has no company is marked `company_scoped = false` in
  `kv__catalog`. Its rows are visible to every user of the tenant like any others (D6). They
  appear as one blank company when grouped by company.
* **Tenant column per source:** `tenant_id`. A source without it is a build error (422)
  once phase 1 is done.
* **Generated SELECT:**
  * The inner level adds `tenant_id AS _tn, <company col> AS _co`.
  * The outer level starts `_tn AS tenant_id, _co AS company_code, bucket, bucket_date, ...`.
  * GROUP BY gets both first.
* **The tenant filter goes.** `MeasureSpec.tenant_id`, the `TENANT_ID` environment variable
  in `builder.py`, the stamped constant in the MV, and the `WHERE tenant_id = ...` in the
  pre-aggregated `kv_` view are all removed. The `agg_` table's `tenant_id` is now a real
  column from the SELECT. The sorting key becomes `(tenant_id, company_code, bucket,
  <breakdowns>)`.
* **`warehouse_key`** needs only `facility_code` and `warehouse_code` among the breakdowns,
  since `company_code` is always present. It is still `company|facility|warehouse`.
* **Existing measures** that list `company_code` as a breakdown have it removed from
  `group_by` by a data migration. It is now implied, and leaving it would create a duplicate
  column.

#### Time zone per tenant (event measures only)

`dv_`/`rv_` times are already warehouse-local wall-clock, so view measures are not shifted
and need nothing new.

Event timestamps are UTC and must be shifted by the zone of the row's tenant. ClickHouse
requires a constant zone in `toTimeZone`, so today's per-row `timeZoneOffset(toTimeZone(x,
'<tz>'))` cannot follow `tenant_id`. Since DST zones are refused, each tenant's offset is a
constant number of seconds. The builder reads the enabled tenants and generates:

    toDateTime(timestamp + toIntervalSecond(
        transform(tenant_id, [1, 2], [7200, -18000], 0)))
    ...
    WHERE tenant_id IN (1, 2) AND ...

* The `IN` list drops rows of an unknown or disabled tenant rather than bucketing them in
  UTC.
* Adding a tenant, or changing a tenant's zone, changes the generated text and so the DDL
  hash. `POST /accumulators/build` then redeploys every event measure, and the tenant
  endpoints call that automatically.
* Trade-off: a constant offset ignores historical changes to a zone's offset. That is
  acceptable for non-DST zones and is recorded in `tz.py`.
* Daily-measure `bucket_date` follows from the shifted bucket, as now.

#### Rebuilding `agg_` tables

No new code was needed (found while building phase 2). The builder hashes the table
and refreshable-view DDL into the view's COMMENT, and drops and recreates both whenever
the hash changes. Adding columns or changing the sort key changes the hash, so
`POST /accumulators/build` recreated every `agg_` table. `CREATE TABLE IF NOT EXISTS`
only keeps an old table whose DDL hash still matches.

Adding a tenant or changing a tenant's zone changes event measures' SQL the same way.
The tenant endpoints return a note asking for that rebuild; they do not start it
themselves.

### 4. Read path (`sql.py`, `service.py`)

* Every query builder in `sql.py` takes a mandatory `Scope`, which adds
  `tenant_id = {tenant:UInt16}`.
  * It is bound, not interpolated, and applied before the card's own `filters`.
  * A missing scope is a programming error, not "all tenants".
  * There is no company predicate from the scope: every company of the tenant is visible.
* `compute_values` and the dimension-values picker take the scope from `current_scope()`.
  `window.local_now` uses the scope's zone instead of `tenant_tz(db)`.
* `company_code` becomes a normal `group_by` / filter column on every metric. That makes
  "each company" (group by company) and "one company" (filter) free on any card.
* **Snapshot measures** (`_snapshot_filter`) take the latest `bucket_date` within the
  scoped rows, so the scope predicate goes inside the subquery as well.
* **Alerts** were meant to evaluate a metric in the alert owner's scope. Found in phase 3: alerts are stored records (seeded or posted), not metric evaluations, so there is nothing to scope until alert rules exist.
* **Report cards and query cards** read `ct_reporting`/`ct_master` directly as `ct_ai`.
  They are out of scope here and get the same treatment in a follow-on: the guard injects
  the scope predicate, or `ct_ai` reads through the direct-read mechanism.

### 5. Catalog, thresholds, Power BI

* `kv__catalog` gets `company_scoped`.
* **Thresholds and targets per company** (Q3, answered yes):
  * Built as `metrics.company_thresholds`, a list of `{tenant_id, company_code, red, amber, green}` saved with the metric, rather than a separate table; each company must exist in `tenant_companies`. `''`
    means "every company", the way `warehouse_key = ''` means "every warehouse" today.
  * `kv__thresholds` (`catalog.py`) gets both columns.
  * Resolution, most specific first: (company, warehouse) → (company, all warehouses) →
    (all companies, warehouse) → (all companies, all warehouses).
  * The threshold editor in ct-config gets a company picker fed from `tenant_companies`.
  * Beacon cards and alerts resolve thresholds for the company the card is filtered to.
    For an unfiltered card they use the all-companies row.
  * The DAX threshold lookup (`dax.py`) falls back the same way.
* The DAX export adds `kv_*[company_code]` as a slicer column. The model relates
  `kv_*[warehouse_key]` to `dv_warehouse` as now; `dv_warehouse` gains `tenant_id`.
* `ct-query` resolves an API client to a tenant (new column on the client) and applies the
  same scope predicate. This is a follow-on, listed so it is not forgotten.

### 6. Direct readers (Power BI and analysts): enforcement

The API filter protects Beacon only. A Power BI user connects to ClickHouse and reads
`kv_` views directly. The planned mechanism, `TENANT_PREDICATE` in
`reporting_10_generate_views.py`, looks the reader up with `currentUser()` in
`ct_admin.tenant_of_user`. But every `kv_` (and `rv_`) view is `SQL SECURITY DEFINER`.
If `currentUser()` or row policies evaluate as the definer (`ct_metric_builder`) inside
such a view, the predicate silently lets everything through.

#### Phase 0 outcome (2026-10-11, ClickHouse Cloud 26.6.1)

Run with `scripts/clickhouse/spike_tenancy_definer_views.py`. It creates a two-tenant table,
`SQL SECURITY DEFINER` views owned by a third user, two reader users mapped to tenants 1
and 2, then drops everything. Results:

| # | Check | Result |
|---|---|---|
| A | `currentUser()` inside a definer view | **The reader**, not the definer |
| B | View with `WHERE tenant_id IN (... user = currentUser())` | Each reader sees only their tenant |
| C | Same, definer view over a definer view (the `kv_` → `agg_` shape) | Each reader sees only their tenant |
| D | Row policy `TO <reader>`, read through a definer view | **Not applied**: both readers see both tenants. Policies are matched against the definer |
| E | Row policy `USING tenant_id IN (... currentUser()) TO ALL`, through a definer view | Each reader sees only their tenant |
| F | Control: row policy `TO <reader>`, invoker view | Applied |
| G | Reader selects the base table without a grant | Refused |
| H2, H6 | Same query text, `query_cache_share_between_users = 1`, tenant 1 then tenant 2 | **Tenant 2 is served tenant 1's cached rows**, both for B and E |
| H7–H9 | Same, with the cache per user (`share_between_users = 0`) | Correct |
| P1, P2 | One user, query cache on, tenant passed as a bound parameter `{t:UInt16}` | Separate cache entries, correct |

**Decision: a row policy keyed on `currentUser()`.** The per-tenant databases are not
needed.

* **The policy:** `CREATE ROW POLICY tenant_scope ON <table> USING currentUser() IN
  (<service users>) OR tenant_id = dictGetOrDefault('ct_admin.tenant_of_user', 'tenant_id',
  currentUser(), toUInt16(0)) TO ALL`.
* **Where:** on every table a reader can reach through a view: `ct_metric.agg_*` (the
  builder creates the policy with the table) and the `ct_master` replica tables behind
  `rv_`/`dv_` and view-mode `kv_` views.
* **Service users go inside the expression, not in `EXCEPT`.** Policies are matched against
  the definer (D), so `TO ALL EXCEPT ct_metric_builder` would switch the policy off for
  every read through a `kv_` view. The service list is ct-api's reading users (`ct_ai`,
  `default`), `ct_metric_builder`, and the replica writer user.
* **Fails closed:** a user not in `tenant_of_user` gets tenant 0, which has no rows.
* `TENANT_PREDICATE` in `reporting_10_generate_views.py` is superseded. The policy covers
  `rv_`/`rh_` without a predicate per view.

**Query cache: a cross-tenant leak to close before any tenant user exists.**
* A cache entry shared between users is reused for the same query text whatever
  `currentUser()` or row policies would have returned (H2, H6). `sql.py` sets
  `query_cache_share_between_users = 1` today.
* **ct-api path:** safe as long as the tenant is always a bound parameter (P1, P2) and
  never comes from `currentUser()`. Keep `QUERY_CACHE` in `sql.py` on that condition and
  test it in phase 3.
* **Tenant users:** their settings profile pins the setting:
  `CONSTRAINTS query_cache_share_between_users = 0 CONST`. Otherwise a reader with the
  same query text as ct-api, or as another tenant, could pick up their cached rows.
* Phase 4 adds a test that a tenant user cannot set it to 1.

**Phase 4 as built (2026-10-11).** Three changes from the plan above, all found by a
rehearsal on scratch objects before production was touched:

* **The policy applies TO the view definers** (`default`, `ct_metric_builder`), not
  `TO ALL`. A policy is matched against the definer (D), so this is enough for every
  read through `ct_reporting`. Users that read tables directly (backups, Cloud
  operators, the SQL console, `ct_ai`'s own grants) are not subject to it at all, so
  no internal account had to be listed.
* **Background work runs with `currentUser() = ''`.** Refreshable views and dictionary
  loads both returned `''`, so the service list includes it. Without it, every `agg_`
  table and label dictionary would have loaded empty.
* **Pinning sharing off for readers is not enough.** A reader is still served an entry
  that another user shared. So ct-api's own queries no longer share their cache
  entries (`app/metrics/sql.py`), and the reader profile also pins sharing off.

Service list: `''`, `default`, `ct_metric_builder`, `ct_ai`, and any `sql-console*` user.
Reader accounts are registered in ct-api (`/api/v1/tenants/readers`, table
`tenant_readers`); `ct_admin.tenant` was not needed. A new replica feed's tables get
no policy until step 70 `policies` runs again; `check` reports them. Power BI
DirectQuery end to end was not tested: `test_analyst`'s password has changed since
`reporting_50` was written. Temporary users stood in for it.

Only the tenant is enforced. Company needs no enforcement because every user sees every
company of their tenant (D6); in Power BI it is a slicer.

## Phases

| Phase | What | Done when |
|---|---|---|
| 0 | Spike: definer views vs `currentUser()` / row policies on Cloud | **Done 2026-10-11**: row policy on `currentUser()`; shared query cache must be pinned off for tenant users |
| 1 | Registry and scope tables, API, seed tenant 1; `tenant_tz` per tenant; sources carry both columns (`rv_`, `dv_`, events). **Done 2026-10-11** (PR #18): views applied on Cloud, services redeployed, tenant 1 has company `CLICK` | `scripts/clickhouse/reporting/reporting_95_source_check.sql` shows `tenant_id` and `company_code` on every source a measure reads |
| 2 | Builder: fixed columns, per-tenant offsets, constant removed, `agg_` drop on schema mismatch, `company_code` breakdown migration, full rebuild | **Done 2026-10-11** (PR #19): all 6 measures rebuilt; 30-day per-day/per-breakdown totals and every metric's `/values` identical before and after |
| 3 | Read path: scope in `sql.py`/`service.py`, alerts, filter picker, DAX export; per-company thresholds (schema, editor, resolution order) | **Done 2026-10-11** (PR #20): 48/48 `kv_` reads carry the bound tenant; `/values` identical; company thresholds as a `company_thresholds` list on the metric (not rows); alerts are stored records with nothing to scope |
| 4 | Row policies on `agg_*` and `ct_master`; `ct_admin` dictionaries; tenant-user settings profile | **Done 2026-10-11** (PR #21): 252 policies; tenant-1 reader sees all, tenant-2 and unmapped readers 0; agg_ refreshes, dictionaries and `/values` unchanged |

### Verification for phase 2

Before the rebuild, record `GET /values` for every metric over `7d` and `30d`. After it,
the same calls must match exactly. Tenant 1 is the only tenant, so grouping by tenant and
company and re-aggregating must give the same numbers.

## Questions answered (2026-10-11)

* **Q1. Which companies does a user see?** All companies of their tenant. A company is
  always inside one tenant. There are no per-user company grants, and rows with
  `company_code = ''` are visible to the whole tenant (D6).
* **Q2. Can a company move between tenants?** Never. `tenant_id` on a stored row is final,
  and no re-tenanting path is built.
* **Q3. Do targets/thresholds differ per company?** Yes: section 5.
* **Q4. One capture deployment per tenant?** Yes. Each tenant has its own DB2 and its own
  `cdc-service`, replica writers and `ct-batch`. `TENANT_ID` stays a per-deployment
  environment value on those, and they must agree. ct-api, the builder and the read path
  are shared across tenants.
