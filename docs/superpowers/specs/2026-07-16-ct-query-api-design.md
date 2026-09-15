# CT Query API (`ct_query`) — Design

**Date:** 2026-07-16
**Status:** Approved (brainstorm), pending implementation plan
**Scope:** new `ct_query/` service, ct-api (client CRUD + resolver), ct_config UI, ClickHouse (audit table + read-only user)

## Problem

Event data now lives in ClickHouse (cloud cluster, `ct_events` db) as per-event-type
tables (`<event_type>_raw`, `<event_type>_current`) written by ct-writer. The only
read path is ct-api's thin internal `/values` endpoint, which serves the metrics UI.

External consumers now need access to this data:

- **Power BI** — interactive dashboards; rapid, frequent, small requests; needs low
  latency.
- **anyLogistix** — supply chain simulation; programmatic bulk pulls of large
  tabular datasets during experiment initialization; needs high-throughput formats.

Two new requirements change the game versus a simple reader:

1. **Auditing** — every request must be logged: who, when, what query, how much
   data, how long.
2. **Application-level restriction** — different client applications are allowed
   different slices of the data (table/endpoint allowlists per client).

## Goal

A single, identity-aware read API over the event ClickHouse data that performs
three checks on every request — authentication (which client), authorization
(which datasets/endpoints that client may hit), and auditing (log the request) —
while serving both BI-style small queries and simulation-style bulk pulls
efficiently.

### In scope (v1)

- New FastAPI service `ct_query` (container `ct-query`, port 8003 — 8002 is
  already taken by ct-batch).
- API-key authentication for **all** clients (Power BI included).
- Per-application scopes: dataset allowlists + an `sql` scope for the raw-SQL tier.
- Two query tiers: curated dataset endpoints, and a restricted read-only SQL
  endpoint.
- Streaming CSV/NDJSON/JSON output.
- Audit log written to ClickHouse (`api_audit_log`).
- API-client management: `api_clients` table in ct_config Postgres, ct-api CRUD
  routes, and an "API Clients" page in the ct_config UI.
- Read-only ClickHouse user + designated query connection (defense in depth).

### Out of scope (v1 — explicitly deferred, not dropped)

- **Entra ID / OAuth2 JWTs** — phase 2. The authenticator is built as a chain so
  an Entra JWT validator (issuer/audience/JWKS → scope mapping) slots in without
  touching anything downstream of authentication.
- **Row-level / per-user tenancy** — restriction is per-application only. No
  row filtering by site/user; a client with access to a dataset sees all its rows.
- **API gateway** (Kong/APISIX/Traefik) — auth lives in the service; the client
  contract (`X-API-Key`, later `Authorization: Bearer`) is gateway-compatible so
  one can be inserted later with zero client changes.
- **Usage/analytics dashboard** over the audit log — the data model supports it;
  building the dashboard is later work.
- Distributed rate limiting (v1 is a single instance; in-process limiter is
  sufficient).

## Decisions made during brainstorm

| Fork | Decision |
|---|---|
| Query surface | **Both, tiered** — curated endpoints + restricted SQL endpoint |
| Tenancy model | **Per-application only** (scope allowlists; no row-level filters) |
| Gateway | **None in v1**; auth middleware in-service, gateway-ready contract |
| Power BI auth v1 | **API keys for all clients**; Entra ID is phase 2 |
| Key management | **Config UI screen** (like Connections), backed by ct-api CRUD |
| Language | **Python/FastAPI** — matches repo stack; heavy lifting happens inside ClickHouse, the API streams bytes through |

## Architecture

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

ct-query is stateless: clients/scopes and the ClickHouse target are resolved from
ct-api over the trusted internal docker network, exactly like ct-writer and
ct-event-store resolve the event-storage connection today.

## Components

### 1. Authentication — authenticator chain

- v1 chain has one link: **API key**. `X-API-Key` header → SHA-256 hash →
  client record lookup (constant-time compare on the hash).
- Client records are fetched from ct-api (internal token-gated endpoint) and
  cached in-process with a short TTL (~60 s), so revocation takes effect within
  a minute without restarting ct-query.
- The chain produces a normalized `ClientContext { client_id, name, scopes,
  limits }`; nothing downstream knows or cares which link authenticated.
- Phase 2 adds an Entra JWT link (validate issuer/audience/signature via JWKS,
  map app-role claims to the same scope strings).

### 2. Client & scope model

New table **`api_clients`** in ct_config Postgres (Alembic migration in ct_api,
same ownership pattern as `connections`):

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `name` | text, unique | e.g. `anylogistix`, `powerbi-exec-dash` |
| `description` | text | |
| `enabled` | bool | soft kill-switch |
| `key_prefix` | text | first 8 chars of the key, for display/identification |
| `key_hash` | text | SHA-256 of the full key; full key shown exactly once at creation |
| `scopes` | JSONB list | `dataset:<name>`, `dataset:*`, `sql` |
| `rate_limit_per_min` | int | per-client request budget |
| `max_result_rows` | int | per-query row cap |
| `created_at`, `revoked_at`, `last_used_at` | timestamps | `last_used_at` updated lazily (batched) |

Scope semantics:

- `dataset:<name>` — may call that curated dataset, and may reference its
  underlying table in the SQL tier.
- `dataset:*` — all datasets.
- `sql` — may call `POST /v1/sql` (table access still bounded by `dataset:` scopes).

### 3. Tier 1 — curated dataset endpoints

- `GET /v1/datasets` — lists datasets visible to the calling token (name, columns,
  types, description).
- `GET /v1/datasets/{name}` — parameterized read:
  - `from` / `to` — timestamp range on the dataset's time column
  - `limit` + `offset` pagination (v1; keyset cursors deferred — bulk pulls
    should use the streaming CSV/NDJSON path, which needs no pagination)
  - `columns=` projection
  - simple equality filters on declared columns (`?employee_code=DJF`)
  - `order_by=`

Datasets come from two sources:

1. **Auto-derived** — every routed event type yields `<event_type>_raw` and
   `<event_type>_current` datasets automatically; schema is read from the
   event-type config / ClickHouse. Zero maintenance as event types are added.
2. **Defined** — named SQL templates with declared, typed parameters (joins,
   aggregates — e.g. a network-optimization input set for anyLogistix). Stored in
   ct_config Postgres so the UI can manage them later; v1 ships the mechanism and
   a small seed set.

All tier-1 SQL is built from vetted templates with bound parameters — user input
is never interpolated into SQL text.

### 4. Tier 2 — restricted SQL endpoint

`POST /v1/sql` (requires `sql` scope). Body: `{ "query": "...", "format": "..." }`.

Enforcement layers:

1. **Parse-level** (sqlglot, ClickHouse dialect):
   - must parse as exactly **one SELECT** statement;
   - reject DDL/DML, `INTO OUTFILE`, `SETTINGS` clauses, table functions
     (`url`, `file`, `remote`, ...), and system tables;
   - every referenced table must resolve to a dataset in the token's allowed set;
   - enforce/inject a `LIMIT` no greater than the client's `max_result_rows`.
2. **Database-level** (defense in depth): queries execute as a dedicated
   **read-only ClickHouse user** (`readonly = 1`, `max_execution_time`,
   `max_result_rows`/`max_result_bytes` quotas) created on the cloud cluster.
   Even if the validator misses something exotic, the DB user cannot write and
   cannot run away with the cluster.

### 5. Connection resolution

- The read-only user is stored as a new named connection (existing Connections
  screen) and designated via a new app-setting pointer
  **`query_clickhouse_connection_id`** — same mechanism as the event-storage
  pointer (`app_settings` + token-gated resolve endpoint on ct-api).
- If the pointer is unset, ct-query falls back to the designated **event**
  connection so first boot is never blocked; the health endpoint reports which
  connection is in use (and warns when falling back to a writable user).

### 6. Formats & the bulk path

- `?format=json|ndjson|csv` (or `Accept` header); JSON (`{meta, data}` envelope)
  is the default.
- CSV and NDJSON are **streamed straight through from ClickHouse's HTTP
  interface** (`FORMAT CSVWithNames` / `JSONEachRow`) — the API never
  materializes or re-parses large result sets in Python, so a multi-GB
  anyLogistix pull costs the middleware almost nothing.
- gzip via standard content negotiation.
- Power BI consumes JSON/CSV via `Web.Contents` with the API key in a header.

### 7. Auditing

- Middleware captures every request (success and failure): timestamp, `client_id`,
  client name, auth method, endpoint/dataset, full query text + SQL hash,
  parameters, rows returned, bytes sent, `duration_ms`, HTTP status, error class,
  source IP.
- An async in-process batcher flushes rows to ClickHouse table
  **`api_audit_log`** (MergeTree, `ORDER BY (timestamp)`, monthly partitions) on
  the designated connection — self-contained analytics loop; a usage dashboard
  can be built on it later with the existing `/values` machinery.
- Audit failure never fails the request (log-and-continue); buffer health is
  surfaced on `/healthz`.
- Structured stdout logs remain for `docker compose logs`.

### 8. Error handling, limits, health

- `401` missing/unknown/revoked key · `403` valid key, out-of-scope ·
  `429` per-client rate limit (in-process token bucket) · `400` validator
  rejection **with the reason** · `504` ClickHouse timeout. All outcomes audit.
- Per-client `rate_limit_per_min` and `max_result_rows` from the client record;
  ClickHouse user quotas as backstop.
- `GET /healthz` (no auth): liveness, ClickHouse reachability, audit-buffer
  status, which connection is resolved.

### 9. Config UI — "API Clients" page

New page in ct_config (patterned on Connections):

- List: name, key prefix, scopes, enabled/revoked status, last-used.
- Create dialog: name/description, scope picker (dataset multi-select with
  wildcard, "SQL access" toggle), rate/row limits → key displayed **once** with
  copy button.
- Edit scopes/limits; disable; revoke (irreversible; new key = new create).
- Backed by ct-api routes (`/api/clients`), which is also where key generation
  and hashing live.

### 10. Testing

pytest per repo convention, ClickHouse and ct-api faked at the client boundary
(like ct_writer's tests):

- authenticator chain: hashing, revocation, TTL cache expiry, disabled clients;
- scope enforcement matrix (each tier × each scope shape);
- **SQL validator accept/reject corpus** — the deepest test set (multi-statement,
  DDL, table functions, system tables, unauthorized tables, limit injection);
- audit batcher (batching, flush-on-shutdown, failure isolation);
- format streaming and pagination;
- ct-api side: client CRUD, key generation/hash, resolver endpoint.

## Build order (implementation plan will detail)

1. `ct_query` service skeleton: FastAPI app, compose wiring, key-auth middleware
   against a stubbed client source, auto-derived datasets, audit batcher +
   `api_audit_log` table.
2. `api_clients` migration + ct-api CRUD + internal resolve endpoint; ct-query
   switches from stub to live resolver.
3. SQL tier: sqlglot validator + read-only ClickHouse user + query-connection
   pointer.
4. Formats/streaming passthrough + rate/row limits.
5. Config UI "API Clients" page.
6. *(Phase 2, separate effort)*: Entra ID JWT authenticator link, usage dashboard
   over `api_audit_log`, gateway if ever needed.
