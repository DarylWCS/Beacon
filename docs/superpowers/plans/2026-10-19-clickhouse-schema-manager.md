# ClickHouse Schema Manager — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Work on branch `feat/schema-manager`, cut from `main` at `579b63f` on 19 Oct 2026, after the OData PR (#54, alembic `019_odata`) merged; this plan's migration is `020`. One PR per phase, each targeting `main` ("merge after #N" when a phase lands before the previous one has merged). **Stop for review at the end of every phase.**

**Goal:** A Schema area in ct-config, backed by ct-api, that holds the design of record for every ClickHouse object, versions changes through Houseplant migrations, deploys them to any registered ClickHouse server, checks servers for drift every night, and is where the assistant's catalogue text is edited.

**Spec:** `docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md`. D1–D7 refer to its decisions; P1–P16 are decisions made while planning, below.

**Architecture:** New package `ct_api/app/schema/` (registry, introspection, check, Houseplant runner, generators, bootstrap, snapshot), routes under `/api/v1/schema/`, six pages under `ct_config/src/pages/schema/`. Houseplant runs as a subprocess from its own virtualenv in the ct-api image, with `cwd = /app/clickhouse` (the repo's `clickhouse/` folder mounted read-write). Generated-object DDL moves into ct-api generators; hand-object DDL moves into one file per object under `clickhouse/schema/`.

---

## Decisions D1–D7 (the spec's defaults, taken as given)

| # | Taken |
|---|---|
| D1 | One Houseplant project, `CLICKHOUSE_DB=ct_admin`; every object name in SQL fully qualified. Ledger is `ct_admin.schema_migrations` on every server. |
| D2 | Copy the writers' DDL builders into ct-api with parity tests. The writers keep their copies; switching them to the API is a later change. |
| D3 | Drift = hash of normalised `SHOW CREATE` after apply, plus comparison with the reference target. Try `formatQuery` in Phase 1; adopt it in addition only if ≥ 90 % of hand objects match. |
| D4 | The tool writes files into the mounted `clickhouse/` folder; the developer commits. |
| D5 | Approval by the same user is allowed; the `schema_admin` role exists from day one (see P5 for how, given ct-api has no auth). |
| D6 | Catalogue rows are per estate: only the reference target is catalogued; other targets share the rows. Bootstrap does **not** run `ai_catalog_bootstrap` against a new target. |
| D7 | `development` = the compose `clickhouse` container; `test` = ClickHouse Cloud `eel0w2zdr2` (today's data server and the reference target); `production` = the customer's server when it exists. |

---

## Checked against the code on 2026-10-19 (main `579b63f`, OData merged) — where the spec is wrong or silent

1. **The glossary already lives in Postgres.** `ai_glossary` (`app/models/ai_catalog.py:128`: `term, expansion, definition, see_also, verified, search_text`) is written insert-only by `ai_catalog_bootstrap.py` from `glossary.yaml`, and the assistant already reads the table (`app/ai/agent.py:129`, `prompt.render_glossary`). **Do not create `catalog_glossary`** (spec "Data"). The Glossary page edits `ai_glossary`; Phase 4 adds an `aliases` column to it if wanted (P11).
2. **`domains.yaml` is not a list of domains with tables.** It is an *ordered*, first-match-wins list of table-name glob patterns → domain, plus a `hidden` pattern list. Order matters across domains (`*adj_reason*` → inventory must precede `*task*`). The spec's `catalog_domains(name, description, tables[])` cannot hold that. P12 replaces it.
3. **The replica DDL builders are in `ct_replica_writer/schema.py`** (`build_raw_ddl`, `build_current_ddl`, `build_add_column`, `build_add_meta_column`, `meta_defs`), not `sinks.py`. `sinks.py` `_Sink._ensure` holds only the order (database → table → drift ALTERs → views). `build_raw_ddl` already emits `TTL toDateTime(_commit_ts) + INTERVAL n MONTH` when `feed.retention_months` is set.
4. **Event objects are three per type, not one.** `ct_writer/schema.py` builds `ct_events.<type>_raw`, `<type>_current` and `<type>_current_mv` (`build_create_current_table_sql`, `build_current_mv_sql`). The `events.py` generator covers all three.
5. **Tenant-scope DDL is mostly in ct-api already.** `app/metrics/ddl.py` has `build_tenant_policy_ddl` and `TENANT_POLICY_NAME`; `app/metrics/tenant_scope.py` has the check SQL. Only step 70's `ADMIN_SQL` (`ct_admin` database, `tenant_users`, `tenant_of_user` dictionary, grants, `ct_tenant_reader` profile) lives in the script. That part is hand objects, not a generator (P8).
6. **There is no ClickHouse `ct_config` database.** All ten dictionaries source ClickHouse (`ct_master.v_*`, `ct_plan.parameter_values`). The spec's seven databases are wrong. The real set is `ct_admin, ct_master, ct_reporting, ct_metric, ct_events, ct_plan` and `ct` (the `scwt_pallet` daily snapshot). Phase 1 reads `system.databases` on Cloud and fixes the list in `app/schema/registry.py` (P2).
7. **`ddl/05_base_tables_capture.sql` is not in the repo.** It was superseded and lives outside git (reporting README, "Superseded files"). `invariants.sql` is written fresh; its checks come from the spec's list and `reporting_95_source_check.sql`.
8. **`docs/architecture.md` has no Section 15.** Add a new section, "How ClickHouse objects are created".
9. **ct-api has no authentication.** `app/atlas/deps.py` `current_user()` returns `"maya"`, and ct-config sends no identity. `created_by`/`approved_by` and a `schema_admin` role need a stand-in (P5).
10. **The ct-api container has no `clickhouse/` folder, no git and no `.git`.** "The change shows the git diff" and "`down` = the last file text from git" cannot work as written. The change stores each object's before and after text, and the diff is computed in Python (P6).
11. **Connections are HTTP.** `connections.params` for ClickHouse hold the HTTP port (8443 Cloud, 8123 local). Houseplant needs the native port. `CLICKHOUSE_SECURE=true` forces 9440, which suits Cloud. The compose container is `clickhouse:9000`, not secure (P3).
12. **User passwords cannot go through migrations.** `clickhouse/access/*.sql` carry local-default passwords and comments saying to swap in the `.env` value on Cloud. Users are created by bootstrap with passwords from env, never by Houseplant (P9).
13. **Settings profiles are missing from `<kind>`** (`ct_odata_profile` in step 50, `ct_tenant_reader` in step 70). Add the kind `settings_profile`.
14. **Cloud's `SHOW CREATE` differs from the container's** (`SharedReplacingMergeTree(...)`, replica paths, UUIDs, default settings). Comparing one target's hash with the reference target's would flag every table on the container. The hash is taken over a normalised text (P7), and the reference comparison is used only for the day-one baseline of the *same* server class.
15. **Latest alembic** on `main` is `019_odata`. This plan's migration is `020_schema_manager`, `down_revision = "019_odata"`. The OData merge also added a step 50 role and the `ct_odata_reader` user (created by hand with a password); both are hand objects under `_server/` (P9, P10).

### Houseplant 0.2.5, read from the source (corrections to the spec's "Houseplant facts")

Checked on 2026-10-19; 0.2.5 is the latest on PyPI. The wheel was unpacked under the session scratchpad and read, not installed.

- **`migrate:up VERSION` applies only that one version.** It does not apply everything up to it. A plain `migrate` applies every pending file in filename (string) order. The version comes from the file name (text before the first `_`). The YAML `version:` and `name:` keys are ignored.
- **`migrate:down VERSION` does not target that version.** It always rolls back the latest active version, and does nothing if that version is lower than VERSION. **If the latest has an empty `down`, it warns and rolls back the next older one instead.** The runner therefore checks that the change is the latest active version before calling it, and the validator refuses an empty `down` (P4).
- **Failures can exit 0.** "Version not found", "'table' field is required", "No migrations found", already applied, and an empty `up` ("Empty migration", which is not recorded) all return 0. SQL errors are raw `clickhouse_driver` tracebacks with a non-zero exit. **The runner judges success by the ledger**, read before and after, never by the exit code.
- **No transaction.** Statements run in order, and the migration is recorded only after all of them succeed. A half-failed migration leaves its earlier statements applied and unrecorded, and a re-run starts from the first statement again. The validator warns on any statement that is not idempotent (`CREATE` without `IF NOT EXISTS`/`OR REPLACE`, `ADD COLUMN` without `IF NOT EXISTS`, `DROP` without `IF EXISTS`).
- **`db:schema:load` marks every file applied and re-activates rolled-back versions.** It is used once, on an empty ledger, for the baseline (Task 2.2). After that, a version is marked directly with `INSERT INTO ct_admin.schema_migrations`.
- **`{table}` is the only placeholder in `down`.** `up` also gets `table_definition`, `table_settings`, `sink_table`, `view_definition` and `view_query` when present; the tool never writes those keys. There is no `{cluster}`. `table` must be non-empty and is also matched by `update_schema`. The tool sets it to the first object's qualified name.
- **`update_schema` overwrites `ch/schema.sql`** after `migrate:up VERSION` and after each `migrate:down`. That is harmless; `clickhouse/ch/schema.sql` goes in `.gitignore`.
- **Environment it reads:** `CLICKHOUSE_HOST` (a `host:port` value is split on `:`), `_PORT` (default 9000), `_DB`, `_USER`, `_PASSWORD`, `_SECURE` (forces 9440), `_VERIFY` (**default off**, so set it to `true` for Cloud), `_CLUSTER` (never set), `HOUSEPLANT_ENV`, `VERSION`. It also calls `load_dotenv(cwd/.env)`, so `clickhouse/` must never hold a `.env`.
- **Secrets in output:** Typer's pretty tracebacks can print locals, password included. Set `_TYPER_STANDARD_TRACEBACK=1`, and scrub the password from captured output before storing it. Set `PYTHONIOENCODING=utf-8`, because the output contains ✓ ✨ ⚠.
- **Permissions:** every mark runs `OPTIMIZE TABLE schema_migrations FINAL`, so the migrating user needs `OPTIMIZE` on `ct_admin`.
- **Dependencies:** `clickhouse-driver<0.3`, `pyyaml<6.1`, `typer<0.15`, `python-dotenv<1.1`. These pins would hold back ct-api's own `python-dotenv`/`pyyaml`, so Houseplant goes in **its own venv** (`/opt/houseplant`) in the image (P1).

---

## Planning decisions

| # | Decision |
|---|---|
| P1 | Houseplant 0.2.5 is pinned in its own venv at `/opt/houseplant` in the ct-api image and run as `/opt/houseplant/bin/houseplant <cmd>`. `ct_api/requirements.txt` gains nothing for it (`pyyaml` is already there); the tool's YAML writer and validator use ct-api's `pyyaml`. |
| P2 | Managed databases: `SCHEMA_DATABASES = ("ct_admin", "ct_master", "ct_reporting", "ct_metric", "ct_events", "ct_plan", "ct")`, confirmed against `system.databases` on Cloud in Task 1.2. Anything else (`system`, `default`, `INFORMATION_SCHEMA`) is ignored. |
| P3 | Houseplant connection from a `connections` row: host from `params.host`; `CLICKHOUSE_SECURE`/`_VERIFY` = `params.secure`; port = `params.native_port` if set, else 9440 when secure, else 9000. `native_port` is a new optional ClickHouse field in `connections_spec.py`. The user is the connection's user. On Cloud that is `default`; in the container `ct` needs `OPTIMIZE` and DDL on all seven databases, which `clickhouse/users.d/ct-user.xml` already gives (checked in Task 2.1). |
| P4 | Rollback is offered only when the change's version is the latest active version on that target, and only when every environment section has a non-empty `down`. The validator refuses an empty `down` with the message "write a down, or a no-op `SELECT 1`". |
| P5 | Identity until ct-api has auth: ct-config asks once for a name (stored in `localStorage`) and sends it as `X-CT-User`. `app/schema/auth.py` has `actor(request)` and `can_approve(actor, change)`. `can_approve` allows the author when the actor is listed in `CT_SCHEMA_ADMINS` (env, comma-separated; this is the `schema_admin` role, D5) and otherwise requires someone else. One file to replace when real auth lands. |
| P6 | `schema_changes.objects` holds per object `{object_id, action, before_sql, after_sql, up: {development, production}, down: {...}, note}`. `before_sql` is the file text when the object joined the change, or `SHOW CREATE` on the reference target for an object with no file. The diff shown is `difflib.unified_diff(before, after)` plus the YAML file. "Last file text from git" becomes `before_sql`. |
| P7 | `normalise_ddl(text)`: collapse whitespace; strip `UUID '…'`; rewrite `Shared(\w*)MergeTree('…','…'[, args])` → `\1MergeTree([args])`; drop `SETTINGS index_granularity = 8192` (the default); drop the `DEFINER = …` user name when it equals the connecting user. `live_ddl_hash = sha256(normalise_ddl(SHOW CREATE))[:16]`. The normaliser and its rules are unit-tested with real Cloud and container `SHOW CREATE` samples captured in Task 1.2. |
| P8 | `ct_admin.tenant_users`, `ct_admin.tenant_of_user`, the grants and `ct_tenant_reader` are **hand objects** (they do not vary with configuration). The `tenant_scope.py` generator emits only the per-table row policies, one per tenant table, derived from the generated tables plus the hand `ct_plan` tables. |
| P9 | Users (`ct_metric_builder`, `ct_ai`, `ct_odata_reader`) are hand files with `IDENTIFIED WITH sha256_password BY '{password}'`. They are applied only by bootstrap step 2 and by `POST targets/{id}/users`, which substitute the password from env (`CLICKHOUSE_BUILDER_PASSWORD`, `CLICKHOUSE_AI_PASSWORD`, `CLICKHOUSE_ODATA_PASSWORD`). Never through Houseplant, never in a snapshot (the snapshot carries `-- CREATE USER …: set the password by hand`). |
| P10 | Hand object file names: `clickhouse/schema/<database>/<kind>/<name>.sql`. Roles, users, settings profiles and grants are server-level, so they use `_server` as the database (`clickhouse/schema/_server/role/ct_powerbi_reader.sql`). Grants are one file per grantee (`_server/grant/ct_metric_builder.sql`, several `GRANT` statements; the one exception to "one statement per file"). |
| P11 | Glossary: keep `ai_glossary`. Phase 4 adds `aliases JSON default []` and `updated_by`. The page edits `expansion`, `definition`, `see_also`, `aliases`, `verified`. |
| P12 | Domains: two new tables. `catalog_domains(name PK, description, verified, updated_by, updated_at)` and `catalog_domain_patterns(id, position, pattern, domain NULL, hidden bool)`, where `hidden = true` rows are the `hidden:` list. Seeded insert-only from `domains.yaml`. `ai_catalog_bootstrap.py` and `catalog_rules.pick_domain`/`is_hidden` read them via ct-api (`GET /schema/catalog/domains`), with the YAML as a fallback only when ct-api is unreachable. |
| P13 | Statement splitting: Houseplant splits on every `;`. The validator rejects any `;` inside a quoted string, a backtick identifier or a comment. The tool writes one statement per line group with `;\n` between them and never writes comments into `up`/`down`. |
| P14 | Generated objects are registered in `schema_objects` lazily: on every build (measure, budget/parameter ensure, feed save) and in full by `POST /schema/registry/sync` (also run at startup, bounded like the other startup steps). `origin_ref` + `generator` identify them; `ddl_file` is NULL. A generated object whose origin is gone (feed deleted, measure dropped) gets `retired_at`; it is reported as *extra*, not dropped. |
| P15 | SSE: apply, bootstrap and check stream `log`, `step`, `done` and `error` events through `app/api/sse.py` `sse_response`. Each run also writes `schema_apply_runs`, so a dropped stream loses nothing. |
| P16 | Concurrency: one schema operation per target at a time. A Postgres advisory lock is keyed on `hashtext('schema:'||target_id)`. A second apply, bootstrap or check gets a 409 naming the running one. |

---

## Phase 1 — registry, targets, check (read-only)

**Acceptance (spec):** the Overview shows the Cloud server with 0 missing and N extra (the extras listed); the `_raw` tables without a TTL flagged by the invariant (119 expected; the real count is recorded); a hand edit to one `dv_` view on Cloud flagged as drifted the next morning.

### Task 1.1 — Alembic `020_schema_manager` and models
- [x] `ct_api/alembic/versions/020_schema_manager.py`: `schema_objects`, `schema_targets`, `schema_object_state`, `schema_changes`, `schema_apply_runs`, `schema_releases`, `catalog_domains`, `catalog_domain_patterns` (P12) as in the spec, plus:
  - `schema_objects`: unique `(database, name, kind)`; `id` is the text `"<database>.<name>"` (`"_server.<name>"` for server objects), so `depends_on` reads naturally.
  - `schema_targets`: unique `connection_id`; `last_check jsonb` (counts and invariant results).
  - `schema_object_state`: PK `(target_id, object_id)`; `live_ddl` text (kept for the side-by-side view).
- [x] `ai_glossary` columns (P11) wait for Phase 4. Do not add them here.
- [x] Models in `ct_api/app/models/schema.py`. Startup `create_all` covers fresh databases; the alembic file covers existing ones, matching how 016–019 were done.
- [x] Tests: model round-trip (`tests/test_schema_models.py`).

### Task 1.2 — Move hand objects into `clickhouse/schema/` and capture samples
- [x] Script `scripts/schema_split_hand_files.py` (one-off, committed): parse `reporting_00/20/30/40/50`, `clickhouse/access/*.sql`, `clickhouse/views/*.sql`, step 70 `ADMIN_SQL`, the `CREATE` statements of `clickhouse/snapshots/pallet_eod.sql` (not its section-4 backfill) and `app/budgets/ddl.py` / `app/parameters/ddl.py` (the `ct_plan` tables are hand objects, per the spec). Write one file per object (P10), fully qualified, `CREATE OR REPLACE` for views and dictionaries, `IF NOT EXISTS` for tables, roles and users, with `{{ }}` **not** escaped (files are plain SQL; escaping happens only when writing YAML).
- [x] The old files stay and keep working until Phase 4. Add a header to each: "design of record is now `clickhouse/schema/`; regenerate this file with …". Phase 2 decides whether the numbered SQL files become generated concatenations.
- [x] Capture `SHOW CREATE` for 20 objects of each kind from Cloud and from the container into `ct_api/tests/fixtures/show_create/` (for P7). Record `system.databases` on Cloud (P2).
- [x] **formatQuery trial (D3):** for every hand file, compare `formatQuery(file)` with `formatQuery(create_table_query)` on Cloud. Write the match rate in the Deviations section. Adopt `formatQuery` as a second signal only if the rate is ≥ 90 %.

### Task 1.3 — Introspection and normalisation
- [x] `app/schema/introspect.py`: one function per system table (`tables`, `columns`, `dictionaries`, `row_policies`, `grants`, `users`, `roles`, `settings_profiles`) for `SCHEMA_DATABASES`. Each returns plain rows; the caller passes a `clickhouse_connect` client for the target.
- [x] `app/schema/normalise.py` (P7) with fixture-driven tests: container and Cloud `SHOW CREATE` of the same `_current` table normalise equal; a whitespace-only change hashes equal; a changed `WHERE` in a `dv_` view does not.
- [x] `app/schema/targets.py`: a client for a target from its `connection_id` (reuse `connections` decryption, as `event_connection.resolve_event_clickhouse_params` does); `SELECT version()` → `ch_version`.

### Task 1.4 — Registry
- [x] `app/schema/registry.py`: `sync_hand_objects()` walks `clickhouse/schema/` and upserts rows (`origin = hand`, `ddl_file`, `kind` from the folder, `layer` from the database, `depends_on` from a cheap scan of qualified names in the file text, `min_ch_version` from a `-- min_ch_version: 24.8` header line).
- [x] `sync_generated_objects()`: until Phase 3 the generators are not in ct-api, so Phase 1 registers generated objects **by naming rule** from configuration: enabled cdc feeds → four tables/views each; live measures → `kv_` (+ `agg_`, `agg_…_mv` when `built_mode = preagg`); event types → three each; `kv__*`; tenant policies from `tenant_scope.TENANT_TABLES_SQL` on the reference target. `generator` is filled with the Phase 3 module name in advance.
- [x] `layer` mapping: `ct_master` master, `ct_reporting` reporting, `ct_metric` metric, `ct_events` events, `ct_plan` plan, `ct_admin` admin, `_server` admin, `ct` master.
- [x] Tests with a fake filesystem and fake config rows.

### Task 1.5 — Check
- [x] `clickhouse/schema/invariants.sql`: zero-row assertions, each statement led by a `-- name:` line the runner reads. The spec's seven checks, plus "every `_raw` has a TTL on `_commit_ts`" (expect it to fail today). `_raw`/`_current` pairs, engines and partition keys come from `reporting_95_source_check.sql`.
- [x] `app/schema/check.py` `run_check(db, target)`: introspect → for every registered object `missing`/`drifted`/`ok`, for every live object in `SCHEMA_DATABASES` not registered `extra` (Houseplant's `ct_admin.schema_migrations` and `.inner*` tables excluded) → write `schema_object_state` → run invariants → `schema_targets.drift_count`, `last_check`, `last_check_at`.
- [x] Expected hash for an object never applied on that target: the reference target's live hash on first check (the spec's day-one rule). For the reference target itself, the first check *records* the hash as expected (baseline) and reports `ok`.
- [x] Ledger reconciliation is a stub until Phase 2 (no ledger yet).
- [x] Beacon alert `schema-check` on missing/drifted/extra/invariant failures, raised and cleared like `tenant_check._raise_alert`/`_clear_alert`.
- [x] Nightly: `CT_SCHEMA_CHECK_AT` (default `02:45`, blank turns it off) in `app/main.py` beside the tenant check, checking every target. Reuse `tenant_check.nightly_loop`'s scheduling helper by moving it to `app/nightly.py`.
- [x] Tests: fake introspection rows → expected states; alert raise/clear.

### Task 1.6 — API (read-only part)
- [x] `ct_api/app/api/routes/schema.py`: `GET objects` (filters), `GET objects/{id}` (file text, live `SHOW CREATE` on `?target`, state per target, where-used: feeds, measures, reports and cards that name the object; reports and cards by a text search of their SQL), `GET/POST targets`, `POST targets/{id}/check` (SSE), `GET targets/{id}/runs`, `POST registry/sync`.
- [x] Adding a target: `connection.conn_type` must be `clickhouse`; reads `ch_version`; the first target added becomes the reference unless one exists; the designated event connection is proposed as the reference.
- [x] Compose: `ct-api` gains `volumes: - ./clickhouse:/app/clickhouse` and `CT_SCHEMA_ROOT=/app/clickhouse`. In host mode `CT_SCHEMA_ROOT` defaults to `../clickhouse`.
- [x] Tests: `TestClient` with fakes, as `test_accumulators_api.py` does.

### Task 1.7 — ct-config: Overview, Objects, Targets (read-only)
- [x] `ct_config/src/pages/schema/` `SchemaOverviewPage`, `SchemaObjectsPage` (TanStack table, filters shown: database, kind, layer, origin, status on a chosen target), `SchemaObjectPage` (DDL, live DDL side by side, columns, where-used, per-target status), `SchemaTargetsPage` (add from connection, Check with streamed log, run log). Nav entry "Schema". House style per `docs/ui-style-guide.md`.
- [x] `npm run build` clean; check the pages in the browser against Cloud.

### Task 1.8 — Live acceptance on Cloud
- [x] Add Cloud as the reference target and the container as `development`. Run a check.
- [x] Record: missing (expect 0; explain any), extra (list them), `_raw` without TTL (count), invariant results.
- [x] Edit one `dv_` view on Cloud by hand (add a harmless `-- drift test` comment inside the SELECT, or reorder two columns). The next run, nightly or forced, must flag it `drifted`. Put the view back.
- [x] Update `CLAUDE.md` with a short **Schema manager** note (Phase 1 scope). **Stop for review.**

---

## Phase 2 — changes and Houseplant

**Acceptance (spec):** a change adding `TTL toDateTime(_commit_ts) + INTERVAL 24 MONTH` to one `_raw` table goes draft → applied on the container, then on Cloud; the ledger shows the version on both; rolling back on the container removes it; `GET releases/v1.0/snapshot` returns a file that creates every object on an empty database with no error.

### Task 2.1 — Image and runner
- [x] `ct_api/Dockerfile`: `RUN python -m venv /opt/houseplant && /opt/houseplant/bin/pip install houseplant==0.2.5` (P1). `.gitignore`: `clickhouse/ch/schema.sql`.
- [x] `app/schema/houseplant.py`:
  - `env_for(target)` (P3), plus `CLICKHOUSE_DB=ct_admin`, `HOUSEPLANT_ENV=target.environment`, `_TYPER_STANDARD_TRACEBACK=1`, `PYTHONIOENCODING=utf-8`, no `CLICKHOUSE_CLUSTER`.
  - `run(target, *args)`: `asyncio.create_subprocess_exec` with `cwd=CT_SCHEMA_ROOT`, streaming lines to the SSE queue, the password scrubbed, and a timeout (`CT_SCHEMA_APPLY_TIMEOUT_S`, default 1800).
  - `ledger(target)`: `SELECT version, active FROM ct_admin.schema_migrations FINAL`.
  - `apply_up(target, version)`: ledger before → `migrate:up <version>` → ledger after. Success only if the version is active after. Otherwise fail with the captured output (covers the exit-0 failures).
  - `apply_down(target, version)`: refuse unless the version is the latest active and its file has a `down` for that environment (P4) → `migrate:down` → success only if the version is inactive after **and** every other version is unchanged.
- [x] Container user `ct`: confirm it can `CREATE DATABASE`, DDL on all databases, `OPTIMIZE` on `ct_admin`. Extend `users.d/ct-user.xml` if not.
- [x] Tests: the runner against a fake `houseplant` script that mimics the exit-0 paths.

### Task 2.2 — `init` and the baseline
- [x] `POST targets/{id}/init`: `CREATE DATABASE IF NOT EXISTS ct_admin` → `houseplant init` → if the ledger is empty, write the baseline migration `clickhouse/ch/migrations/20261019000000_baseline.yml` once (`up: SELECT 1`, `down: SELECT 1`, `table: ct_admin.schema_migrations`) and mark it with `db:schema:load` (safe only on an empty ledger, so the endpoint refuses otherwise). This is the spec's "existing objects count as version 0".
- [x] Run on the container and on Cloud. `schema_targets.schema_version` = the baseline.

### Task 2.3 — YAML writer and validator
- [x] `app/schema/migration_file.py`:
  - `write(change)` → YAML with `version`, `name`, `table`, `development` (anchor), `test: *development`, `production`, each with `up`/`down`. Escapes `{`→`{{` and `}`→`}}` in SQL. The file name is `<version>_<slug(title)>.yml`, with the version `YYYYMMDDHHMMSS` UTC taken at submit, and it is never reused.
  - `validate(text, targets)` → list of problems: YAML parses; each section's `up`/`down` `.format(table=…)` succeeds and **round-trips** (formatting the escaped text gives back the original SQL); no `;` in quotes, backticks or comments (P13); non-empty `down` (P4); idempotency warnings (see Houseplant facts); `EXPLAIN SYNTAX <stmt>` on the reference target for every statement (DDL that `EXPLAIN` does not accept is reported as "not checked", not as an error, and noted in Deviations); `min_ch_version` ≤ every target's `ch_version`.
- [x] Also validate on load any hand-edited file already in `ch/migrations/`, so a broken commit is caught on the Changes page.
- [x] Tests: map literal `{'a':1}`, `{name:Type}` parameters, `;` in a string, a missing `down`, round-trip.

### Task 2.4 — Propose
- [x] `app/schema/propose.py` implements the spec's five rules. "Added columns only" compares `system.columns` on the reference target with the column list of the file's `CREATE TABLE`, parsed by a small tokenizer that handles nested parentheses and quotes (`app/schema/columns.py`). Anything it cannot parse falls under the "needs a rebuild" rule.
- [x] Generated-object changes (the acceptance TTL case): the author picks the object(s) and enters an `ALTER` (`ALTER TABLE ct_master.x_raw MODIFY TTL toDateTime(_commit_ts) + INTERVAL 24 MONTH`). The proposed `down` is `ALTER TABLE … REMOVE TTL`, or a `MODIFY TTL` back to the previous value read from `SHOW CREATE`. The change note says that the feed's `retention_months` must also be set, or the next table built from the generator will differ (the spec's "change the generator **and** write a migration" rule; here the generator input is the feed setting).
- [x] Production defaults to a copy of development; `test` inherits.

### Task 2.5 — Change workflow API
- [x] `GET/POST changes`, `GET/PUT changes/{id}` (draft only), `POST changes/{id}/propose`, `/validate`, `/submit` (validate → write the YAML and the changed `clickhouse/schema/` files → status `review`; refuse with the problems list), `/approve` (P5), `/apply?target=` (SSE; status `applied` once applied on at least one target, with per-target state in `schema_apply_runs`; `failed` only for the target that failed), `/rollback?target=`.
- [x] After apply: re-read the ledger → `schema_targets.schema_version`; re-hash every object in the change and store it as `expected_ddl_hash` for that target.
- [x] Ledger reconciliation in `check.py`: a ledger version with no `schema_changes` row → "applied outside the tool"; a change marked applied on a target whose ledger lacks it → "ledger missing".
- [x] Advisory lock per target (P16).
- [x] Tests: the full state machine with a fake runner.

### Task 2.6 — Releases and snapshots
- [x] `app/schema/snapshot.py`: header (tag, migration version, migrations included, generated at, reference target); databases; server objects except users (P9 note); hand objects then generated objects in topological order of `depends_on` (a cycle is an error naming the objects); one statement per object, `;` terminated. Generated DDL comes from the generators; until Phase 3 lands, generated objects fall back to the reference target's `SHOW CREATE` with a header note.
- [x] `GET/POST releases`, `GET releases/{tag}/snapshot` (the file is written to `clickhouse/schema/snapshots/schema_<tag>.sql` as well).
- [x] Acceptance check for the snapshot: `clickhouse-client --multiquery` into a scratch container started for the test (`docker run --rm clickhouse/clickhouse-server:<same tag as compose>`), not into the dev container. No errors.

### Task 2.7 — ct-config: Changes and Releases
- [x] `SchemaChangesPage` (list), `SchemaChangePage` (objects; editor with file text beside live text; proposed up/down per environment, editable; validation results; diff; Submit, Approve, Apply to target with streamed log, Roll back, shown only when P4 allows it), `SchemaReleasesPage`. Overview gains "pending migrations" per target and "Apply pending" (applies each pending version in order, stopping at the first failure).
- [x] Name prompt for `X-CT-User` (P5).

### Task 2.8 — Live acceptance
- [x] TTL change on one `_raw` table: draft → validate → submit → approve → apply on the container (the table exists there only if a feed has been seeded on the container; if not, use a container-only `_raw` built by Seed Now first and record that) → apply on Cloud → ledger on both → roll back on the container → the ledger shows it inactive and the TTL is gone.
- [x] Release `v1.0` → snapshot → applies cleanly to an empty scratch server.
- [x] Update docs (`CLAUDE.md` note, `clickhouse/ch/README.md` on file format and brace escaping). **Stop for review.**

---

## Phase 3 — generators in ct-api and the objects panels

**Acceptance (spec):** a new csv feed saved and seeded shows six green objects within two minutes with no script run; step 10 `generate --apply` produces a file identical to before.

### Task 3.1 — Generator interface
- [x] `app/schema/generators/__init__.py`: `Statement(database, name, kind, sql, depends_on)`; `Generator.ddl(target, ref) -> list[Statement]`; a registry by origin. `registry.sync_generated_objects()` switches from naming rules to the generators.

### Task 3.2 — `replica.py`
- [x] Copy `ct_replica_writer/schema.py` builders (and `_TYPE_MAP`, `_DECIMAL_RE`, the meta column constants) into `app/schema/generators/replica.py`, adapted to read a `BatchFeed` row instead of the writer's `Feed`. `v_`/`vh_` view DDL comes along too (check where the writer builds them; `build_raw_ddl` returns the table plus views).
- [x] **Parity test** `tests/test_replica_generator_parity.py`: three representative feeds (decimal PK, csv `trim_char`, `keep_history`), rendered through both the writer's module (imported by path, as step 70 imports ct-api) and the generator. The SQL must be identical. The test fails loudly when either side changes.

### Task 3.3 — `reporting_views.py`
- [x] Move `build_view` and the feed/column discovery from `reporting_10_generate_views.py` into the generator. It needs the target's live `ct_master` columns, which is why `ddl()` takes a target.
- [x] Rewrite the script as a thin client: `generate` calls `GET /schema/generated?origin=reporting_view&format=sql` and writes the same `generated/ct_reporting_views.sql`; `--apply` calls `POST /schema/objects/rebuild?origin=reporting_view`. Acceptance: diff the generated file before and after; it must be identical.

### Task 3.4 — `events.py`, `measure.py`, `measure_support.py`, `plan.py`, `tenant_scope.py`
- [x] `events.py`: copy from `ct_writer/schema.py` (three objects per type, finding 4) with its own parity test.
- [x] `measure.py` / `measure_support.py`: wrap `ddl.py` / `catalog.py`. In `builder._deploy` and `catalog.regenerate`, register the objects and store `expected_ddl_hash` (normalised `SHOW CREATE` after build) for the reference target. A failure to register is logged, never raised (as `catalog.regenerate` does).
- [x] `plan.py`: the `ct_plan` tables are hand objects (finding / Task 1.2). `budgets/ddl.py` and `parameters/ddl.py` keep ensuring them at startup and register the hash.
- [x] `tenant_scope.py` (P8): one policy per tenant table among registered objects. Step 70 `policies` becomes a call to `POST /schema/objects/rebuild?origin=tenant`.

### Task 3.5 — Feed save builds the six objects
- [x] On save or enable of a `load_mode=cdc` feed: generate `_raw`, `_current`, `v_`, `vh_`, `rv_`, `rh_` (and its tenant policies) on the feed's target connection, then register them and record their hashes. The writers' `ensure()` keeps running and is idempotent against the same DDL (the parity test guarantees that).
- [x] Ordering problem: `rv_` needs `v_`, which needs the table. Build in that order; `rv_` failing does not fail the save but shows as `missing` with the error.
- [x] `POST objects/{id}/rebuild?target=` for any generated object.

### Task 3.6 — Objects panels
- [x] `ClickHouseObjectsPanel` component on `BatchFeedEditPage` and `AccumulatorEditPage`: the feed's or measure's objects with status on the reference target, and a Rebuild button. It refreshes every 15 s for two minutes after a save.

### Task 3.7 — Live acceptance
- [x] New csv feed: save → Seed Now → six green objects within two minutes, no script run. Step 10 file identical. Parity tests green. **Stop for review.**

---

## Phase 4 — bootstrap, catalogue, script wrappers

**Acceptance (spec):** a fresh ClickHouse container bootstrapped from the button passes steps 90, 95, 60 `check` and 70 `check`; the assistant answers "what is a DC" from the glossary table after `glossary.yaml` has been deleted.

### Task 4.1 — Bootstrap
- [x] `app/schema/bootstrap.py`, every step idempotent and logged as a run:
  1. Databases (P2 list).
  2. Server objects: roles, settings profiles, users with passwords from env (P9), grants (hand files under `_server/`).
  3. `init` + baseline + `houseplant migrate` (every migration). **Before that**, apply every hand object file directly in dependency order (the baseline marks "existing objects as version 0", so on an empty server the version-0 objects must come from the files, not from migrations). Then `migrate`, so later migrations run over them.
  4. Generated objects in dependency order: replica (all enabled feeds) → `rv_`/`rh_` → `kv_`/`agg_` (`build_many`) → `kv__*` → event tables → tenant policies.
  5. Catalogue: nothing for a non-reference target (D6). `COMMENT` clauses arrive with the DDL.
  6. Smoke tests: `reporting_90_smoke_tests.sql`, `reporting_95_source_check.sql`, `invariants.sql`, step 60 `check` (via the API), step 70 `check` (`tenant_scope.evaluate`). Results go on the target page.
- [x] `min_ch_version` refusal names the object. Known minimums go in file headers: refreshable MVs `24.8` (`pallet_*_eod_mv`, and every `agg_…_mv` in `measure.py`), `DEFINER`/`SQL SECURITY` `24.4`.
- [x] `bootstrap_status` per step on `schema_targets`.

### Task 4.2 — Glossary and domains tables
- [x] Alembic `021_catalog_tables`: `ai_glossary.aliases`, `ai_glossary.updated_by` (P11). Seed `catalog_domains`/`catalog_domain_patterns` from `domains.yaml`, insert-only, at startup (as reports are seeded).
- [x] `catalog_rules.pick_domain`/`is_hidden` take the pattern rows. `ai_catalog_bootstrap.py` reads glossary terms only to seed (unchanged insert-only behaviour), and reads domains and hidden patterns from `GET /schema/catalog/domains`, falling back to the YAML only when ct-api is unreachable. The prompt's glossary already reads `ai_glossary` (finding 1).
- [x] Pages: `SchemaCataloguePage` with Glossary and Domains tabs (patterns are an ordered, drag-sortable list per the first-match rule).
- [x] Acceptance: delete `glossary.yaml` locally (do not commit the deletion), restart, ask Beacon "what is a DC". It answers from `ai_glossary`.

### Task 4.3 — Descriptions and `COMMENT`
- [x] `PUT objects/{id}/description` → `ai_catalog_tables`/`ai_catalog_columns` with `verified = true` (only the reference target's rows exist, D6). Measures and metrics are read-only with a link.
- [x] Hand objects: when an object is next in a change, `propose` inserts or updates `COMMENT` clauses from the catalogue rows. Generated objects: generators emit `COMMENT` from the catalogue rows. Views use `COMMENT` on the view; for column comments on views, check support on 26.x in this task and record the result in Deviations.
- [x] `GET catalog/export?target=&format=json|markdown`.

### Task 4.4 — Script wrappers and docs
- [x] `reporting_10` done in Phase 3; `reporting_70_tenant_scope.py` `policies`/`check` call the API; `admin` applies the hand files through `POST targets/{id}/apply-hand?files=_server/…` (or is retired in favour of bootstrap step 2; decide with Daryl at the review).
- [x] `scripts/clickhouse/reporting/README.md` rewritten around the Schema tool; the numbered SQL files are marked "generated from `clickhouse/schema/`" or retired.
- [x] `docs/architecture.md` new section "How ClickHouse objects are created" (finding 8); `CLAUDE.md` **Schema manager** note completed.

### Task 4.5 — Live acceptance
- [x] `docker run` a fresh ClickHouse at the compose tag, register it as a `development` target, bootstrap from the button, and get steps 90, 95, 60 `check` and 70 `check` green (90 and 95 assertions on an empty server: record which ones need data and treat them as expected-empty). Then the glossary check. **Stop for review.**

---

## Risks and things to watch

- **`EXPLAIN SYNTAX` coverage.** It does not accept every DDL form (grants, row policies, some `ALTER`s). Those are reported "not checked"; Phase 2 records which.
- **Refreshable MV hashes.** `agg_…_mv` carry a `COMMENT 'ddl:<hash>'` from the builder. The normaliser must keep the comment (it is the builder's own drift signal) and must not treat the refresh schedule's `RANDOMIZE FOR` as drift.
- **Cloud idle wake-up.** The nightly check and the startup registry sync use `_bounded_startup_step`-style timeouts. An idle Cloud service held startup for five minutes on 16 Oct.
- **Writers and ct-api both creating replica objects (D2).** The parity test is the only guard until the writers switch over. Keep it in CI.
- **119 `_raw` without TTL.** Phase 1 only flags them. Fixing them is a separate change through the tool (Phase 2 proves the path on one table).

## Deviations

### Phase 1 (19 Oct 2026)

- **Databases (P2).** Cloud has `ct_admin, ct_events, ct_master, ct_metric, ct_plan, ct_reporting` (and `default`); the container only `ct_events, ct_master, ct_reporting`. `ct` is on neither, so `SCHEMA_DATABASES` is the six. Database DDL leaves the engine out (Cloud `Replicated`, container `Atomic`).
- **Hand objects: 71 files** under `clickhouse/schema/` from `scripts/schema_split_hand_files.py`: 6 databases (ct_master and ct_events added, which only the writers created), 11 dictionaries, 31 views, 5 tables, 2 MVs, 3 roles, 3 users, 3 settings profiles, 1 quota, 6 grant files. Server objects may hold several statements (a grant file is every GRANT/REVOKE for one grantee; `ct_metric_builder`'s now includes step 70's grants after its `REVOKE ALL`, which removes the "re-run step 70 straight after" trap). Users carry `'{password}'` and a `password_env` header (P9); `test_analyst`'s password is no longer in the file. Kind `quota` added to the spec's list, as well as `settings_profile`. Old source files carry a "design of record" header.
- **Live DDL is `system.tables.create_table_query`**, not one `SHOW CREATE` per object: the same text on one line, one query for ~900 objects (a Cloud check takes ~10 s). `SHOW CREATE` is used for server objects and on demand on the object page. Row policies and grants are compared as canonical text built from `system.row_policies` / `system.grants` / `system.role_grants`.
- **formatQuery (D3): adopted as a second signal.** 43 of 47 hand tables/views/dictionaries/MVs matched their file on Cloud (91 %) once the view column list ClickHouse adds was taken off and both sides normalised. The 4 misses are `pallet_eod`, `pallet_detail_eod` and their MVs, whose files take their columns from a SELECT. Stored as `schema_object_state.file_match` (new column), shown as "matches file / differs from file".
- **Hash format.** `ddl_hash` returns `"<HASH_FORMAT>:<16 hex>"`; a stored hash of another format is taken afresh instead of reported as drift, so a change to the normaliser does not flag every object.
- **Generated-object drift does not raise the alert** until Phase 3 records build hashes (the writers and the measure builder rebuild objects legitimately). It is shown on the Overview as "Rebuilt (generated)".
- **Spec invariants "every enabled cdc feed has all six objects" and "every live measure has a kv_"** are not SQL: they are the registry's `missing` status. `invariants.sql` adds `raw_current_pair` from step 95.
- **Service objects.** `ct_events.events` (ct-event-store) and `ct_master.api_audit_log` (ct-query / ct-odata audit) are registered with origin `service`; the audit table has no `tenant_id`, so no policy is expected on it.
- **`schema_apply_runs.kind`** (check, apply, rollback, bootstrap) added; checks are logged there too.
- **Lists use ct-config's `DataTable`**, not TanStack Table: the project does not use @tanstack/react-table and the style guide's table is `DataTable`.
- **Nightly loop** reuses `tenant_check.seconds_until` instead of a new `app/nightly.py`.
- **Imports.** `app/schema/targets.py` imports `app.crypto` inside the function: a module-level import bound `decrypt_secrets` before the test suite reloads `app.crypto` and broke three unrelated tests.

**First checks (19 Oct 2026).**
- *Cloud (reference, test, 26.8):* 1,201 objects, 1,199 ok; **missing 2** — `ct_events.v_pr_lifecycle`, `ct_master.v_task_cycle_times` (the `clickhouse/views/` lifecycle views were never applied to Cloud); **extra 4** — `ct_master.snapshot_pallet`, `snapshot_pallet_detail` and their policies (the old copies CLAUDE.md says to drop after a month); every invariant passes. **`raw_without_ttl` finds 0**: every `_raw` on Cloud already has a TTL, so the spec's "119 `_raw` without TTL" acceptance item no longer applies.
- *Container (development, 26.9):* 382 ok, 465 missing, 9 hand objects differ from Cloud, 113 `_raw` without TTL, 237 tenant tables without a policy — an old, partly built server (its replica tables also have a different sorting key from Cloud's). Phase 4's bootstrap is the cure.
- **Live drift test (19 Oct 2026, Daryl's go-ahead):** `ct_reporting.dv_trader` on Cloud recreated from its file plus `WHERE 1 = 1` -> the check reported it `drifted` (hash `2:58bf1574…` against expected `2:de555d2b…`), `file_match` false, in the alert; recreated from its file -> `ok`, original hash, `file_match` true. Run with Check now; the nightly loop calls the same `run_check`. Also covered by `test_hand_edit_is_drift_the_next_time`.

### Phase 2 (19 Oct 2026)

- **Baseline without `db:schema:load` (Task 2.2).** Initialise creates `ct_admin` and runs `houseplant init`; when the ledger is empty it INSERTs the baseline row itself. `db:schema:load` marks every file applied, which would be wrong for any target initialised after the first real migration exists.
- **No `native_port` connection field (P3).** The native port is derived: 9440 when the connection is secure (Houseplant forces it; Cloud's port), else 9000 (the compose container). Nothing needed overriding.
- **Statement check is `formatQuery`, not `EXPLAIN SYNTAX` (Task 2.3).** `EXPLAIN SYNTAX` refuses every ALTER (and GRANT) with a syntax error at `TABLE`, so the acceptance ALTER looked broken. `SELECT formatQuery({q:String})` parses any statement and runs nothing.
- **`test` may have SQL of its own.** A change entry can carry `test` up/down; the file then gets a real `test:` section, each other entry contributing its development SQL. Needed for the acceptance change: rolling back restores Cloud's 36-month TTL but removes the TTL on the container, which had none.
- **Lock (P16) is in memory** (`asyncio.Lock` per target), not a Postgres advisory lock: one ct-api process, and the tests run on SQLite.
- **Identity (P5):** `X-CT-User` from a name typed once in ct-config (`localStorage`); `CT_SCHEMA_ADMINS` defaults to `*` (D5: the author may approve).
- **A full roll back restores the hand files** (a created object's file is removed, a changed one gets its before text back) so the design matches the servers again; the migration file stays.
- **`CT_HOUSEPLANT_BIN`** may be a JSON argument list, so the tests run `tests/fake_houseplant.py` (a stand-in with Houseplant's exit-0 failures) on Windows.
- **Snapshots.** Grants come straight after users, before views and MVs: a refreshable MV owned by `ct_metric_builder` is refused (ACCESS_DENIED) if its definer's grants are not there yet; ClickHouse grants by name, so the objects need not exist. Generated objects come from the reference's `create_table_query` with Shared engines and UUIDs removed. The stored file has `__SET_PASSWORD__` tokens; each download gets fresh random passwords. `GET /schema/snapshot` previews one without saving.
- **Baseline is not "applied outside the tool"** in the check.

**Acceptance (19 Oct 2026).** Change `TTL 24 months on scwt_cust_profile_raw` (an empty table on both servers): draft -> propose -> validate -> submit (`20261019225555`) -> approve -> applied on the container, then on Cloud (after Initialise, Daryl's go-ahead) -> both ledgers active, Cloud TTL 24 months -> rolled back on the container (ledger inactive, TTL removed). Then, beyond the spec, rolled back on Cloud too (TTL 36 months again, matching the feed's retention); status `rolled_back`; the next Cloud check was identical to before. Release `v1.0` pinned to the baseline: `GET releases/v1.0/snapshot` ran on an empty ClickHouse 26.9 with exit 0, 891 objects in the six databases, 288 row policies, 3 users, 3 roles.

### Phase 3 (20 Oct 2026)

- **Registry keeps its naming rules (Task 3.1).** The generators produce DDL; `registry.sync` still names objects from configuration without asking ClickHouse, which is cheaper and gives the same ids. A build syncs the registry first (found live: a new feed's objects were built but not listed until the next sync).
- **Generators:** `replica` (copy of `ct_replica_writer/schema.py` + `loader.Feed`), `events` (copy of `ct_writer/schema.py`), `reporting_views` (moved from step 10), `tenant_scope` (policies from `metrics.ddl.build_tenant_policy_ddl`). `tests/test_generator_parity.py` loads both writers' modules by file path and compares output for four feed shapes and two event-key shapes, plus the constants.
- **Event type save builds too.** ct_writer ALTERs an event table when a field is added; unless ct-api builds and records that, it would read as generated drift. Saving an event type now builds its tables in the background (as ct_writer would on its first event).
- **Recording (`app/schema/record.py`).** Feed, event-type, measure (`builder.build_measure`) and support-view (`catalog.regenerate`) builds record their hashes on the target registered for the connection they built on, reading back only those objects (`introspect.read_some`). Best effort: never fails a build. With that, **generated drift raises the alert** (Phase 1 held it back).
- **Hand objects (`ct_plan` tables) are not built here:** `budgets`/`parameters` ensure them at startup as before (`test_plan_table_files_match_ct_api_ddl` keeps the file and the module equal).
- **Step 70:** only `policies --apply` goes through the API (`POST /schema/generated/tenant-policies/apply`); `admin`, `rollback`, `check` and printing `policies` still talk to ClickHouse and need the password, now asked for lazily.
- **API:** `POST /schema/feeds/{id}/build`, `POST /schema/objects/{id}/rebuild` (feed, event, measure, tenant origins; a hand object is refused), `GET /schema/generated/reporting-views.sql` (`X-Views`, `X-Missing-Sources`), `POST /schema/generated/reporting-views/apply`, `GET /schema/objects?origin_ref=`.
- **Panel:** `ClickHouseObjectsPanel` on the feed (cdc only) and measure edit pages, the feed's tenant policies included, refreshing every 15 s.

**Acceptance (20 Oct 2026, Daryl's go-ahead for a temporary feed on Cloud).** Step 10 `generate` against Cloud with the new API: identical to the old script's output byte for byte (240 views, 120 feeds), with no `CLICKHOUSE_PASSWORD` set. Temporary csv feed `zz_schema_p3_test` (columns from `csnx-scwt_cal_except`, file `SCWT_CAL_EXCEPT.csv`, header only): saved -> **all six objects and both policies `ok` on Cloud 7 s later**, no script run; Seed Now succeeded (0 rows) and they stayed `ok`; a Cloud check then showed 1,209 objects with no drift. Clean-up: feed deleted, objects and policies dropped on Cloud, registry re-synced; nothing re-appeared a minute later and the Cloud check was back to its earlier state (1,201 objects, 2 missing, 4 extra).

### Phase 4 (20 Oct 2026)

- **Bootstrap order (Task 4.1).** Hand and generated objects cannot be built in two passes: a `dv_` view reads a generated `v_`, a dictionary reads a `v_`, a tenant policy calls the hand `tenant_of_user`. Bootstrap therefore builds every object in one dependency order (the snapshot's `ordered_objects`). Server objects come first, grants included. Each object's SQL comes from its hand file, its generator (`rv_`/`rh_` read the columns the new server's `v_`/`vh_` now have), the catalogue builders (`kv__*`), or, for `kv_`/`agg_`/service tables, the reference server's DDL made portable and idempotent: the measure builder only reaches the designated server. Migrations come after the objects, applying only those whose change is `applied` somewhere (a rolled-back one is skipped).
- **Bootstrap also writes the tenant mapping** (`ct_admin.tenant_users`), or step 70's check fails on `test_analyst`, and loads each dictionary by name (`SYSTEM RELOAD DICTIONARIES` only reloads ones that loaded before). The reference is refused unless `force=true`.
- **Users:** the password comes from the env var the file names (`CLICKHOUSE_BUILDER_PASSWORD`, `CLICKHOUSE_AI_PASSWORD`). Otherwise a random one is used and named in the result (`test_analyst`: `CLICKHOUSE_TEST_ANALYST_PASSWORD` is not set).
- **Retention (Daryl, 20 Oct).** 119 of 120 enabled cdc feeds had `retention_months` unset while every Cloud `_raw` had a 36-month TTL, so a server built from configuration had none (invariant `raw_without_ttl`: 119). All 120 feeds are now 36 months. No ClickHouse change was needed.
- **Smoke and check fixes.** Three were false failures on Cloud too:
  - step 95 2b did not recognise `SharedReplacingMergeTree`, failing all 120 `_current` tables;
  - step 95 2e flagged `api_audit_log` and the old `snapshot_pallet*` (now replica tables only);
  - step 90 flagged `dv_parameter`, which is per facility by design, for having no `company_code`.
  Step 90's "unexposed `v_`" check took the lifecycle view `v_task_cycle_times` for a replica; it now requires a `_current` table beside it. The SQL files are mounted read-only into ct-api at `/app/reporting` (`CT_REPORTING_SCRIPTS`) for `app/schema/smoke.py`.
- **Glossary stays `ai_glossary` (P11)**, plus `aliases` and `updated_by` (alembic `021`, startup ALTERs). Aliases go into the prompt ("Also called: …"). Domains (P12) are seeded insert-only at startup. `ai_catalog_bootstrap.py` reads `GET /schema/catalog/domains` and falls back to the YAML; a missing YAML is no longer an error.
- **COMMENTs (Task 4.3).** A description saved on an object's page is written to the catalogue rows (verified), then applied to the reference server as `ALTER TABLE … MODIFY COMMENT` / `COMMENT COLUMN` (tables), with the new hash recorded. Generators do **not** put COMMENT in their CREATE: that would break parity with the writers, and the ALTER reaches existing tables anyway. A hand file gets its COMMENT the next time it is in a change. ClickHouse has no column comments on views.
- **No `GET objects/{id}/description`:** `GET objects/{id}` (whose id matches any path) would take it, so the object detail carries `catalogue` instead.
- **Step 70 `admin` is unchanged** and still prints and applies `ADMIN_SQL`. Bootstrap's server step and the hand files under `_server/` and `ct_admin/` replace it for a new server. Retiring it is left for Daryl.

**Acceptance (20 Oct 2026).**
- **Bootstrap.** A brand-new ClickHouse 26.9 container (`ct-schema-scratch` on the compose network, through a temporary connection and target) was bootstrapped from the API in 18.6 s: 6 databases, server objects, 1,179 objects, 0 errors, ledger and baseline, 1,201 hashes recorded, and **76 of 76 checks passed** (step 90: 58, step 95: 10, invariants: 6, step 60 and step 70). A second bootstrap over the first also ran with 0 errors.
- **Glossary.** With `glossary.yaml` removed from the ct-api image, Beacon answered "what is a DC?" from `ai_glossary` ("a distribution centre … a facility … `facility_code` / `facl` … above the warehouse"). The file was then restored, and the scratch server, target and connection removed.
