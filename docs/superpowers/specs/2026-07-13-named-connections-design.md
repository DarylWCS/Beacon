# Named Connections — Design

**Date:** 2026-07-13
**Status:** Approved (brainstorm), pending implementation plan
**Scope:** ct-api, ct-batch, cdc-service, ct_config UI

## Problem

Today, database connection details are not managed as data — they are spread
across code defaults and `docker-compose.yml`:

- **DB2** — the full DSN, including a **plaintext password**, is hardcoded in
  `docker-compose.yml` for `cdc-service` (line ~97) and `ct-batch` (line ~239).
- **Cloud SQL Postgres** — instance/user baked as code defaults in
  `ct_api/app/config.py` and `ct_batch/config.py`; password via `${DB_PASSWORD}`.
- **ClickHouse / Snowflake** — credentials injected per service via env in compose.

A batch feed selects a **bare type** (`source_type` / `target_type`, e.g. `db2`,
`clickhouse`) and the runner resolves the actual host/credentials from a single
global env-based `Config`. Consequently there is exactly one connection of each
type for the whole service, connection changes require editing compose +
redeploying, and credentials live in git.

## Goal

Let an operator **define connections in the UI**, store them (with encrypted
secrets) in the `ct_config` database, and have extracts **reference a connection
by name** instead of a bare database type. A connection bundles the driver type
plus its host/credentials; feeds keep their per-feed "what to read/write" config.

### In scope

- Batch feed extracts: source (DB2) and sinks (Postgres / Snowflake / ClickHouse).
- CDC service: its DB2 source connection.
- A Connections admin screen in `ct_config`, including a "Test connection" action.
- One-time seed of `*-default` connections from current env values, with existing
  feeds auto-repointed.

### Out of scope (v1)

- Rotating the encryption key; per-connection RBAC.
- Externalizing ct-api's own bootstrap `ct_config` Postgres connection (it is
  required to *read* the connections table, so it necessarily stays env-based).
- The event simulator (`simulate/`), which only talks to Redis.
- Local-decrypt hardening (see "Rejected — Approach B").

## Chosen architecture (Approach A)

ct-api owns connections and the encryption key; consumers fetch **decrypted**
connection params over the trusted internal docker network; operations that
actually open a DB2/Snowflake connection (test, discover, extract) run in
`ct-batch`, which is the only service with those drivers.

Rationale: matches the established pattern (ct-api = config plane, `ct_config` =
the single admin UI, worker services pull config over HTTP), keeps the Fernet key
in exactly one service, and reuses ct-batch's existing driver code for
test/discover through a thin proxy.

### Rejected alternatives

- **Approach B — shared key, each service decrypts locally.** Plaintext never
  crosses the wire, but the key must be distributed to ct-api + ct-batch + cdc
  (wider blast radius) and every consumer needs crypto code. Marginal gain: the
  internal network already carries `DB_PASSWORD` via env. Reconsider only if that
  network stops being trusted.
- **Approach C — connections owned by ct-batch.** Keeps all driver code in one
  service but fragments admin across two UIs/APIs (feeds are configured through
  ct-api + `ct_config` today) and still leaves cdc needing access.

## Data model

New table `connections` in `ct_config` (Alembic migration `008_add_connections`):

| Column | Type | Notes |
|---|---|---|
| `id` | String(50) PK | uuid (`gen_uuid`), consistent with other models |
| `name` | String(100) UNIQUE | the name feeds/CDC reference, e.g. `db2-prod` |
| `description` | Text null | |
| `conn_type` | String(50) | `db2` \| `postgres` \| `snowflake` \| `clickhouse` |
| `params` | JSONB | **non-secret** params (host, port, user, database, …) |
| `secrets_encrypted` | Text null | Fernet-encrypted JSON of the **secret** params |
| `enabled` | Boolean | default true |
| `created_at` / `updated_at` | timestamptz | via `TimestampMixin` |

CHECK constraint on `conn_type` restricting to the four known values.

### Per-type param/secret split

Defined by a typed spec (used by both API validation and the UI form renderer):

| `conn_type` | params | secrets |
|---|---|---|
| `db2` | `host, port, database, user` | `password` |
| `postgres` | `instance, db, user` | `password` |
| `clickhouse` | `host, port, user, database, secure` | `password` |
| `snowflake` | `account, user, warehouse, role, database, private_key_path` | `passphrase` (optional) |

Snowflake's private key stays a **file path** mounted into the container (not
stored in the DB), so the existing Snowflake sink key-loading is untouched; only
the passphrase is a stored secret. Pragmatic v1 compromise for the least-used sink.

### Feed changes (`batch_feeds`)

- Add nullable FKs `source_connection_id` and `target_connection_id`
  → `connections.id`.
- `source_type` / `target_type` are **kept as derived mirrors** of the referenced
  connection's `conn_type`, so downstream code that reads them (runner registries,
  `config_snapshot`) is unaffected and the migration is purely additive.
- `source_config` / `target_config` retain their current role: *what to
  read/write* (schema/table/where, target database) — never credentials.

## Secret handling

- `ct_api/app/crypto.py` wraps `cryptography.fernet.Fernet`, keyed by
  `CT_SECRET_KEY` (env; base64 32-byte key). On write, ct-api encrypts the secrets
  dict → `secrets_encrypted`.
- **UI reads never return secrets.** List/detail responses return `params` plus a
  `has_secret` boolean per secret field, so the editor shows `•••• (set)` and only
  re-encrypts when the user types a new value; an omitted/blank secret on PATCH
  preserves the stored one.
- **Consumer reads** (ct-batch, cdc) use a separate internal endpoint returning
  decrypted secrets (see API).
- The Fernet key lives **only in ct-api**. ct-batch/cdc receive already-decrypted
  params for the duration of a call.

## API surface (ct-api)

Router `app/api/routes/connections.py` at `/api/v1/connections`:

| Method | Path | Purpose |
|---|---|---|
| GET | `/connections` | List; params + `has_secret` flags, no secrets. Filters `?enabled=`, `?conn_type=`. |
| GET | `/connections/{id}` | Single, masked. |
| POST | `/connections` | Create; secrets encrypted on write. |
| PATCH | `/connections/{id}` | Update; blank/omitted secret preserves existing. |
| DELETE | `/connections/{id}` | 409 if referenced by any feed or CDC config. |
| GET | `/connections/{id}/resolved` | **Internal**: params + decrypted secrets. Also `/connections/by-name/{name}/resolved` for cdc. |

- `/resolved` is gated by an `X-Internal-Token` header (env `CT_INTERNAL_TOKEN`)
  and excluded from the public OpenAPI schema. It is the only endpoint that emits
  plaintext secrets, served only over the internal docker network.
- **Test/discover run in ct-batch, not ct-api.** The UI already reaches ct-batch
  through the existing `/batch` proxy, and ct-batch already fetches config from
  ct-api — so ct-batch owns `POST /connections/test` and `POST /connections/discover`.
  Each accepts either a saved `connection_id` (ct-batch fetches `/resolved` from
  ct-api) or an inline `{conn_type, params, secrets}` body (for testing an unsaved
  form). ct-batch performs the real connect; for DB2, `test` reports "connected,
  N tables visible in schema". This keeps the dependency direction worker→api and
  never sends secrets to the browser.
- Schemas in `app/schemas/connection.py` use a discriminated union on `conn_type`.

## Consumers

### ct-batch

- `feed_loader.py`: `BatchFeed` gains `source_connection_id` /
  `target_connection_id`. The loader resolves referenced connections via
  `/connections/{id}/resolved`, caching them (a `ConnectionCache` keyed by id) and
  refreshing on the existing interval.
- `runner.py` (~lines 158–159): instead of passing the global `self._config` to
  the registries, pass a per-connection config:
  ```python
  source = SOURCE_REGISTRY.create(conn.conn_type, ConnConfig(conn))
  sink   = SINK_REGISTRY.create(target_conn.conn_type, ConnConfig(target_conn))
  ```
- `ConnConfig` is an adapter mapping a resolved connection to the **same attribute
  names** the sinks/source already read off `Config` (`db2_dsn`, `clickhouse_host`,
  `clickhouse_password`, `db_password`, `snowflake_account`, …), so the driver
  bodies barely change and the diff stays small.
- `config_snapshot` per run additionally records the connection name + id (never
  secrets), for audit.
- The global env `Config` remains only as the seed source and fallback; once feeds
  are repointed it is unused for source/sink credentials.

### cdc-service

- New env `CDC_SOURCE_CONNECTION` (a connection **name**). `ct_csnx/config.py`
  keeps `DB2_DSN` as fallback.
- At startup and each `MAPPING_REFRESH_INTERVAL_S`, if `CDC_SOURCE_CONNECTION` is
  set, the service fetches `/connections/by-name/{name}/resolved` and builds its
  DB2 DSN from the params, replacing the env DSN. If ct-api is unreachable it
  keeps the last-known / fallback DSN (cdc already tolerates ct-api being down).
- Only the DB2 **source** is externalized; Redis output is unchanged.

## UI (ct_config)

React 19 + TanStack Query + Tailwind, mirroring `components/batchFeeds/`.

- **Connections list** (`pages/connections/`): table (name, type badge,
  host/instance summary, enabled, last-tested result); New / Edit / Delete (Delete
  disabled with tooltip when referenced).
- **Connection editor** (`components/connections/ConnectionForm.tsx`): pick
  `conn_type` first → fields render from the per-type spec; secret fields are
  password inputs showing `•••• (set)` when `has_secret`; a **Test connection**
  button calls `/connections/{id}/test` (dry test for unsaved forms) and shows
  `{ok, detail}` inline. Zod schema + `toPayload.ts` follow the batch-feed pattern.
- **Batch Feed form** (`components/batchFeeds/BatchFeedForm.tsx`): source-type /
  target-type selectors become **connection pickers** filtered to the valid role;
  the bare type shows as a read-only derived badge; introspect/discover resolves
  columns through the selected connection.
- **API client**: `lib/api/connections.ts` + query hooks, following `batchFeeds`.

## Migration, seeding & config

- **Alembic `008_add_connections.py`** — schema only: create `connections`; add
  the two nullable FKs to `batch_feeds`.
- **Seed as an idempotent ct-api startup task** (not in Alembic, because it needs
  env values + the Fernet key), guarded by "only if no connections exist":
  - `db2-default` from `DB2_DSN` (parse `HOSTNAME/PORT/DATABASE/UID/PWD`).
  - `postgres-default` from `CLOUD_SQL_INSTANCE` / `DB_USER` / `DB_PASSWORD` /
    `DB_DATA_NAME`.
  - `clickhouse-default` from `CLICKHOUSE_*`.
  - `snowflake-default` from `SNOWFLAKE_*` **only if** `SNOWFLAKE_ACCOUNT` is set.
  - Then repoint: `source_connection_id` → `db2-default`; `target_connection_id`
    → the `*-default` matching each feed's current `target_type`.
- **compose / env:** add `CT_SECRET_KEY` and `CT_INTERNAL_TOKEN` to ct-api,
  ct-batch, cdc-service (documented in `.env`, not committed). Existing
  `DB2_DSN` / `CLICKHOUSE_*` / `DB_*` / `SNOWFLAKE_*` envs stay for the one-time
  seed + fallback, so first deploy is non-breaking.
- **Follow-up (noted, not in v1):** once connections are the source of truth,
  strip the plaintext DB2 DSN from `docker-compose.yml`.

## Testing

- **ct-api:** `crypto.py` round-trip + wrong-key failure; connection CRUD +
  masking (secrets never in responses); PATCH secret-preserve; delete-guard;
  discriminated-union validation per type. Style per `tests/test_batch_feed_schema.py`.
- **ct-batch:** `ConnConfig` maps each `conn_type` to the attributes each sink
  expects; runner uses the resolved connection; test endpoint returns ok/error
  with fake drivers (per `test_clickhouse_sink.py`).
- **cdc:** DSN built from a resolved connection; env fallback when ct-api is down.
- **UI:** per-type field rendering, secret masking, connection pickers on the feed
  form.
- **Manual e2e:** create connection in UI → Test → point a feed at it → run →
  rows land.

## Risks / notes

- Decrypted secrets traverse the internal HTTP network (same trust model as
  today's feed config and env-injected `DB_PASSWORD`). Token-gated and off the
  public schema; Approach B is the hardening path if that ever changes.
- `CT_SECRET_KEY` must be present and stable before the seed runs; losing it makes
  stored secrets unrecoverable (must be re-entered). Document in `.env` setup.
- The bootstrap `ct_config` Postgres connection is intentionally never a managed
  connection.
