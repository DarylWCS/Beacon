# Event ClickHouse Connection — Design

**Date:** 2026-07-15
**Status:** Approved (brainstorm), pending implementation plan
**Scope:** ct-api, ct-event-store, ct-writer, ct_config UI

## Problem

The three services that read/write the shared `ct_events` ClickHouse data take
their ClickHouse target from `CLICKHOUSE_*` env vars that are **hardcoded to the
local `clickhouse` container** in `docker-compose.yml`:

- `ct-event-store-clickhouse` — writes the single `events` table (compose lines ~141–146).
- `ct-writer` — writes the per-event-type routed tables (compose lines ~188–191).
- `ct-api` `/values` reader (`ct_api/app/clickhouse.py`) — reads ClickHouse to
  serve the metrics UI (compose lines ~59–64).

Each block carries the comment *"Hardcoded (not `${...}`) so the cloud values in
`.env` can't override it."* A cloud ClickHouse instance is already configured in
`.env` (`bxjk4dj60o.us-central1.gcp.clickhouse.cloud:8443`, user `ct_ingest`) but
nothing consumes it for the event tables.

The **named-connections** system (UI-managed, encrypted, in the `connections`
table) already backs **ct-batch** (per-feed `source_connection_id` /
`target_connection_id`) and **cdc-service** (`CDC_SOURCE_CONNECTION`). The event
services are **not** consumers of it, so there is no way to point the event tables
at the cloud instance from the UI.

## Goal

Let an operator **designate, in the UI, which named ClickHouse connection stores
the event tables.** The event-store, writer, and `/values` reader all resolve
that one designated connection, so writers and reader can never drift apart.
Moving the event tables to the cloud instance becomes: create/confirm the cloud
`clickhouse` connection (existing Connections screen), then select it as the event
storage connection.

### In scope

- A single UI-designated ClickHouse connection for event storage.
- Wiring event-store, ct-writer, and ct-api's `/values` reader to resolve it,
  with the current `CLICKHOUSE_*` env as a non-breaking fallback.

### Out of scope

- **ct-batch** — already connection-driven per feed; unchanged.
- **Backfilling** existing rows from local ClickHouse to the cloud instance.
  Flipping the designation is a forward cutover, not a data migration.
- **Live re-resolve without restart** — changing the designation takes effect for
  the two workers on restart (see Runtime behavior).
- Rotating the encryption key; per-connection RBAC (already out of scope in the
  named-connections design).

## Chosen approach

**A settings pointer plus an internal "resolve the event connection" endpoint.**
A single key-value setting in `ct_config` points at a `connections.id`. ct-api
owns the setting and the Fernet key; the two worker services resolve the
designated connection over the trusted internal network (token-gated), exactly
like cdc's `dsn_resolver`. ct-api's own `/values` reader resolves it locally
(no HTTP hop) because it already holds the key.

### Rejected alternatives

- **Role flag on the connection row** (`is_event_store` / `role` on
  `connections`). No new table, but a connection row carrying a global singleton
  role is a mixed concern and requires enforcing exactly-one-winner (two flagged
  clickhouse connections would be ambiguous; flipping means clearing the old flag
  as well as setting the new). A pointer is inherently single-valued.
- **Shared env var naming the connection across the three services** (mirroring
  cdc's `CDC_SOURCE_CONNECTION`). Smallest change, but the name would live in
  three compose blocks that must stay in sync — the env-drift problem this design
  exists to avoid.

## Data model

New table `app_settings` in `ct_config` (Alembic migration `009_add_app_settings`):

| Column | Type | Notes |
|---|---|---|
| `key` | String(100) PK | e.g. `event_clickhouse_connection_id` |
| `value` | Text null | the referenced `connections.id`; null = "not designated" |
| `updated_at` | timestamptz | via `TimestampMixin` |

- Plain key-value table; a reusable home for future global singletons. Model at
  `ct_api/app/models/app_setting.py`, following `models/connection.py` style.
- **No FK** to `connections` — keeps the tables decoupled and avoids
  delete-ordering issues; the API validates the target on write and guards delete.
- **No seed / no default row.** Absence of the key means "not designated" →
  services fall back to their `CLICKHOUSE_*` env (the current local behavior).
  First deploy is therefore non-breaking: nothing changes until the connection is
  selected in the UI.

## API surface (ct-api)

New router `app/api/routes/settings.py` at `/api/v1/settings`; schemas in
`app/schemas/app_setting.py`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/settings/event-clickhouse-connection` | UI read. Returns `{connection_id, connection_name, conn_type}`, or `{connection_id: null}` if unset. **No secrets.** |
| PUT | `/settings/event-clickhouse-connection` | UI write. Body `{connection_id}`. Validates the target exists, is `enabled`, and `conn_type == "clickhouse"` (else 422). Upserts the `app_settings` row. Clears the `/values` client cache (see Consumers). |

Extension to `app/api/routes/connections.py`:

| Method | Path | Purpose |
|---|---|---|
| GET | `/connections/for-event-store/resolved` | **Internal**, `X-Internal-Token`-gated, `include_in_schema=False`. Reads the pointer, loads the connection, returns the same resolved shape as `/connections/{id}/resolved` (`{id, name, conn_type, params, secrets}`). 404 if unset; 409 if the pointed-at connection is missing, disabled, or not `clickhouse`. Reuses the existing `_resolved_payload` + internal-token helpers. |

- **Delete guard:** extend the connection `DELETE` handler so deleting the
  currently-designated connection returns 409 with a clear message, mirroring the
  existing "referenced by a feed / CDC config" guard.

## Consumers

### Shared resolver (mirrors `ct_csnx/dsn_resolver.py`)

A small helper (~30 lines) that, given `ct_api_url` + `internal_token`, calls
`GET /connections/for-event-store/resolved` and maps the resolved connection onto
the `CLICKHOUSE_*` attributes the existing `ClickHouseSink` already reads
(`clickhouse_host`, `clickhouse_port`, `clickhouse_user`, `clickhouse_password`,
`clickhouse_database`, `clickhouse_secure`) — the same idea as ct-batch's
`ConnConfig`. Copied into each service (the two workers share no package today).
On any failure (unset pointer, ct-api unreachable, wrong type) it logs a warning
and returns the env-based config unchanged.

### ct-event-store (`ct_event_store/`)

- Config: add `ct_api_url` (`CT_API_URL`) and `internal_token`
  (`CT_INTERNAL_TOKEN`). Compose: add both envs and `depends_on: ct-api
  (service_healthy)`.
- Only relevant when `EVENT_SINK=clickhouse`. At startup, attempt to resolve the
  designated connection and build the ClickHouse config from it; on failure fall
  back to `CLICKHOUSE_*` env and log a warning. The resolved config is then passed
  to `ClickHouseSink` unchanged.

### ct-writer (`ct_writer/`)

- Same resolver. Already has `CT_API_URL` and a 30s refresh loop; add
  `CT_INTERNAL_TOKEN`. Resolve at startup with env fallback.

### ct-api `/values` reader (`ct_api/app/clickhouse.py`)

- Replace the env-only `_get_client()` with one that reads the designated
  connection from the DB and decrypts locally (ct-api holds the Fernet key),
  falling back to `CLICKHOUSE_*` env when the pointer is unset.
- The client is memoized (`@lru_cache`); add cache invalidation so the `PUT`
  settings endpoint clears the cached client and the next `/values` query connects
  to the new target. Env fallback is preserved so tests and the local default keep
  working.

### Runtime behavior

- **Resolve at startup** for event-store and ct-writer. Changing the designation
  takes effect for those two workers after `docker compose restart
  ct-event-store-clickhouse ct-writer`. The ct-api reader picks it up immediately
  via cache-clear on `PUT`.
- Restart-to-apply is chosen deliberately: the designation changes rarely, and a
  live loop that swaps a sink's connection mid-batch adds real complexity for
  little benefit.
- **Cutover semantics:** flipping the pointer to the cloud connection is a forward
  cutover. Events written from that point land in cloud; rows already in the local
  ClickHouse are not copied (backfill is out of scope).

## UI (ct_config)

- An **"Event storage"** panel on the existing Connections page (next to the
  connections it references, rather than a new route).
- A single `<select>` populated from `GET
  /connections?conn_type=clickhouse&enabled=true`, bound to `GET`/`PUT
  /settings/event-clickhouse-connection` via a TanStack Query hook + mutation
  (`lib/api/settings.ts`), following the `batchFeeds` client pattern.
- On save: invalidate the settings query and show an inline note — *"Restart the
  event-store and writer for this to take effect."*
- Empty state (no designation): "Using local default (env)".

## Migration & config

- **Alembic `009_add_app_settings.py`** — schema only: create `app_settings`.
- **compose:** add `CT_API_URL` + `CT_INTERNAL_TOKEN` to `ct-event-store-clickhouse`
  and add `CT_INTERNAL_TOKEN` to `ct-writer` (it already has `CT_API_URL`); add
  `depends_on: ct-api (service_healthy)` to `ct-event-store-clickhouse`. Existing
  `CLICKHOUSE_*` envs stay on all three services as the fallback, so first deploy
  is non-breaking.
- No change to ct-batch or cdc-service compose blocks.

## Testing

- **ct-api:** `app_settings` upsert; `PUT` validation (rejects non-clickhouse,
  disabled, or missing connection); `GET` masking (no secrets);
  `/connections/for-event-store/resolved` returns resolved secrets only with a
  valid token and 404/409 on unset/invalid; delete-guard 409 when the connection
  is designated; `/values` client cache-clear on `PUT`. Style per
  `tests/test_connections_api.py`.
- **ct-event-store:** resolver builds the ClickHouse config from a resolved
  connection; env fallback when the pointer is unset or ct-api is unreachable
  (fake `requests`, per `ct_csnx/tests/test_dsn_resolution.py`).
- **ct-writer:** same resolver behavior.
- **Manual e2e:** confirm a cloud `clickhouse` connection in the UI → select it as
  the event storage connection → restart the two workers → generate an event →
  confirm rows land in the cloud instance and the `/values` UI reads them back.

## Risks / notes

- Decrypted secrets traverse the internal HTTP network to the two workers — same
  trust model as cdc's `/resolved` today, token-gated and off the public schema.
- If ct-api is unreachable at event-store/writer startup, they silently fall back
  to the `CLICKHOUSE_*` env (local). This is the intended safe default, but means
  a cloud designation only takes hold once ct-api is reachable at worker startup.
- `CT_SECRET_KEY` / `CT_INTERNAL_TOKEN` must be present (already required by the
  named-connections deployment).
