# Power BI and Excel with the Control Tower OData feed

The feed is **Import mode**: a report holds a copy and refreshes on demand in Desktop, or on
a schedule in the Service (8 a day on Pro, 48 on Premium/Fabric), with no gateway. Reports
that must be live stay on the ClickHouseWCS DirectQuery connector; the table and column
names are the same on both, so a report can move between them.

## Connect

1. Get Data → **OData feed**. URL: the one ct-config shows on **API Clients** (locally
   `https://localhost/odata/v1`, or `http://localhost:8004/odata/v1` without the proxy).
2. Sign in with **Basic**: user name = the API client's name, password = its API key.
3. Tick tables in the navigator. Every table can be previewed (first 100 rows).

Excel: Data → Get Data → From Other Sources → **From OData Feed**, same URL and sign-in.

## What you see

| Tables | Scope on the API client | Notes |
|---|---|---|
| `kv_<measure>`, `kv__catalog`, `kv__status`, `kv__thresholds`, `kv__metrics` | Measures | Measure values per bucket and breakdown; catalogue, freshness, thresholds and metric formulas |
| `dv_*` dimensions, `dv_calendar` | Dimensions (comes with Measures) | Read whole |
| `dv_*` fact views, `rv_*` replica tables | Detail (all, or chosen tables) | Filtered on their date column, at most the client's max window (92 days by default); `rv_` reference tables without a date column (OData Views says "read whole") load whole |

Relate `kv_*[bucket_date]` to `dv_calendar[calendar_date]` and `kv_*[warehouse_key]` to
`dv_warehouse[warehouse_key]`.

## Templates

- `measure_table.pq` -- a measure table, with `bucket` turned into local time
  (`DateTimeZone.RemoveZone`): it is the warehouse's wall-clock sent with a `Z`.
- `detail_table.pq` -- a fact or detail table filtered on `RangeStart`/`RangeEnd`, ready for
  incremental refresh. The filter folds into `$filter`; check the API audit log
  (`api_audit_log`, `endpoint = /odata/v1/<table>`) to see it reach ClickHouse.

ct-config → API Clients → **Copy Power BI connection** copies the measure template with
the service address filled in.

## When something fails

| Message | Meaning |
|---|---|
| sign-in box keeps coming back | wrong client name or key, or the client is disabled / revoked |
| `window_required` | a fact/detail table loaded without a date filter on its date column |
| `window_too_wide` | the date filter spans more days than the client's max window |
| `forbidden` | the API client lacks the scope for that table |
| `tenant_unset` | the service is set up without a tenant reader: see ct-config → Connections → OData API |
| `bad_filter` | a Power Query step produced a filter the service does not support; it names the position |
