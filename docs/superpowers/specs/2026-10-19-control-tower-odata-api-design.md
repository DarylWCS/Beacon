# Control Tower OData API

**Date:** 2026-10-19 (revised the same day: separate service, tenancy, keys, fact views) · **Status:** approved for planning · **Repo:** `worldwidechainstores/control-tower-poc`

Read `CLAUDE.md` first. Write the plan to `docs/superpowers/plans/2026-10-19-control-tower-odata-api.md` before changing code. This spec borrows from `2026-07-16-ct-query-api-design.md` (the `ct_query` service: API keys, scopes, audit, rate limits) and reads the views described in `Control_Tower_for_Clicks_ClickHouse_Database_Architecture_v1.1` (sections 7 to 10 and 12; the document is not in the repo, the views themselves are in `scripts/clickhouse/reporting/` and `ct_api/app/metrics/`).

## Problem

Power BI reaches ClickHouse Cloud today through the ClickHouseWCS custom connector. It works, and it is live (DirectQuery). It also needs the ClickHouse ODBC driver and the `.mez` file on every analyst's PC, an on-premises gateway with both installed before a report can refresh in the Power BI Service, and a ClickHouse login for every analyst.

`ct_query` serves JSON and CSV endpoints with API keys. Power BI can read them through `Web.Contents`, but the user gets no list of tables, no column types, no folding of filters, and a hand-written query per dataset.

Excel, Tableau, Python and customer integrations will need the same data soon. We want one service that these tools open as a list of tables, with no driver to install and no ClickHouse login to hand out.

## What this is and is not

This is an OData v4 read service over `ct_reporting`. Power BI and Excel connect with their built-in OData connector. The user sees the views as tables, picks the ones they want, and refreshes.

This is not DirectQuery. Power BI's OData connector is Import mode only. A report built on it holds a copy of the data and refreshes on demand in Desktop, or on a schedule in the Service (8 times a day on Pro, 48 on Premium or Fabric). Reports that must be live keep using the ClickHouseWCS connector. Both paths expose the same view names and column names, so a report can be moved from one to the other without renaming anything.

## Decisions

1. **OData v4, JSON, read-only.** No writes, no `$batch`, no `$expand`, no navigation properties. Reason: Power Query, Excel and Tableau need only the read subset; everything else is code we would maintain for nobody.
2. **A separate service: folder `ct_odata/`, compose service `ct-odata`, port 8004.** It shares with `ct_query` the API-key registry (ct-api `api_clients`) and the audit table (`api_audit_log`, written through the query connection), and nothing else; it reads data through its own connection (decision 10). It does not import `ct_query`: each service builds from its own folder, so the small modules it needs (`auth.py`, `registry.py`, `chclient.py`, `audit.py`) are copied and adapted. Reason: OData can be built, deployed, scaled and restarted without touching the `/v1/` API, and the two code bases can diverge (OData needs Basic auth, a parser and a catalogue `ct_query` never will).
3. **Entity sets come from `ct_reporting` only.** Three groups, each behind a scope: measures (`kv_<id>`, `kv__catalog`, `kv__status`, `kv__thresholds`), dimensions (`dv_*` that are not fact views, and `dv_calendar`), and detail (`rv_<table>` and the `dv_` fact views, see decision 16). History views (`rh_`) and `ct_events` datasets are not exposed in v1. Entity set names are the view names, unchanged. Reason: `ct_reporting` is the consumer contract (Architecture v1.1 §7) and the names must match the DirectQuery path.
4. **Metadata is generated from ClickHouse and ct-api, not hand-written.** Column names and types come from `system.columns` for `ct_reporting`; measure descriptions from `kv__catalog` (`display_name`, `definition`); measure breakdowns and the view settings (decision 16) from ct-api. Refreshed every 60 s. Reason: a measure saved in the Config UI must appear in Power BI on the next refresh with nothing else to do.
5. **Sign-in is HTTP Basic with the API key as the password.** Username is the client name (unique in `api_clients`), password is the key. `X-API-Key` also works. Reason: Power BI, Excel, Tableau and `requests` all support Basic with no extra setup; Power BI's OData connector cannot send a custom header. Entra ID stays phase 2.
6. **`$filter` is translated to a ClickHouse `WHERE` with bind parameters.** The supported subset is listed in section "Query options". Anything outside it returns `501` with a message. Reason: the service must never interpolate user text into SQL (same rule as `ct_query/queries.py`), and a clear refusal is better than a silent full-table scan.
7. **Server-side paging on every entity set.** Default page 10,000 rows, `@odata.nextLink` with a `$skiptoken`. Reason: Power Query follows `nextLink` automatically, so a 2 million row view arrives in pages without the client asking.
8. **Detail sets need a date window.** A request on a detail set (`rv_` or `dv_` fact view) must carry a `$filter` on the set's date column covering at most `max_window_days` (client setting, default 92). Without one the service returns `400` and says which column to filter. Reason: these views are whole replicated or fact tables; an Import refresh with no filter would pull everything every time. **Exception (amended 19 Oct 2026, after the first Power BI test):** a *preview* -- `$top` of at most 1,000 and no `$skip` (its pages may continue with `$skiptoken`, still bounded by the `$top`) -- needs no window. Power BI's navigator previews every table with `$top=100` and no filter, so without the exception no detail table could be previewed; a preview is one bounded page and cannot be continued without a window. **Second amendment (20 Oct 2026): a detail (`rv_`) view whose OData Views row has no date column is read whole.** The window exists for Import refreshes of large tables, and for incremental refresh it must be a business date that never changes for a row (a `maint_date` window would move edited rows between partitions and double-count them). 74 of the `rv_` views are reference or configuration tables (codes, settings, master data) with no business date at all, mostly under 10,000 rows; for them a window has no meaning. So the admin chooses per view: a date column (windowed, as above) or none (read whole). OData Views shows each view's row count and asks for confirmation before a table over 200,000 rows is saved as read-whole. `dv_` fact views always need a date column.
9. **Every entity type declares a key** even though views have none. Section "Keys" says how the key is chosen. Reason: OData requires it, and Power BI uses it to build relationships.
10. **One tenant per deployment, fixed by the ClickHouse user.** ct-odata reads data through its own designated connection, the **OData connection** (a new `app_settings` pointer beside the query and event connections, picked on the Connections page), signed in as a dedicated read-only user `ct_odata_reader`. That user is registered as a reader of exactly one tenant (`PUT /api/v1/tenants/readers/ct_odata_reader`), so the `tenant_scope` row policy limits every `ct_reporting` view to that tenant. ct-odata learns the tenant from ct-api at startup and on refresh, and adds `tenant_id = {tenant:UInt16}` to every query on a set that has a `tenant_id` column as a second guard. If no OData connection is designated, or its user is a service user (`''`, `default`, `ct_metric_builder`, `ct_ai`, which read every tenant) or is not registered, ct-odata serves no data: every data call returns `503 tenant_unset` and `/healthz` says why. There is no fallback to the query connection: on 19 Oct 2026 that connection signs in as `default`, which reads every tenant. Audit rows are still written through the query connection, the same way `ct_query` writes them, because the reader account has no write rights. The client record keeps a `tenant_db` column (default `ct_reporting`) so that per-tenant exposure databases, as step 50 of the reporting build anticipates, need no change to the API. Reason: the views hold every tenant; serving the wrong ones is worse than serving none.
11. **The API has its own public endpoint, independent of Beacon.** A dedicated reverse proxy container `ct-api-proxy` (Caddy) with its own hostname (for example `api.<domain>`) and certificate fronts both external APIs: `/odata/v1/` to `ct-odata:8004`, `/v1/` to `ct-query:8003`. It does not share Beacon's proxy, hostname or certificate. Reason: customers and tools must be able to reach the API when Beacon is down, moved or not deployed, and the API's firewall and certificate rules should not depend on a UI.
12. **`odata:dimensions` is granted automatically with `odata:measures`.** ct-api adds it on save; the Config UI shows Dimensions ticked and locked when Measures is ticked. A measure without its dimensions is not usable.
13. **`UInt64` in `rv_` and `dv_` sets maps to `Edm.Decimal` with `Precision="20" Scale="0"`.** In `kv_` sets it stays `Edm.Int64`, because those views already cast (`ct_api/app/metrics/ddl.py`, Architecture v1.1 §9.1).
14. **`ct_odata_reader`'s `max_result_rows` must be at least `odata_page_size + 1`.** Set it in the user's settings profile. `/healthz` reads `system.settings` for the connected user and reports `odata.page_size_ok: false` when the rule is broken.
15. **`kv_*.bucket` is `Edm.DateTimeOffset` with `Z`** and the Power BI template removes the zone on load. Revisit only if the first Power BI test shows wrong hours.
16. **One settings table for exposed views: `ct_config.odata_views`.** Columns: `view` (PK), `kind` (`dimension` | `fact` | `detail`), `date_column` (required for `fact` and `detail`), `key_columns` (JSON list, optional), `enabled`. Every `rv_` and every `dv_` view needs an enabled row to be exposed; `kv_` and `kv__` views need none. `dv_` views that are really fact tables (`dv_task`, `dv_adjustment`, `dv_movement`, `dv_shipment_line`, `dv_receipt_line`, `dv_booking`, `dv_labour_session` and any like them) are `kind = fact`: they get the window rule and the detail scope, not the dimension scope. Seeded insert-only from ct-api; maintained in ct-config. Reason: "dimension" in a view name is not a promise about size, and keys cannot be guessed from column order (every `dv_` view starts with `tenant_id`).
17. **Rate limits are per service.** ct-odata keeps its own in-process counter, so a client's `rate_limit_per_min` applies to `/odata/v1/` and to `/v1/` separately. OData counts pages, so set Power BI clients to 600 or more.

## Service layout

```
ct_odata/
  Dockerfile, requirements.txt, config.py, main.py
  auth.py        Basic + X-API-Key -> ClientContext (copied from ct_query, extended)
  registry.py    API clients from ct-api /api-clients/resolved (copied)
  chclient.py    OData connection (data) and query connection (audit) (copied, two resolvers)
  audit.py       api_audit_log batcher (copied; same columns, test compares them)
  settings.py    ct-api /odata/resolved: tenant, view settings, measure breakdowns
  catalog.py     ReportingCatalog: system.columns + kv__catalog + system.tables -> EDM
  edm.py         CSDL XML and the service document
  filter.py      $filter lexer, parser, SQL translator
  query.py       $select/$orderby/$top/$skip/$count, keyset paging, skiptoken
  check.py       nightly check (python check.py)
  powerbi/       M template, connection notes
  tests/
  README.md
```

HTTP surface:

```
GET /odata/v1/                      service document: the entity sets this client may see
GET /odata/v1/$metadata             CSDL XML (EDM) for the same set
GET /odata/v1/{EntitySet}           rows, with $select $filter $orderby $top $skip $count $skiptoken
GET /odata/v1/{EntitySet}/$count    row count under the same $filter
GET /healthz                        internal only
```

Everything else under `/odata/v1/` returns `404` (unknown set), `405` (POST/PUT/PATCH/DELETE) or `501` (`$expand`, `$search`, `$apply`, `$batch`, single entity by key).

Response headers on every call: `OData-Version: 4.0`, `Content-Type: application/json;odata.metadata=minimal`, gzip when accepted.

Unauthenticated calls return `401` with `WWW-Authenticate: Basic realm="Control Tower"`. That header is what makes Power BI and Excel show the sign-in dialog instead of an error.

## Scopes

New scope strings in `api_clients.scopes`, alongside the existing `dataset:` and `sql`:

| Scope | Grants |
|---|---|
| `odata:measures` | `kv_*` views and the three `kv__` support views |
| `odata:dimensions` | `odata_views` rows with `kind = dimension`, including `dv_calendar`; added by ct-api whenever `odata:measures` is saved |
| `odata:detail:<view>` | one `rv_` or `dv_` fact view |
| `odata:detail:*` | every `detail` and `fact` view |

The service document and `$metadata` list only what the caller's scopes allow. A call to a set outside the scopes returns `403` with the scope name.

New per-client settings, next to `rate_limit_per_min` and `max_result_rows`:

| Column | Default | Meaning |
|---|---|---|
| `odata_page_size` | 10000 | rows per page; `Prefer: odata.maxpagesize` is honoured up to this |
| `max_window_days` | 92 | largest date window allowed on a detail set |
| `tenant_db` | `ct_reporting` | database the entity sets are read from |

`max_result_rows` does not cap an OData pull, because paging handles size. It still caps `ct_query`'s `/v1/datasets` and `/v1/sql`.

## Settings from ct-api

New internal endpoint `GET /api/v1/odata/resolved` (header `X-Internal-Token`, like `/api-clients/resolved`), polled every 60 s:

```json
{
  "clickhouse_user": "ct_odata_reader",
  "tenant_id": 1,
  "tenant_problem": null,
  "views": [{"view": "rv_item_master", "kind": "detail", "date_column": "...", "key_columns": null, "enabled": true}],
  "measures": [{"id": "picks_by_section", "breakdowns": ["section_code"], "warehouse_key": true, "distinct_key": false}]
}
```

`tenant_id` is the tenant the OData connection's user is registered for (`tenant_readers`, which ct-api copies to `ct_admin.tenant_users`). `tenant_problem` is set, and `tenant_id` null, when no OData connection is designated or its user is a service user or unregistered. A failed poll keeps the last good answer, as the client registry does.

The connections themselves come from `GET /api/v1/connections/for-odata/resolved` (data; no fallback) and `GET /api/v1/connections/for-query/resolved` (audit only), both internal.

## Catalog

`ReportingCatalog` reads once a minute:

```sql
SELECT table, name, type, position
FROM system.columns
WHERE database = {db:String}
  AND (table LIKE 'kv\\_%' OR table LIKE 'dv\\_%' OR table LIKE 'rv\\_%')
ORDER BY table, position
```

plus `kv__catalog` for measure descriptions, and for `rv_` sets the sorting key of `ct_master.<table>_current` from `system.tables` (used for the default key and `$orderby`). It joins these with the settings from ct-api. An `rv_` or `dv_` view with no enabled `odata_views` row is not exposed; a row whose view does not exist is reported in `/healthz` `skipped`.

`ct_odata_reader` gets a role `ct_odata_reader_role` with `SELECT` and `dictGet` on `ct_reporting.*`, `SELECT` on `system.columns`, `system.tables` and `system.settings`, and nothing on `ct_master`, `ct_metric` or `ct_events`. Because `ct_reporting` views run as their definer, the reader needs no grant on the tables underneath, only on `system.tables` to read the sorting keys of `ct_master.<t>_current` (metadata, not data). The user, role and settings profile go in `scripts/clickhouse/reporting/reporting_50_roles_grants.sql`; the password is set by hand, never committed.

## Metadata (`$metadata`)

One `EntityType` per view in namespace `ControlTower`, one `EntitySet` per type in the single `EntityContainer`. Type mapping:

| ClickHouse | Edm | Note |
|---|---|---|
| `String`, `FixedString(n)`, `Enum8`, `Enum16`, `LowCardinality(String)` | `Edm.String` | |
| `Int8..Int32`, `UInt8..UInt16` | `Edm.Int32` | |
| `Int64`, `UInt32` | `Edm.Int64` | |
| `UInt64` | `Edm.Int64` in `kv_` sets; `Edm.Decimal(20,0)` in `rv_` and `dv_` sets | `Edm.Int64` overflows above 2^63; the `kv_` views already cast to `Int64` |
| `Int128`, `UInt128`, `Int256`, `UInt256` | `Edm.String` | |
| `Float32`, `Float64` | `Edm.Double` | |
| `Decimal(p,s)` | `Edm.Decimal` with `Precision`/`Scale` | |
| `Bool` | `Edm.Boolean` | |
| `Date`, `Date32` | `Edm.Date` | |
| `DateTime`, `DateTime64(n)` | `Edm.DateTimeOffset` | emitted with `Z`; see "Dates" |
| `UUID` | `Edm.Guid` | |
| `Nullable(T)`, `LowCardinality(Nullable(T))` | as `T`, `Nullable="true"` | |
| `Array`, `Map`, `Tuple`, `Nested`, `IPv4/6`, `JSON` | not exposed | column dropped from the type; logged once per refresh |

Annotations the service emits, so Power Query knows what folds:

- `Org.OData.Core.V1.Description` on each entity type: `display_name — definition` from `kv__catalog` for measures; the `odata_views` kind and date column for the rest.
- `Org.OData.Capabilities.V1.FilterFunctions` with the function list in "Query options".
- `Org.OData.Capabilities.V1.SortRestrictions`, `TopSupported`, `SkipSupported`, `CountRestrictions` all true.
- `Org.OData.Capabilities.V1.FilterRestrictions/RequiredProperties` naming the date column on every detail and fact set. Power Query shows the column as a required filter.

### Keys

Every key includes `tenant_id` when the view has it, so keys stay unique if a later version serves several tenants.

| Group | Key |
|---|---|
| `kv_<id>` | `tenant_id`, `company_code`, `bucket`, the measure's breakdown columns, then `warehouse_key` and `distinct_key` when the view has them (the `GROUP BY` of `ct_api/app/metrics/ddl.py`) |
| `kv__catalog` | `measure_id` |
| `kv__status` | `measure_id` |
| `kv__thresholds` | `metric_id`, `tenant_id`, `company_code`, `warehouse_key`, `effective_from` |
| `dv_calendar` | `calendar_date` |
| other `dv_` | `odata_views.key_columns` (required: a `dv_` row without it is skipped and logged) |
| `rv_<table>` | `odata_views.key_columns` if set, else the sorting key of `ct_master.<table>_current` (which starts with `tenant_id`) |

A key column that is `Nullable` or missing from the view is a build error for that set: the set is skipped and listed in `/healthz` `skipped`. Fix the view or the row, not the service.

### Dates

`kv_*.bucket` is tenant-local wall-clock stored as a zone-less `DateTime`. OData has no zone-less datetime type. The service emits it as `Edm.DateTimeOffset` with a `Z` suffix and the metadata description says "local wall-clock, not UTC". The Power BI template removes the zone on load so the value matches what the DirectQuery path shows. `bucket_date` is `Edm.Date` and needs no conversion; relate it to `dv_calendar[calendar_date]`.

## Query options

| Option | Supported | Translation |
|---|---|---|
| `$select` | yes | column list, validated against the type; the key columns are always fetched for paging and dropped from the payload if not selected |
| `$filter` | subset below | `WHERE` with binds |
| `$orderby` | yes, multiple columns, `asc`/`desc` | `ORDER BY`, then the key columns not already named; default is the key |
| `$top` | yes | `LIMIT`; above `odata_page_size` it is served in pages |
| `$skip` | yes | `OFFSET` (first page only; later pages use `$skiptoken`) |
| `$count` | yes | second query `SELECT count()` with the same `WHERE`; `@odata.count` in the response |
| `$skiptoken` | yes, issued by the service | keyset on the ordering columns |
| `$expand`, `$search`, `$apply`, `$format` other than json | no | `501` |

`$filter` subset:

- Comparisons: `eq ne gt ge lt le`, `in (…)`.
- Logic: `and or not`, parentheses.
- Literals: string (`'…'`, doubled quote escape), integer, decimal, `true false null`, `Edm.Date` (`2026-10-01`), `Edm.DateTimeOffset` (`2026-10-01T00:00:00Z`), `Edm.Guid`.
- Functions: `startswith endswith contains tolower toupper trim length substring indexof year month day hour minute second date time now`.
- Arithmetic: `add sub mul div mod` on numeric columns.

Translation rules: column names are validated against the entity type; every literal is a bind parameter (`%(p1)s`); `contains(c,'x')` becomes `positionUTF8(c, %(p1)s) > 0` (case-sensitive; there is no `positionCaseSensitive`); `startswith` becomes `startsWith`; `tolower` becomes `lowerUTF8`; `year(c)` becomes `toYear(c)`; `date(c)` becomes `toDate(c)`; `null` comparisons become `isNull`/`isNotNull`; `in` becomes `IN (…)` with one bind per value; `now()` is tenant-local now for `kv_` buckets and UTC elsewhere. A `DateTimeOffset` literal compared to a `kv_` `bucket` column is compared as wall-clock: the service strips the offset rather than converting it.

The tenant guard (`tenant_id = %(tenant)s`) is ANDed outside the translated filter, never inside it.

A detail or fact request is checked after parsing: the `$filter` must contain `ge`/`gt` and `le`/`lt` (or `eq`) on the declared date column, ANDed at the top level (a bound under an `or` or `not` does not count), and the span must be within `max_window_days`. `$count` on these sets follows the same rule.

### Paging

The first page is `ORDER BY <ordering columns> LIMIT page_size + 1`. If `page_size + 1` rows come back, the last row is dropped and the ordering values of the last row kept are signed into a `$skiptoken` (HMAC-SHA256 with `ODATA_TOKEN_SECRET`, binding the set name, the normalised query options and the values, so a client cannot forge a token or replay it against another query). The next page adds a keyset condition to the same query.

The keyset condition is written as an expanded `OR` chain (`a > x OR (a = x AND b > y) …`, with `<` for `desc`), not as a tuple comparison, because a tuple comparison with a `NULL` member is `NULL` and silently drops rows. A `Nullable` ordering column is ordered `NULLS LAST` and contributes `isNull(c)` before `c` in both the `ORDER BY` and the chain, with null-safe equality. Because the ordering always ends with the key, it is total and no row is repeated or skipped.

Reason for keyset over offset: ClickHouse `OFFSET` re-reads the skipped rows; keyset does not, and the pages stay consistent if a refresh lands between calls.

### Errors

OData error body on every non-2xx: `{"error": {"code": "...", "message": "..."}}`. Codes: `unauthenticated` (401), `forbidden` (403), `unknown_set` (404), `bad_filter` (400, with the position in the filter text), `bad_token` (400), `window_required` / `window_too_wide` (400, naming the column and the limit), `not_implemented` (501), `rate_limited` (429), `tenant_unset` (503), `query_failed` (504). Every call under `/odata/v1/` is audited (below).

## Audit

ct-odata writes the same `api_audit_log` table as `ct_query`, through the query connection and in its database, with the same columns. `endpoint` is `/odata/v1/<set>` (or `/odata/v1/$metadata`, `/odata/v1/`), `dataset` the set name, `query_text` the generated SQL, `params` the query string, `auth_method` `basic` or `api_key`. Both services run the same `CREATE TABLE IF NOT EXISTS`; a test in `ct_odata/tests` fails if ct-odata's column list differs from `ct_query/audit.py`. Audit failure never fails a request.

## Power BI set-up (what the user does)

1. Get Data → OData feed. URL: `https://<host>/odata/v1`.
2. Sign in with Basic. User name = client name, password = API key.
3. Tick the tables in the navigator. Load.
4. For a `kv_` table, in Power Query change `bucket` with `DateTimeZone.RemoveZone`. The template below does it.
5. For a detail or fact table, add a filter on the date column in Power Query before loading. The filter folds to `$filter`.

Template M for a measure table (shipped as `ct_odata/powerbi/measure_table.pq`):

```m
let
    Source = OData.Feed("https://<host>/odata/v1", null, [Implementation = "2.0"]),
    kv     = Source{[Name = "kv_picks_by_section", Signature = "table"]}[Data],
    local  = Table.TransformColumns(kv, {{"bucket", DateTimeZone.RemoveZone, type datetime}})
in
    local
```

Incremental refresh works: `RangeStart`/`RangeEnd` on `bucket_date` or on the detail set's date column fold to `$filter`. Publish to the Service with no gateway; the source is a public HTTPS endpoint read by a built-in connector.

Excel: Data → Get Data → From Other Sources → From OData Feed. Same URL and sign-in. The user gets the same navigator.

## Changes outside `ct_odata/`

All in the same PR as the service.

| Where | Change |
|---|---|
| `docker-compose.yml` | Service `ct-odata` (build `./ct_odata`, port `8004:8004`, `depends_on: ct-api` healthy, `CT_API_URL`, `CT_INTERNAL_TOKEN`, `ODATA_TOKEN_SECRET`, `ODATA_PUBLIC_URL`, the same local ClickHouse fallback as `ct-query`). Service `ct-api-proxy` (Caddy, config from `./ct_api_proxy`, ports 80/443, `API_PUBLIC_HOST`, a `caddy-data` volume for certificates). |
| `ct_api_proxy/` (new) | `Caddyfile`: `{$API_PUBLIC_HOST}` → `/odata/v1/*` to `ct-odata:8004`, `/v1/*` to `ct-query:8003`, everything else 404; automatic TLS when the host is public, a mounted certificate otherwise (`README.md` says how). Sets `X-Forwarded-Proto`/`-For`/`-Host`. |
| `ct_api/app/schemas/api_client.py` | `validate_scopes` accepts `odata:measures`, `odata:dimensions`, `odata:detail:*`, `odata:detail:<view>` (view name `rv_`/`dv_` + `[a-z0-9_]`); create and update add `odata:dimensions` when `odata:measures` is present. Create/update/response schemas gain `odata_page_size` (1..50,000), `max_window_days` (1..3,660), `tenant_db`. |
| `ct_api/app/models/api_client.py`, alembic `019_odata.py`, startup `ALTER ... ADD COLUMN IF NOT EXISTS` | The three columns with their defaults. |
| `ct_api/app/api/routes/api_clients.py` | `/resolved` returns the three columns. |
| `ct_api/app/models/odata_view.py`, alembic `019_odata.py`, `app/odata/` (seed, routes) | Table `odata_views` (decision 16). CRUD at `/api/v1/odata/views`; `GET /api/v1/odata/views/candidates` lists `rv_`/`dv_` views in `ct_reporting` with their date-typed columns, for the UI; `GET /api/v1/odata/resolved` (internal, above). Seed insert-only at startup: every `dv_` view (dimension or fact, with key and date column) and every `rv_` view whose source feed has an obvious date column (enabled, key from the sorting key); other `rv_` views seeded disabled. The plan lists the seeded rows. |
| `ct_api/app/models/app_setting.py`, `routes/settings.py`, `routes/connections.py` | `ODATA_CH_KEY = "odata_clickhouse_connection_id"`; `GET`/`PUT /api/v1/settings/odata-clickhouse-connection`; internal `GET /api/v1/connections/for-odata/resolved` with no fallback; the "connection in use" check on delete covers it. |
| `ct_api/app/odata/` | A helper that returns the tenant of a ClickHouse user, or why there is none (`ddl.TENANT_SERVICE_USERS`, `tenant_readers`), used by `/odata/resolved`. Internal `POST /api/v1/odata/check` takes ct-odata's nightly result and raises or clears the Beacon alert `odata-catalog-check`, the way `app/tenant_check.py` handles `tenant-scope-check`. |
| `ct_config` Connections page (`useConnectionRoles.ts`, `api/settings.ts`, `ConnectionListPage.tsx`) | An "OData" role picker beside "Query". |
| `ct_config` API Clients page (`src/pages/apiClients`, `src/api/apiClients.ts`, `src/hooks/useApiClients.ts`) | Scope checkboxes Measures / Dimensions (ticked and locked with Measures) / Detail (all, or a multi-select of exposed detail and fact sets); fields page size and max window days; the OData URL and a "Copy Power BI connection" button with the M template filled in. |
| `ct_config` new page **OData views** under Replication | The `odata_views` table: view, kind, date column (picked from the candidates), key columns, enabled. |
| `scripts/clickhouse/reporting/reporting_50_roles_grants.sql` | User `ct_odata_reader` (password set by hand), role `ct_odata_reader_role` (above), settings profile with `max_result_rows` ≥ 50,001 and `readonly = 1`. |
| Operations (no code) | Create the user on Cloud; add it as a connection in ct-config and pick it as the OData connection; register it as a reader of tenant 1 (`PUT /api/v1/tenants/readers/ct_odata_reader`). Set `API_PUBLIC_HOST`, `ODATA_PUBLIC_URL`, `ODATA_TOKEN_SECRET` in `.env`. |
| `CLAUDE.md`, `docs/docker-services.md`, `docs/architecture.md` | The new service, port, proxy and the OData note. |

`ct_query` needs no change.

## Deployment

- `ct-api-proxy` terminates TLS for `API_PUBLIC_HOST` and forwards `/odata/v1/` and `/v1/` only. Nothing from Beacon or ct-config is routed through it.
- ct-odata builds `@odata.context` and `@odata.nextLink` from `ODATA_PUBLIC_URL` when set, else from `X-Forwarded-Proto`/`X-Forwarded-Host`, and takes `source_ip` for the audit row from `X-Forwarded-For` only when the request came from the proxy.
- `/healthz` is not routed by the proxy. `/odata/v1/` and `$metadata` require authentication, so an unauthenticated probe learns nothing but the realm name.

## Operations

- `/healthz`: `{ch, registry_clients, tenant_id, tenant_problem, odata: {entity_sets, last_catalog_refresh, skipped: [...], page_size_ok}}`.
- Nightly check `python check.py` in the container (scheduled by ct-odata itself at `ODATA_CHECK_AT`, 02:45 tenant time), failing when a live `kv_` view is missing from `$metadata`, an entity type has a dropped column, an enabled `odata_views` row is skipped, or the tenant is unset. It posts the result to ct-api (`POST /api/v1/odata/check`), which raises or clears the Beacon alert `odata-catalog-check`, like `tenant-scope-check`.
- Audit rows carry `endpoint = /odata/v1/<set>` so the usage dashboard can split OData from `/v1/` traffic.

## Tests (pytest in `ct_odata/tests`, ClickHouse, registry and ct-api faked as in `ct_query/tests`)

1. `$filter` parser corpus: every supported operator and function, precedence, nested parentheses, string escaping, each literal type, and a reject list (unknown column, unknown function, injection attempts such as `'); DROP`). Assert the generated SQL and the bind dict.
2. Metadata snapshot: a fixed `system.columns` fixture produces a known CSDL file; type mapping table covered one row each; dropped-column, nullable-key, missing-key and missing-`odata_views`-row cases.
3. Keys: `kv_` with and without `warehouse_key`/`distinct_key`; `kv__thresholds`; `dv_` from `key_columns`; `rv_` from the sorting key.
4. Scope matrix: each scope against each group (dimension, fact, detail, measures), service document and `$metadata` filtered the same way as data calls; `odata:measures` alone grants dimensions.
5. Paging: `nextLink` issued and consumed, token tamper and cross-query replay rejected, last page has no link, `$count` matches, a nullable ordering column with NULLs neither repeats nor drops a row.
6. Window rule on detail and fact sets: missing filter, one-sided filter, bound under `or`, 93-day span, 92-day span, `$count` path.
7. Tenancy: guard present on sets with `tenant_id`, absent on `dv_calendar`; `tenant_problem` set → every data call `503 tenant_unset`.
8. Basic auth: good key, bad key, wrong username, missing header returns `WWW-Authenticate`; `X-API-Key` still works.
9. Audit: column list equals `ct_query/audit.py`'s.
10. ct-api: scope validation and auto-added dimensions, `/resolved` fields, `odata_views` CRUD, `/connections/for-odata/resolved` (no fallback), `/odata/resolved` (tenant found, no connection, service user, unregistered), `/odata/check` raising and clearing the alert.
11. Manual: Power BI Desktop navigator lists the sets, loads `kv_` and `dv_calendar`, folds a date filter on an `rv_` set (the audit log shows `$filter`), publishes and refreshes in the Service without a gateway. Excel the same.

## Build order

1. ct-api: `api_clients` columns, scopes, OData connection setting, `odata_views` table, seed, routes, `/odata/resolved`, `/odata/check`; grants file.
2. `ct_odata` skeleton: copied registry, client, audit; Basic auth; settings poll; `/healthz`; compose service.
3. `ReportingCatalog`, keys, `$metadata` and service document.
4. Entity set read with `$select`, `$orderby`, `$top`, `$skip`, keyset paging, `$count`; tenant guard.
5. `$filter` parser and translator; window rule.
6. ct-config: API Clients changes, OData views page.
7. `ct-api-proxy`, hostname and certificate settings, forwarded-header handling.
8. Nightly check, docs (`ct_odata/README.md`, `CLAUDE.md`, `docs/`), Power BI template.
9. Later, separate spec: `$apply` (OData aggregation) so Tableau and Excel pivots can push `groupby`/`aggregate` to ClickHouse; `rh_` history sets; several tenants per deployment; Entra ID.

## Open questions

None. The five questions raised in the first draft were decided on 19 Oct 2026 (decisions 11 to 15). The review of the first draft added decisions 2 (separate service), 10 (tenancy), 16 (`odata_views`) and 17 (rate limits), and corrected the keys.
