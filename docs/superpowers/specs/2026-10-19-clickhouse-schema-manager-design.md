# ClickHouse Schema Manager

**Date:** 2026-10-19 · **Status:** requirement for Claude Code · **Repo:** `worldwidechainstores/control-tower-poc`

Save this file as `docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md`. Read `CLAUDE.md`, `scripts/clickhouse/reporting/README.md`, `ct_api/app/metrics/builder.py`, `ct_api/app/metrics/catalog.py`, `ct_replica_writer/sinks.py` and `scripts/ai_catalog_bootstrap.py` first. Write the plan to `docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md` before changing code. Build in the four phases at the end, one plan section each, and stop for review after each phase.

## Problem

Today the ClickHouse schema is created by four different things: the replica writers (`ensure()` in `sinks.py`), the numbered build scripts under `scripts/clickhouse/reporting/`, ct-api on a measure, budget or parameter save, and hand-run SQL files under `clickhouse/`. There is no record of what should exist on a server, no version number, no way to tell whether a server matches the design, and no way to stand up a new server except running the steps in order by hand. In production the feed will not create tables, so the schema has to be owned and deployed by something else.

The descriptions the assistant uses (table and column descriptions, glossary, domains) live in YAML seed files and in catalogue rows that a script rewrites. Nobody can edit them from the UI.

## Decision

Build a **Schema** area in ct-config, backed by ct-api, that holds the design of record for every ClickHouse object, versions changes, deploys them to any registered ClickHouse server, and holds the catalogue text the assistant reads.

Use **Houseplant** (`pip install houseplant`, MIT, June) as the migration runner underneath. It gives us timestamped migration files, up and down, an applied-migrations ledger in ClickHouse, and per-environment SQL. Do not write a migration runner. Do not write a schema diff engine either: the tool generates DDL for the simple cases (new object, dropped object, replaced view, added column) and the author writes the rest.

Two kinds of object, treated differently:

- **Hand-written objects**: dictionaries, `dv_` views, calendar, roles, grants, row policies, users, `ct_plan` tables, lifecycle views, `pallet_eod` tables. Their DDL lives in files in the repo. They change through migrations.
- **Generated objects**: `ct_master.<t>_raw`, `_current`, `v_`, `vh_`, `ct_reporting.rv_`, `rh_`, `kv_`, `ct_metric.agg_`, `agg_mv`, `kv__catalog`, `kv__status`, `kv__thresholds`, `ct_events.<type>_raw`, tenant row policies. A generator in ct-api produces their DDL from configuration (a feed, a measure, an event type). They are never edited by hand and never carried in a migration, except an `ALTER` that has to reach tables that already exist.

The design-of-record for a server is: every hand object's current file, plus every generated object's DDL as produced from today's configuration, plus the list of applied migrations.

## Houseplant facts that shape the design

Read `houseplant/houseplant.py` and `houseplant/clickhouse_client.py` in the installed package (version 0.2.5) before building. What matters:

1. The ledger is one table, `schema_migrations` (`ReplacingMergeTree(created_at)`, columns `version`, `active`, `created_at`), created in `CLICKHOUSE_DB`. We have seven databases. **Run one Houseplant project with `CLICKHOUSE_DB=ct_admin` and write every object name fully qualified** (`ct_reporting.dv_calendar`). The ledger then lives in `ct_admin.schema_migrations` on every server.
2. Migration files are YAML under `ch/migrations/<timestamp>_<name>.yml`, relative to the working directory. The path is fixed in `utils.py`. Run Houseplant with `cwd = clickhouse/`, so the files are `clickhouse/ch/migrations/`.
3. A file has `version`, `name`, `table`, and one section per environment (`development`, `test`, `production`) with `up`, `down` and optional `query_settings`. `test` inherits `development` by a YAML anchor. The section used is `HOUSEPLANT_ENV`. **`table` is required** and is used only as a `{table}` placeholder in the SQL.
4. The SQL goes through Python `str.format`. **Every literal brace in SQL must be doubled** (`{{` `}}`). Map literals, `{cluster}` and dictionary layouts are the usual victims. The tool must do this escaping when it writes a file, and validate that a hand-edited file formats cleanly before it is saved.
5. Statements are split on `;`. A `;` inside a string literal breaks the file. Validate.
6. `migrate:down` rolls back **one** migration (the latest active) and returns. To go back three, call it three times.
7. Connection is `clickhouse_driver`, the native protocol. `CLICKHOUSE_SECURE=true` forces port **9440**, which is ClickHouse Cloud's native secure port. `CLICKHOUSE_VERIFY=true` for Cloud. Add `houseplant` (and so `clickhouse-driver`) to `ct_api/requirements.txt`.
8. `update_schema()` writes `ch/schema.sql` for the current database only. Ignore it; the tool writes its own snapshot (section "Versions and snapshots").
9. The console output is Rich text and failures raise `SystemExit`. **Run Houseplant as a subprocess** from ct-api (`python -m houseplant.cli ...` or the `houseplant` entry point) with the target's connection in the environment, capture stdout and stderr into the apply log, and read the ledger directly with `SELECT version, active FROM ct_admin.schema_migrations FINAL`. Do not import the `Houseplant` class.
10. `ON CLUSTER` is added only when `CLICKHOUSE_CLUSTER` is set. Never set it for Cloud.

## Repository layout

```
clickhouse/
  ch/migrations/                      Houseplant migration files (written by the tool, committed)
  schema/
    <database>/<kind>/<name>.sql      one file per hand object, the design of record
    invariants.sql                    zero-row assertions (from ddl/05_base_tables_capture.sql)
    snapshots/schema_<tag>.sql        full desired schema at a release tag, generated
  access/                             unchanged for now; phase 2 moves its contents into schema/
  views/                              unchanged for now; phase 2 moves its contents into schema/
```

`<kind>` is one of `database`, `table`, `view`, `materialized_view`, `dictionary`, `function`, `role`, `user`, `row_policy`, `grant`. File name is the object name without the database. One statement per file, fully qualified, `CREATE OR REPLACE` for views and dictionaries, `CREATE ... IF NOT EXISTS` for tables, roles and users. A `COMMENT '...'` clause on every table, view and column that has a description (section "Catalogue").

The numbered reporting scripts stay until phase 4 and then become thin wrappers that call the API, as step 60 already does for measures.

## Data (Postgres `ct_config`)

```
schema_objects
  id, database, name, kind, layer (master|reporting|metric|events|plan|admin|ai)
  origin (hand|feed|measure|event|budget|parameter|tenant|service)
  origin_ref (feed id, measure id, event type, ...)     null for hand
  ddl_file (repo path)                                   null for generated
  generator (python dotted name)                         null for hand
  owner, description, min_ch_version (text, e.g. '24.8')
  depends_on (text[] of object ids)
  created_at, updated_at, retired_at

schema_targets
  id, connection_id -> connections (kind clickhouse)
  name, environment (development|test|production), is_reference bool
  ch_version (read from server), schema_version (latest active ledger version)
  last_check_at, drift_count, bootstrap_status

schema_object_state                   one row per object per target, written by check and apply
  target_id, object_id, exists bool, live_ddl_hash, expected_ddl_hash, status (ok|missing|drifted|extra)
  checked_at

schema_changes
  id, title, description, status (draft|review|approved|applied|failed|rolled_back)
  migration_version (Houseplant timestamp)     set when the migration file is written
  migration_file, created_by, approved_by, approved_at, created_at
  objects (jsonb: [{object_id, action: create|alter|replace|drop}])

schema_apply_runs
  id, change_id, target_id, direction (up|down), started_at, finished_at
  ok bool, output text (Houseplant stdout+stderr), error text

schema_releases
  tag (text, e.g. 'v1.2'), migration_version, notes, created_by, created_at, snapshot_file

catalog_glossary   term, meaning, aliases text[], verified bool, updated_by, updated_at
catalog_domains    name, description, tables text[], verified bool, updated_by, updated_at
```

Alembic migration for all of it. Seed `catalog_glossary` and `catalog_domains` from `ct_api/app/ai/seed/glossary.yaml` and `domains.yaml`, insert-only, like reports.

Descriptions of tables and columns stay in the assistant catalogue tables that `scripts/ai_catalog_bootstrap.py` already writes. The tool edits those rows and sets `verified = true` on edit. Do not create a second copy.

## Expected DDL and the hash

The tool needs an expected DDL for every object on every target.

- Hand object: the file, with `{{ }}` unescaped and whitespace normalised.
- Generated object: the generator's output for the object's `origin_ref` against the target's configuration.

Comparing text to `SHOW CREATE` output is unreliable (ClickHouse reformats). So the hash is taken **after apply**: when the tool applies or builds an object on a target, it runs `SHOW CREATE <object>` and stores that text's hash as `expected_ddl_hash` for that target. A check re-reads `SHOW CREATE` and compares. For an object the tool has never applied on that target (everything, on day one) the check runs `SHOW CREATE` on the **reference target** and uses that as expected. This gives drift detection without a DDL parser. Daryl accepted this trade-off on 19 Oct: the tool detects "changed since we last touched it" and "differs from the reference server", not "differs from the file text".

A server-side alternative to try in phase 1, and use if it works on Cloud 26.x: `SELECT formatQuery('<file text>')` and compare to `formatQuery(create_table_query)` from `system.tables`. If the two match for 90% of the hand objects, use it in addition to the hash.

## Generators (ct-api, `app/schema/generators/`)

One module per origin, each exposing `ddl(target, ref) -> list[Statement]` where a statement has `object (database, name, kind)`, `sql`, `depends_on`.

| Generator | Source of truth today | What to do |
|---|---|---|
| `replica.py` — `_raw`, `_current`, `v_`, `vh_` | `ct_replica_writer/sinks.py` `ensure()` | Copy the DDL text builder into ct-api. Add a test that renders one feed through both and compares the SQL. The writer keeps its copy until decision D2. |
| `reporting_views.py` — `rv_`, `rh_` | `scripts/clickhouse/reporting/reporting_10_generate_views.py` | Move the builder into ct-api; the script becomes `python -m` wrapper over the API. |
| `measure.py` — `kv_`, `agg_`, `agg_mv` | `app/metrics/ddl.py`, `builder.py` | Already in ct-api. Register the objects in `schema_objects` on every build; record the hash. |
| `measure_support.py` — `kv__catalog`, `kv__status`, `kv__thresholds` | `app/metrics/catalog.py` | Same. |
| `events.py` — `ct_events.<type>_raw` | `ct_writer` | Copy the DDL builder as for replica. |
| `plan.py` — `ct_plan.budget_values`, `parameter_values` | `app/budgets/ddl.py`, `app/parameters/ddl.py` | Already in ct-api. Register. |
| `tenant_scope.py` — row policies, `ct_admin.tenant_of_user`, `tenant_users` | `reporting_70_tenant_scope.py`, `app/tenant_sync.py` | Move the policy DDL into ct-api; step 70 becomes a wrapper. |

Rule for a shape change to a generated object (new column on every `_raw`, a TTL on every `_raw`): change the generator **and** write a migration with the `ALTER` for tables that already exist, in the same change set. The migration's `down` reverses the `ALTER`. The generator has no `down`; a new server gets the new shape.

## Changes and migrations

A **change** is the unit of work. It is created in the UI or by `POST /api/v1/schema/changes`.

Flow:

1. `draft`: the author adds objects to the change. For a hand object: edit the file text in the editor (new object, or load the current file). For a generated object: nothing to edit; the change records that its generator changed and carries the `ALTER` for existing tables. The editor shows, for each object, the file text next to the live `SHOW CREATE` from the reference target.
2. The tool proposes `up` and `down` SQL per object, per environment. Rules it can handle; anything else is left blank for the author:
   - new object: `up` = the file; `down` = `DROP <kind> IF EXISTS`.
   - dropped object: `up` = `DROP`; `down` = the last file text from git.
   - view, materialized view or dictionary changed: `up` = `CREATE OR REPLACE`; `down` = `CREATE OR REPLACE` with the previous file text.
   - table with only added columns (compare the column lists from `system.columns` on the reference target with the file's column list, matched by name): `up` = `ALTER TABLE ADD COLUMN ...`; `down` = `DROP COLUMN`.
   - anything else on a table (engine, sorting key, partition, type change): left blank with the note "needs a rebuild; see `scripts/rebuild_replica_tables.py`".
   Production SQL defaults to a copy of development. `test` inherits.
3. **Validate** before the file is written: YAML parses; every section formats with `{table}` and no `KeyError`; no `;` inside quotes; every statement `EXPLAIN SYNTAX` parses on the reference target (`EXPLAIN` does not execute); each object's `min_ch_version` is not above any target's `ch_version`.
4. `review`: the Houseplant file is written to `clickhouse/ch/migrations/` and the object files are written under `clickhouse/schema/`. The change shows the git diff. Commit is by the developer, not the tool (decision D4).
5. `approved`: a second user (or the same user with role `schema_admin`, decision D5) approves. Records who and when.
6. **Apply** to one target: `POST /api/v1/schema/changes/{id}/apply?target=`. ct-api runs `houseplant migrate:up VERSION=<version>` as a subprocess with the target's connection in the environment and `HOUSEPLANT_ENV = target.environment`, captures the output into `schema_apply_runs`, then re-reads the ledger, re-hashes the objects in the change, and updates `schema_targets.schema_version`. A failure leaves the change `failed` for that target with the ClickHouse error text, the way a measure build does. Apply order across targets is the developer's choice; the UI shows which targets have it.
7. **Roll back** on one target: `migrate:down VERSION=<version>`. Allowed only when the change is the latest applied on that target (Houseplant's own rule). Otherwise the UI says so and offers a new change instead.

Houseplant's ledger and the tool's `schema_apply_runs` must agree. The check job (below) reconciles: a ledger version with no change row is shown as "applied outside the tool".

## Targets and bootstrap

A target is a ClickHouse connection from `ct_config.connections` plus an environment. The designated event connection is the default reference target. Adding a target reads `SELECT version()` and records `ch_version`.

**Bootstrap** (`POST /api/v1/schema/targets/{id}/bootstrap`) builds an empty server in this order, each step logged as a run and each step idempotent so the button can be pressed again:

1. Databases: `ct_admin`, `ct_master`, `ct_reporting`, `ct_metric`, `ct_events`, `ct_plan`, `ct_config` (dictionary sources).
2. Users and roles: `ct_metric_builder`, `ct_ai`, reader roles, grants (from `clickhouse/schema/*/user`, `role`, `grant`).
3. `houseplant init` on `ct_admin`, then `houseplant migrate` (every migration, in order). Hand objects now exist.
4. Generated objects, in dependency order: replica tables and views for every enabled feed; `rv_`/`rh_`; dictionaries are hand objects so they came in step 3; `kv_`, `agg_` for every live measure (`POST /accumulators/build`); `kv__*` support views; `ct_plan` tables; event tables for every event type; tenant row policies and `ct_admin.tenant_*`.
5. Catalogue: `COMMENT` clauses were in the DDL; run `catalog.regenerate()`; run `ai_catalog_bootstrap` for the target (decision D6).
6. Smoke tests: `reporting_90_smoke_tests.sql`, `reporting_95_source_check.sql`, `clickhouse/schema/invariants.sql`, step 60 `check`, step 70 `check`. Results on the target page.

Data is not part of bootstrap. Seeding feeds is still **Seed Now** per feed, or `rebuild_replica_tables.py`. The target page says so.

Versions: each object carries `min_ch_version`. The ones known today: refreshable materialized views `24.8` (`agg_mv`, `pallet_eod_mv`); `DEFINER`/`SQL SECURITY` on views `24.4`; `SharedMergeTree` is Cloud only, so the replica generator emits `ReplacingMergeTree` and lets Cloud substitute. Bootstrap and apply refuse a target whose `ch_version` is below any object's minimum and name the object.

## Nightly check

`CT_SCHEMA_CHECK_AT` (default 02:45 tenant time, after the tenant check) and `POST /api/v1/schema/targets/{id}/check`:

1. Read `system.tables`, `system.columns`, `system.dictionaries`, `system.row_policies`, `system.grants`, `system.users`, `system.roles` for the seven databases.
2. For every registered object: missing, drifted (hash differs), ok. For every live object not registered: extra. Write `schema_object_state`.
3. Run `clickhouse/schema/invariants.sql` — zero-row assertions. Start with: every `_raw` has a TTL on `_commit_ts`; every `_current` is `ReplacingMergeTree`; a `FINAL` view only over a Replacing table; every enabled cdc feed has all six objects; every `rv_` has an `rh_`; every live measure has a `kv_`; every table with `tenant_id` in `ct_master`, `ct_metric`, `ct_events`, `ct_plan` has a `tenant_scope` policy.
4. Read the ledger; any version not in `schema_changes` is reported.
5. Raise the Beacon alert `schema-check` with the counts, the way `tenant-scope-check` does.

## Versions and snapshots

- A target's **schema version** is the latest active ledger version. Shown on the Overview with the release tag it falls under.
- A **release** (`POST /api/v1/schema/releases`, tag like `v1.2`) pins a migration version and writes `clickhouse/schema/snapshots/schema_<tag>.sql`: every hand object file plus every generated object's DDL for the reference target, in dependency order, one statement per object, with a header listing the migrations included. This is the file a customer gets to build a server by hand, and the file to diff two releases. The developer tags git with the same name.
- Overview lists each target against the release ladder: which release it is on, which migrations are pending.

## Catalogue

The assistant and `kv__catalog` read descriptions. The tool is where they are written.

1. **Objects page** shows description, owner, grain and domain for a table or view, and a description per column. Editing writes the assistant catalogue row with `verified = true`, so `ai_catalog_bootstrap.py` never overwrites it. Measures and metrics keep their own `definition`, `owner` and `standard_reference` fields on their forms; the Objects page shows them read-only with a link.
2. **Glossary** and **Domains** pages edit `catalog_glossary` and `catalog_domains`. `ai_catalog_bootstrap.py` and the assistant prompt (`app/ai/prompt.py`, `catalog_rules.py`) read the tables instead of the YAML files. The YAML files stay as seeds only.
3. A description on a hand object is written into its DDL file as a `COMMENT` clause (table, view, dictionary, column) the next time the object is in a change. The generators emit `COMMENT` from the catalogue row for generated objects. ClickHouse then carries the text, so DbVisualizer, Power BI and anyone with `SHOW CREATE` sees it.
4. `GET /api/v1/schema/catalog/export?format=json|markdown` returns objects, columns, descriptions, glossary and domains for one target. The JSON is what the Beacon planner's catalogue step should use once it exists (`docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md`, phase 2 data pack); the DAX export stays at `/metrics/export/powerbi.dax`.

## UI (ct-config → Schema)

Six pages, in the house style (`docs/ui-style-guide.md`). Lists are TanStack tables with the filters shown.

| Page | Shows | Actions |
|---|---|---|
| Overview | targets × release ladder: version, pending migrations, drift count, last check, bootstrap status | Check now, Apply pending, Bootstrap |
| Objects | all objects; filter by database, kind, layer, origin, status on a chosen target | Open: DDL (file or generated), live `SHOW CREATE`, columns with descriptions, where used (feeds, measures, reports, cards), per-target status. Edit description. Rebuild (generated only). New hand object. |
| Changes | changes with status, migration version, targets applied | New change; editor with file text, live text, proposed up/down per environment, validation results, git diff; Submit for review; Approve; Apply to target; Roll back |
| Targets | connection, environment, ch_version, schema_version, reference flag | Add from connection; Check; Bootstrap; run log |
| Releases | tag, migration version, notes, snapshot file | New release; Download snapshot |
| Catalogue | tabs Glossary, Domains | Add, edit, mark verified |

The feed edit page and the measure edit page each get a small "ClickHouse objects" panel listing their generated objects with status on the reference target and a Rebuild button. This is the feed-save-creates-everything change Daryl asked for on 4 Oct, delivered through the generator.

## API

All under `/api/v1/schema/`, FastAPI, same auth as the rest of ct-api.

```
GET    objects                           ?database&kind&layer&origin&target&status
GET    objects/{id}                      file or generated DDL, live DDL on ?target, state per target, where-used
PUT    objects/{id}/description          table/view description + column descriptions → catalogue rows
POST   objects/{id}/rebuild?target=      generated objects only
GET    targets                           POST targets   {connection_id, environment, is_reference}
POST   targets/{id}/check                POST targets/{id}/bootstrap     GET targets/{id}/runs
GET    changes                           POST changes   GET changes/{id}   PUT changes/{id}
POST   changes/{id}/propose              fills up/down for each object
POST   changes/{id}/validate
POST   changes/{id}/submit               writes files, status review
POST   changes/{id}/approve
POST   changes/{id}/apply?target=        POST changes/{id}/rollback?target=
GET    releases                          POST releases   GET releases/{tag}/snapshot
GET    catalog/glossary  PUT ...         GET catalog/domains  PUT ...
GET    catalog/export?target=&format=
```

Apply, bootstrap and check stream progress over SSE (`app/api/sse.py`) the way a plan run does.

## Where this touches the code

- `ct_api/app/schema/` (new): `models.py`, `service.py`, `houseplant.py` (subprocess runner, env builder, ledger reader, YAML writer and validator), `introspect.py` (system tables → objects), `check.py`, `bootstrap.py`, `snapshot.py`, `generators/`.
- `ct_api/app/api/routes/schema.py` (new). `ct_api/app/main.py`: nightly check scheduler beside the tenant check; startup registers generated objects that already exist.
- `ct_api/app/metrics/builder.py`, `catalog.py`, `budgets/ddl.py`, `parameters/ddl.py`: register objects and hashes after each build.
- `ct_api/app/ai/prompt.py`, `catalog_rules.py`, `scripts/ai_catalog_bootstrap.py`: glossary and domains from tables.
- `ct_api/alembic/versions/018_schema_manager.py`.
- `ct_api/requirements.txt`: `houseplant`, `clickhouse-driver`, `pyyaml`.
- `ct_api/Dockerfile`: the image must see `clickhouse/ch/migrations` and `clickhouse/schema` — mount the `clickhouse/` folder into the container read-write (compose volume), since the tool writes files there. The image cannot see `ct_replica_writer/`, which is why the generators are copied.
- `ct_config/src/pages/schema/` (new): the six pages. `ct_config/src/pages/batchFeeds` and `accumulators`: the objects panel.
- `scripts/clickhouse/reporting/reporting_10_generate_views.py`, `reporting_70_tenant_scope.py`: become wrappers over the API (phase 4). `README.md` there updated.
- `docs/architecture.md` Section 15 (how each object is created) rewritten to name the Schema tool; `CLAUDE.md` gets a **Schema manager** note.

## Decisions for Daryl before build

- **D1 Ledger database.** `ct_admin.schema_migrations` with fully qualified SQL (proposed), or one Houseplant project per database with seven ledgers. Default: `ct_admin`.
- **D2 Replica DDL ownership.** Copy the writer's DDL builder into ct-api with a parity test (proposed, keeps the writers untouched), or make the writers call `GET /api/v1/schema/objects/...` for DDL and stop building it themselves. Default: copy now, switch the writers in a later change.
- **D3 Drift detection method.** Hash of `SHOW CREATE` after apply plus reference-target comparison (proposed), or wait for `formatQuery` to prove itself and compare to file text. Default: hash now, add `formatQuery` if the phase 1 test passes.
- **D4 Who commits.** The tool writes files into the mounted `clickhouse/` folder and the developer commits (proposed), or the tool commits and pushes through the GitHub connection. Default: developer commits.
- **D5 Approval.** A second user, or the same user with role `schema_admin`. Default: same user is allowed while the team is two people; the role exists from day one.
- **D6 Catalogue on a new server.** Bootstrap runs `ai_catalog_bootstrap` against the new target automatically, or the catalogue is per-estate and only the reference target is catalogued. Default: reference target only; other targets share the rows.
- **D7 Environments.** Map `development` = the compose container, `test` = ClickHouse Cloud `eel0w2zdr2` (today's data server), `production` = the customer's server when it exists. Confirm.

## Out of scope

A full DDL diff engine (Atlas-class). Data migrations and backfills. Replacing `rebuild_replica_tables.py`. Managing Postgres (`ct_config`) schema — Alembic stays. Editing generated objects by hand.

## Phases

**Phase 1 — registry, targets, check.** Alembic tables; introspection; register every existing object (hand objects from the files once they are moved under `clickhouse/schema/`, generated objects from the generators); targets from connections; nightly check with invariants; Overview, Objects and Targets pages read-only. Acceptance: the Overview shows the Cloud server with 0 missing, N extra (the extras listed), the 119 `_raw` tables without TTL flagged by the invariant, and a hand edit to one `dv_` view on the server flagged as drifted the next morning.

**Phase 2 — changes and Houseplant.** `houseplant init` on `ct_admin` on both servers; `db:schema:load`-style marking so the existing objects count as version 0; Changes page; propose, validate, submit, approve, apply, roll back; releases and snapshots. Acceptance: a change that adds `TTL _commit_ts + INTERVAL 24 MONTH` to one `_raw` table goes draft → applied on the container, then on Cloud, the ledger shows the version on both, roll back on the container removes it, and `GET releases/v1.0/snapshot` returns a file that creates every object on an empty database with no error.

**Phase 3 — generators in ct-api and the objects panels.** Replica, reporting-view, event and tenant-scope generators; feed save creates all six objects and shows them; measure page shows its objects; `Rebuild`. Acceptance: a new csv feed saved and seeded shows six green objects within two minutes with no script run; step 10 `generate --apply` produces an identical file to before.

**Phase 4 — bootstrap, catalogue, script wrappers.** Bootstrap button; glossary and domains tables; description editing and `COMMENT` emission; catalogue export; numbered scripts become wrappers; docs updated. Acceptance: a fresh ClickHouse container is bootstrapped from the button, passes steps 90, 95, 60 check and 70 check, and the assistant answers "what is a DC" from the glossary table after the YAML file has been deleted.
