# ct-odata

OData v4 read service over ClickHouse `ct_reporting`, for Power BI's and Excel's built-in
OData connector: the reporting views appear as a list of tables, typed, with filters
folded into ClickHouse and large tables paged, behind an API key. No driver, no gateway,
no ClickHouse login per analyst.

Design: `docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md`.
Plan and build notes: `docs/superpowers/plans/2026-10-19-control-tower-odata-api.md`.
Power BI / Excel how-to: `powerbi/README.md`.

## Where it runs

| | |
|---|---|
| Compose service | `ct-odata`, port 8004 on `127.0.0.1` only |
| Public address | `https://<API_PUBLIC_HOST>/odata/v1` through `ct-api-proxy` (`ct_api_proxy/README.md`) |
| Health (internal) | `GET http://localhost:8004/healthz` |
| Nightly check | `ODATA_CHECK_AT` (02:45 tenant time); now: `docker compose exec ct-odata python check.py` |

## Endpoints

```
GET /odata/v1/                     service document: the tables this client may see
GET /odata/v1/$metadata            CSDL XML for the same tables
GET /odata/v1/{table}              rows: $select $filter $orderby $top $skip $count $skiptoken
GET /odata/v1/{table}/$count       row count under the same $filter
```

Everything else is `404`, `405` (writes) or `501` (`$expand`, `$search`, `$apply`, `$batch`,
reading one entity by key). Errors are OData error bodies, `{"error": {"code", "message"}}`.

**Sign-in.** HTTP Basic: user name = API client name, password = API key (`X-API-Key` also
works). A missing or bad login is `401` with `WWW-Authenticate: Basic realm="Control Tower"`,
which is what makes Power BI ask for credentials. API clients are managed in ct-config.

**Scopes** (ct-config → API Clients): `odata:measures` (the `kv_` tables and
`kv__catalog` / `kv__status` / `kv__thresholds` / `kv__metrics`), `odata:dimensions` (added with measures),
`odata:detail:*` or `odata:detail:<table>` (fact `dv_` views and `rv_` replica tables).
Per client: `odata_page_size` (10,000), `max_window_days` (92), `rate_limit_per_min`
(counts pages; this service keeps its own count, apart from ct-query's).

## How it decides what to serve

- **Tenant.** Data is read through the **OData connection** (ct-config → Connections), whose
  ClickHouse user must be a reader registered to one tenant (`ct_odata_reader`,
  `PUT /api/v1/tenants/readers/ct_odata_reader`). The tenant row policy limits every view to
  it, and every query on a table with `tenant_id` also filters on it. A service account
  (`default`, `ct_ai`, ...) or an unregistered user means no data: `503 tenant_unset`.
- **Tables.** `kv_` measure views whose measure exists in ct-api, plus every `rv_` / `dv_`
  view with an enabled row in **OData Views** (ct-config; table `ct_config.odata_views`):
  kind (dimension / fact / detail), date column, key. Refreshed every minute from
  `system.columns`, `kv__catalog` and the `ct_master.<t>_current` sorting keys.
- **Keys.** `kv_`: `tenant_id, company_code, bucket`, the breakdowns, then `warehouse_key` /
  `distinct_key` (the view's GROUP BY, from ct-api). `rv_`: the replica table's sorting key.
  `dv_`: the key on its OData Views row. A missing or nullable key column skips the table
  (`/healthz` `skipped`, and the nightly check raises the Beacon alert `odata-catalog-check`).
- **Types.** ClickHouse → Edm as in the spec; `UInt64` is `Edm.Decimal(20,0)` outside `kv_`;
  date-times are sent as ClickHouse shows them with a `Z` (a `kv_` `bucket` is the
  tenant's wall-clock: remove the zone in Power Query).
- **Date window.** A fact table, and a detail table with a date column, needs `$filter`
  bounds on that column (ge/gt and le/lt, or eq), as top-level `and` terms, at most
  `max_window_days` apart. A preview (`$top` ≤ 1,000, no `$skip`) needs none. A detail
  table with no date column on its OData Views row is read whole (reference tables, which
  have no business date; choose this for small tables -- the page shows row counts).
- **Paging.** Pages of `odata_page_size` (or `Prefer: odata.maxpagesize`), keyset on the
  ordering columns plus the key, `@odata.nextLink` with a signed `$skiptoken`
  (`ODATA_TOKEN_SECRET`; unset = a random secret, so tokens die on restart).
- **Audit.** Every `/odata/v1/` call is a row in `api_audit_log` (the query connection's
  database, the same table as ct-query): client, sign-in method, endpoint, query string,
  generated SQL, rows, status, caller address.

## Settings (environment)

| Variable | Default | |
|---|---|---|
| `CT_API_URL`, `CT_INTERNAL_TOKEN` | | ct-api and its internal token |
| `ODATA_PUBLIC_URL` | from the request | base of `@odata.context` / `nextLink` |
| `ODATA_TRUST_PROXY` | `false` (`true` in compose) | believe `X-Forwarded-*` |
| `ODATA_TOKEN_SECRET` | random | signs `$skiptoken` |
| `ODATA_CHECK_AT` | `02:45` | nightly check, tenant time; blank = off |
| `SETTINGS_REFRESH_INTERVAL_S` / `CATALOG_REFRESH_INTERVAL_S` / `CLIENT_REFRESH_INTERVAL_S` | 60 / 60 / 30 | |
| `QUERY_TIMEOUT_S` | 120 | ClickHouse `max_execution_time` |
| `CLICKHOUSE_*` | | fallback for the **audit** connection only |

## Code

| File | |
|---|---|
| `main.py` | app factory, error handling, audit middleware, routes, `/healthz` |
| `auth.py` | Basic / X-API-Key sign-in, scopes, rate limit |
| `settings.py` | tenant, OData Views rows and measure keys from ct-api `/odata/resolved` |
| `chclient.py` | the data (OData) and audit (query) ClickHouse connections |
| `catalog.py` | entity sets, keys, type mapping |
| `edm.py` | service document and `$metadata` |
| `read.py`, `query.py`, `tokens.py` | reading a table: options, SQL, paging tokens, JSON values |
| `odata_filter.py` | `$filter` parser, translator, date-window rule |
| `check.py` | nightly catalogue check |
| `registry.py`, `audit.py` | copied from ct_query (keep `audit.COLUMNS` identical; a test checks) |

## Tests

```bash
cd ct_odata
python -m venv .venv && .venv/Scripts/activate && pip install -r requirements.txt
python -m pytest
```

No ClickHouse or ct-api needed: both are faked (`tests/fakes.py`).
