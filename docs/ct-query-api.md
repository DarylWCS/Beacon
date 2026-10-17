# CT Query API (`ct-query`)

External, identity-aware read API over the event data in ClickHouse. It exists
so BI and simulation tools (Power BI, anyLogistix) can pull Control Tower event
data directly, without touching the internal `/values` endpoint that the
metrics UI uses, and without giving any client raw ClickHouse credentials.

## Overview + architecture

```
[ Power BI ]     --(X-API-Key)--\
                                 >-- [ ct-query :8003 ] --(read-only user)--> [ ClickHouse cloud ]
[ anyLogistix ]  --(X-API-Key)--/          |    \
                                           |     \--(audit batch)--> ClickHouse api_audit_log
                                           |
                              (internal, token-gated HTTP)
                                           |
                                     [ ct-api :8001 ] ---> ct_config Postgres (api_clients, app_settings)
```

`ct-query` is a stateless FastAPI service (container `ct-query`, port `8003`).
On startup, and then on a background refresh loop, it pulls its own
configuration from `ct-api` over the internal docker network (the same
resolve-at-boot pattern `ct-writer` and `ct-event-store` use for their
ClickHouse target):

- **API clients** — `GET /api-clients/resolved` on ct-api, refreshed every
  `CLIENT_REFRESH_INTERVAL_S` (default 30s). Revoking or disabling a client in
  the UI takes effect on the next refresh, no restart required.
- **Dataset catalog** — `GET /event-types` + `GET /api-datasets` on ct-api,
  refreshed every `CATALOG_REFRESH_INTERVAL_S` (default 60s). New event types
  automatically get raw/current datasets without any ct-query change.
- **ClickHouse target** — resolved once at startup from
  `GET /connections/for-query/resolved` on ct-api (the UI-designated
  *query* connection; falls back server-side to the designated *event*
  connection, then to `ct-query`'s own `CLICKHOUSE_*` env vars if neither
  resolves).

Every request to a `/v1/*` route runs through three checks, in order:
**authentication** (which client, via API key), **authorization** (which
datasets/scopes that client is allowed), and **auditing** (every call —
success or failure — is logged to ClickHouse). Two query tiers sit behind
those checks:

- **Tier 1 — curated datasets**: parameterized reads of vetted templates,
  safe by construction (no user SQL).
- **Tier 2 — restricted SQL**: a single read-only `SELECT` validated by a
  parser-level guard, then executed as a dedicated read-only ClickHouse user.

## Authentication

Every request (including from Power BI) must send:

```
X-API-Key: ctq_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

Keys are opaque tokens with the prefix `ctq_`. ct-query never stores or sees
the plaintext key after issuance — it hashes the header value with SHA-256 and
looks up the client by that hash.

Keys are created and revoked from the Config UI's **API Clients** page
(`http://localhost:5178/api-clients`, sidebar item "API Clients"), which is
backed by `ct-api`'s `/api/v1/api-clients` CRUD routes:

- **Create** a client: pick a name, description, scopes, rate limit, and max
  result rows. The full key (`ctq_...`) is displayed **exactly once**, at
  creation time, with a copy button — the UI only ever shows `key_prefix`
  (first 12 chars) afterward. If it's lost, rotate the key (see
  [Ops runbook](#ops-runbook) below).
- **Edit** scopes/limits or disable a client (soft kill-switch, reversible).
- **Revoke** a client — irreversible; the key stops working within one
  `CLIENT_REFRESH_INTERVAL_S` window (up to ~30s), even though ct-query
  caches the client list in-process.

Missing, unknown, or revoked keys get `401`.

### Getting a key via the API directly (equivalent to the UI)

```bash
curl -s -X POST http://localhost:8001/api/v1/api-clients \
  -H "Content-Type: application/json" \
  -d '{"name":"smoke","scopes":["dataset:*","sql"]}'
# => {"id": "...", "name": "smoke", ..., "api_key": "ctq_...."}  <- capture api_key once
```

## Scopes reference

A client's `scopes` list (JSON array) controls what it may do:

| Scope | Grants |
|---|---|
| `dataset:<name>` | Read that one dataset via Tier 1 (`GET /v1/datasets/{name}`), and reference its underlying table in Tier 2 SQL. |
| `dataset:*` | All datasets (current and future — no need to update scopes when new event types are added). |
| `sql` | Call `POST /v1/sql` (Tier 2). Table access is still bounded by the client's `dataset:` scopes — `sql` alone does not widen table access. |

`GET /v1/datasets` and `GET /v1/datasets/{name}` only ever show/return datasets
the caller's scopes permit; datasets outside scope are invisible rather than
`403` (an unlisted `{name}` still yields `403`, not `404`, since the dataset
does exist — see [Error codes](#error-codes)).

## Tier 1 — curated datasets

### `GET /v1/datasets`

Lists datasets visible to the calling token: name, kind, description, and
declared columns (with ClickHouse types).

```bash
curl -s http://localhost:8003/v1/datasets -H "X-API-Key: $KEY"
```

```json
[
  {
    "name": "task_completed_raw",
    "kind": "raw",
    "description": "Raw events for task_completed",
    "columns": [
      {"name": "event_id", "type": "String"},
      {"name": "timestamp", "type": "DateTime64(3)"},
      {"name": "source", "type": "String"},
      {"name": "task_id", "type": "Float64"},
      {"name": "employee_code", "type": "String"},
      {"name": "ingested_at", "type": "DateTime"}
    ],
    "params": []
  }
]
```

Datasets come from two sources, merged into one catalog:

1. **Auto-derived** — every event type routed through ct-writer yields
   `<event_type_slug>_raw` (always) and `<event_type_slug>_current` (only if
   the event type has `enable_current_table` set). Slugging matches
   `ct_writer/schema.py` exactly, so the dataset name always matches the real
   ClickHouse table name. Zero maintenance as event types are added.
2. **Defined** — named SQL templates with declared, typed parameters, stored
   in `ct_config` Postgres (`api_datasets` table, managed via ct-api's
   `/api/v1/api-datasets` CRUD — joins/aggregates that don't map to a single
   event type, e.g. a network-optimization input set for anyLogistix). A
   defined dataset whose name collides with an auto-derived one is skipped
   (logged as a warning) rather than overwriting it.

### `GET /v1/datasets/{name}`

Parameterized read. Query parameters:

| Param | Meaning |
|---|---|
| `from` | Inclusive lower bound on the dataset's time column (`timestamp` for `_raw`, `version` for `_current`). |
| `to` | Exclusive upper bound on the time column. |
| `columns` | Comma-separated column projection (must be a subset of declared columns). |
| `order_by` | Column to sort by (defaults to the time column). |
| `limit` | Row cap; clamped to the client's `max_result_rows`. |
| `offset` | Row offset for pagination. |
| `<column>=<value>` | Equality filter on any declared column (e.g. `?employee_code=DJF`). |
| `format` | `json` (default), `csv`, or `ndjson` — see [Formats](#formats). |

Auto-derived (`raw`/`current`) datasets build `SELECT ... FROM ... WHERE ...
ORDER BY ... LIMIT ... OFFSET ...` from the allowlisted column names; defined
datasets wrap their stored SQL template as `SELECT * FROM (<template>) LIMIT
... OFFSET ...` after validating any declared parameters. In both cases every
value travels as a ClickHouse bind parameter — user input is never
string-interpolated into SQL text. Unknown columns/params return `400`.

```bash
curl -s "http://localhost:8003/v1/datasets/task_completed_raw?limit=5" -H "X-API-Key: $KEY"
```

```json
{
  "meta": {"name": "task_completed_raw", "row_count": 5},
  "data": [
    {"event_id": "...", "timestamp": "2026-07-16T13:24:55.000", "source": "csnx.scwt_task",
     "task_id": 110249212, "employee_code": "DJF", "ingested_at": "2026-07-16T13:25:01"}
  ]
}
```

Both endpoints require the token to have `dataset:<name>` (or `dataset:*`)
scope for that specific dataset; a dataset that exists but is out of scope
returns `403`, a dataset name that doesn't exist at all returns `404`.

## Tier 2 — restricted SQL

`POST /v1/sql` — requires the `sql` scope.

```json
{ "query": "SELECT count() FROM task_completed_raw", "format": "json" }
```

```bash
curl -s -X POST http://localhost:8003/v1/sql -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT count() FROM task_completed_raw"}'
```

Enforcement is two layers deep (defense in depth):

1. **Parse-level validator** (`sqlguard.py`, `sqlglot` with the ClickHouse
   dialect). The query must parse as **exactly one `SELECT` statement**.
   Rejected (all `400`, with the reason in the response body):
   - anything that isn't a single `SELECT` (DDL, DML, multiple statements);
   - a `SETTINGS` clause anywhere, including in subqueries;
   - `INTO OUTFILE`;
   - any table under `system.*` or `information_schema.*`;
   - any table not in the caller's allowed dataset set (`dataset:` scopes,
     resolved against the same auto-derived + defined catalog as Tier 1);
   - ClickHouse table functions that reach outside the database when used as
     a table source — `url`, `file`, `remote`, `remoteSecure`, `s3`,
     `s3Cluster`, `hdfs`, `azureBlobStorage`, `mysql`, `postgresql`, `jdbc`,
     `odbc`, `mongodb`, `executable`, `input`, `merge`, `cluster`,
     `clusterAllReplicas`, `generateRandom`, `numbers`, `zeros`;
   - `LIMIT ... BY ...` (caps rows per group, not in total — can't be
     positively bounded, so it's rejected rather than silently rewritten).

     A `LIMIT` is injected if absent, or clamped down if the client supplied
     one above their `max_result_rows`; a `LIMIT` under the cap is left alone.
2. **Database-level** (backstop): the validated query executes as the
   dedicated read-only ClickHouse user described in the
   [Ops runbook](#ops-runbook) — narrow `GRANT`s, not the `readonly` setting,
   are the actual enforcement here. Even a validator gap can't write data or
   read outside `ct_events`.

```bash
# expect 400 — outside the allowed table set and under system.*
curl -s -X POST http://localhost:8003/v1/sql -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT * FROM system.users"}'
```

## Formats

`?format=` (or the equivalent `Accept` header) on both Tier 1 and Tier 2
endpoints:

| Format | ClickHouse `FORMAT` | Content-Type | Notes |
|---|---|---|---|
| `json` (default) | — | `application/json` | `{meta, data}` envelope; materialized in Python (results go through `ch.query`). |
| `csv` | `CSVWithNames` | `text/csv; charset=utf-8` | Streamed. |
| `ndjson` | `JSONEachRow` | `application/x-ndjson` | Streamed, one JSON object per line. |

CSV and NDJSON are streamed straight through from ClickHouse's HTTP interface
(`raw_stream`) — the middleware never materializes or re-parses the result set
in Python, so a multi-GB anyLogistix pull costs the service almost nothing.
Because these are true streams, the response size and row count aren't known
to the audit middleware at completion time (see [Audit log](#audit-log)).

Responses are gzip'd automatically for any client that sends
`Accept-Encoding: gzip` (`GZipMiddleware`, threshold 1KB) — no query-string
flag needed.

## Consumption recipes

### Power BI

Power BI Desktop → **Get Data → Web**, or in the Power Query editor:

```m
let
    Source = Json.Document(
        Web.Contents(
            "http://localhost:8003/v1/datasets/task_completed_raw",
            [
                Query = [#"limit"="5000", #"from"="2026-07-01T00:00:00Z"],
                Headers = [#"X-API-Key"="ctq_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"]
            ]
        )
    ),
    data = Source[data],
    tbl = Table.FromRecords(data)
in
    tbl
```

Use a dedicated, narrowly-scoped client per dashboard (`dataset:<name>` scopes
only — no `sql`, no `dataset:*`) and a modest `rate_limit_per_min`, since
interactive dashboards issue frequent, small refresh queries.

### anyLogistix

anyLogistix's bulk import step points at the CSV endpoint URL directly (with
the API key as a request header configured in its HTTP data-source settings):

```
GET http://localhost:8003/v1/datasets/task_completed_raw?format=csv&from=2026-01-01T00:00:00Z&limit=5000000
X-API-Key: ctq_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

Or, for a joined/aggregated input set, the SQL tier with `format=csv`:

```bash
curl -s -X POST "http://localhost:8003/v1/sql?format=csv" -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT * FROM task_completed_raw WHERE timestamp >= '\''2026-01-01'\''"}'
```

Give simulation clients a high `max_result_rows` and `rate_limit_per_min`
tuned to "a handful of bulk pulls per run", not per-second interactive load.

## Error codes

| Status | Meaning | Example cause |
|---|---|---|
| `401` | Missing, unknown, or revoked API key | No `X-API-Key` header; key not (or no longer) in the client registry. |
| `403` | Valid key, but out of scope | Calling `/v1/sql` without the `sql` scope; requesting a dataset the token doesn't have `dataset:<name>`/`dataset:*` for. |
| `429` | Per-client rate limit exceeded | More than `rate_limit_per_min` requests in the current fixed one-minute window (in-process token bucket; resets every minute). |
| `400` | Bad request / SQL validator rejection | Unknown query param or column (Tier 1); any of the SQL guard rejections in [Tier 2](#tier-2--restricted-sql), with the reason in the response body; unknown `format`. |
| `404` | Dataset name not found in the catalog at all | `GET /v1/datasets/does_not_exist`. |
| `504` | ClickHouse query failed or timed out | Cluster unreachable, query exceeds `max_execution_time`, or another ClickHouse-side error executing an already-validated query. |

Every one of these outcomes — including 400/401/403/429/504 — is written to
the audit log, not just successes.

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8003/v1/datasets   # -> 401
```

## Audit log

Every `/v1/*` request (not `/healthz`) is captured by an in-process
middleware and appended to an in-memory buffer; a daemon thread flushes
batches to ClickHouse every `AUDIT_FLUSH_INTERVAL_S` (default 5s) into table
**`api_audit_log`**:

```sql
CREATE TABLE IF NOT EXISTS ct_events.api_audit_log (
    timestamp DateTime64(3),
    client_id String,
    client_name LowCardinality(String),
    auth_method LowCardinality(String),
    endpoint LowCardinality(String),
    dataset String,
    query_text String,
    params String,
    rows_returned UInt64,
    bytes_sent UInt64,
    duration_ms UInt32,
    status UInt16,
    error_class LowCardinality(String),
    source_ip String
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (timestamp)
```

The 14 columns (`ct_query/audit.py:COLUMNS`):

| Column | Meaning |
|---|---|
| `timestamp` | When the request was recorded (UTC). |
| `client_id` | The authenticated client's id, or empty if auth never succeeded. |
| `client_name` | The client's display name. |
| `auth_method` | `"api_key"` today; reserved for the phase-2 Entra JWT link. |
| `endpoint` | Request path, e.g. `/v1/datasets/task_completed_raw`. |
| `dataset` | Path parameter `name` for Tier 1 calls; empty for `/v1/sql`. |
| `query_text` | For Tier 2, the raw submitted SQL (`request.state.audit_query`); empty for Tier 1. |
| `params` | JSON-encoded query-string parameters. |
| `rows_returned` | Row count of the response. |
| `bytes_sent` | Response payload size. |
| `duration_ms` | Wall-clock request duration. |
| `status` | HTTP status code. |
| `error_class` | Exception class name if the request raised, else empty. |
| `source_ip` | Client socket address as seen by ct-query. |

The table is created automatically (`CREATE TABLE IF NOT EXISTS`) the first
time the audit buffer starts, using whichever ClickHouse user ct-query is
running as; if that user lacks `CREATE TABLE`, pre-create it with an admin
user (see [Ops runbook](#ops-runbook)) before flipping the connection over to
the restricted read-only user. Audit failures are logged and the batch is
dropped — a broken audit path never fails the underlying request; buffer
health (`pending`/`dropped`/`flushed` counts) is surfaced on `GET /healthz`.

**Known simplification (documented, not a bug):** the current middleware
always records `rows_returned=0` and `bytes_sent=0` for every request,
including non-streamed Tier 1/Tier 2 JSON responses where the row count is
in fact known to the handler — this wasn't wired through to the audit
middleware in v1. Treat `rows_returned`/`bytes_sent` as unreliable until a
follow-up closes that gap; `status`, `duration_ms`, `client_id`, `endpoint`,
and `query_text` are all populated correctly today.

### Sample usage query

Top clients by request count over the last 7 days:

```sql
SELECT client_name,
       count() AS requests,
       countIf(status >= 400) AS errors,
       avg(duration_ms) AS avg_ms
FROM ct_events.api_audit_log
WHERE timestamp >= now() - INTERVAL 7 DAY
GROUP BY client_name
ORDER BY requests DESC
LIMIT 20
```

## Ops runbook

### 1. Create the read-only ClickHouse user

Run against the cloud ClickHouse cluster (`clickhouse-client` or the cloud SQL
console) with a generated password:

```sql
CREATE USER IF NOT EXISTS ct_readonly IDENTIFIED BY '<generated-password>'
SETTINGS readonly = 0,
         max_execution_time = 120,
         max_result_rows = 5000000,
         max_result_bytes = 2000000000;
GRANT SELECT ON ct_events.* TO ct_readonly;
-- the audit writer uses this same resolved connection, so ct-query needs
-- INSERT on exactly one table:
GRANT INSERT ON ct_events.api_audit_log TO ct_readonly;
```

> **Corrected from the original design:** `readonly = 1` as a *user setting*
> blocks `INSERT` outright, which would also block the audit writer — so the
> user is created with `readonly = 0` instead, and the narrow `GRANT`s above
> (SELECT on `ct_events.*`, INSERT on `api_audit_log` only — nothing else) are
> what actually enforces "read-only in practice." Verify the effective grants
> with:
>
> ```sql
> SHOW GRANTS FOR ct_readonly;
> ```
>
> If `api_audit_log` doesn't exist yet, `CREATE TABLE IF NOT EXISTS` from
> `ct_readonly` will fail (it has no `CREATE` grant) — create the table once
> with an admin user first (DDL above), then point ct-query at `ct_readonly`.

### 2. Designate the query connection

In the Config UI: **Connections → New → clickhouse**, name it
`clickhouse-readonly`, fill in host/port/database of the cloud cluster and
`ct_readonly` + its password, `secure=true`. Then point ct-query at it:

```bash
curl -X PUT http://localhost:8001/api/v1/settings/query-clickhouse-connection \
  -H "Content-Type: application/json" -d '{"connection_id": "<id from UI>"}'
docker compose restart ct-query
```

Unlike the event-storage connection, changing the query connection does
**not** hot-reload a running ct-query — it's resolved once at startup
(`ChClient.resolve()`), so the `docker compose restart ct-query` step is
required. If the pointer is unset, ct-query falls back to the designated
*event* connection so first boot is never blocked (see
[Important Notes in `CLAUDE.md`](../CLAUDE.md#important-notes)); `GET
/healthz` reports which connection is actually in use.

### 3. Key rotation

There's no in-place "rotate" endpoint — a key can't be un-hashed or recovered.
Rotation is:

1. Create a new client (new name, or same name with a suffix) with the same
   scopes/limits as the one being rotated — capture the new key.
2. Update the consuming application (Power BI dataset credentials, anyLogistix
   connector config, etc.) to use the new key.
3. Revoke the old client: `POST /api/v1/api-clients/{client_id}/revoke`
   (or the Revoke action in the UI). This is irreversible and takes effect on
   the next client-registry refresh (≤ `CLIENT_REFRESH_INTERVAL_S`, default
   30s).

### End-to-end smoke test

```bash
docker compose up -d --build

# 1. create a client
curl -s -X POST http://localhost:8001/api/v1/api-clients \
  -H "Content-Type: application/json" \
  -d '{"name":"smoke","scopes":["dataset:*","sql"]}'
# capture .api_key from the response as $KEY

# 2. list datasets
curl -s http://localhost:8003/v1/datasets -H "X-API-Key: $KEY"

# 3. tier-1 JSON + CSV
curl -s "http://localhost:8003/v1/datasets/task_completed_raw?limit=5" -H "X-API-Key: $KEY"
curl -s "http://localhost:8003/v1/datasets/task_completed_raw?limit=5&format=csv" -H "X-API-Key: $KEY"

# 4. tier-2 SQL (allowed + rejected)
curl -s -X POST http://localhost:8003/v1/sql -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT count() FROM task_completed_raw"}'
curl -s -X POST http://localhost:8003/v1/sql -H "X-API-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"query":"SELECT * FROM system.users"}'          # expect 400

# 5. auth failures
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8003/v1/datasets   # 401

# 6. audit rows landed
# query ClickHouse directly:
# SELECT client_name, endpoint, status FROM ct_events.api_audit_log ORDER BY timestamp DESC LIMIT 10

# 7. health
curl -s http://localhost:8003/healthz
```

Expected: every step returns the documented status, and the audit table shows
one row per `/v1/*` call including the 400/401s.
