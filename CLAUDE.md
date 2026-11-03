# Control Tower (CT)

## Project Overview

Control Tower is an event-driven real-time KPI processing system for warehouse management. It captures changes from a DB2 database (CLICKS) via SQL Replication CDC, transforms them into business events based on configurable mapping rules, and feeds them into a metrics pipeline.

## Architecture

```
DB2 (34.60.17.146:50000)  →  CDC Service (Python)  →  Redis Streams  →  ct-router / ct-writer / event store / replica writers → ClickHouse
                                    ↑
                              Config API (FastAPI)  ←  Config UI (React)
                                    ↑
                     PostgreSQL 18 container (ct_config, ct_data)
```

**All services run in Docker** via `docker compose up -d --build`:
- `redis` (port 6379) -- message broker
- `postgres` (127.0.0.1:5441) -- PostgreSQL 18: `ct_config` (all configuration) and `ct_data` (Postgres-targeted batch feed tables). Seeded on first boot from `postgres/seed/`; see `postgres/README.md`
- `ct-api` (port 8001) -- FastAPI config API
- `ct-config` (port 5178) -- React UI (nginx-served production build)
- `cdc-service` -- polls DB2, publishes business events to Redis
- `ct-event-store-clickhouse` -- persists events to ClickHouse `ct_events` (the Postgres/Snowflake sinks exist but are not deployed)
- `ct-replica-raw` / `ct-replica-current` -- consume `ct.replica` (rows from `load_mode=cdc` batch feeds) and write per-table ClickHouse replicas (`<t>_raw` history, `<t>_current` latest state)
- `ct-csv-feed` -- watches `data/csv/` for daily customer snapshot CSVs, diffs each drop
  against the previous one and publishes only the changes to `ct.replica`, so they land in
  the same `<t>_raw`/`<t>_current` tables as the DB2 CDC feeds
- `ct-query` (port 8003) -- external read API over ClickHouse event data for BI/simulation clients (API-key auth, scopes, audit)
- `ct-odata` (127.0.0.1:8004) -- OData v4 read feed over `ct_reporting` for Power BI / Excel's built-in OData connector
- `ct-api-proxy` (443/80, Caddy) -- the external APIs' own HTTPS endpoint: `/odata/v1` -> ct-odata, `/v1` -> ct-query, nothing else

See `docs/architecture.md`, `docs/docker-services.md`, and `docs/ct-query-api.md` for full details.

## Directory Structure

| Directory | What | Stack |
|-----------|------|-------|
| `ct_csnx/` | CDC service -- polls DB2 CD tables, evaluates trigger conditions, applies field mappings/lookups, publishes business events to Redis | Python 3.12, ibm_db, redis |
| `ct_api/` | Config API -- CRUD for event types, CDC mappings, measures (`/accumulators`), metrics, batch feeds, Beacon boards (code: `atlas_*`); `GET /values` evaluates measures at query time from ClickHouse | FastAPI, SQLAlchemy (async), asyncpg, Alembic |
| `ct_config/` | Config UI -- SPA for managing all configuration | React 19, TypeScript, Vite 6, Tailwind CSS 4, TanStack Query |
| `ct_event_store/` | Persists every business event to Postgres for audit/replay | Python 3.12, redis, Cloud SQL Connector |
| `clickhouse/views/` | Versioned ClickHouse views (entity lifecycles: task cycle times, planned-receipt milestones); apply with `scripts/ch_apply_views.sh` | SQL |
| `ct_replica_writer/` | Replica writers -- consume `ct.replica` (rows from batch feeds with `load_mode=cdc`) and land them in ClickHouse, batching per table. One image, two deployments: `SINK_MODE=raw` -> `<t>_raw` MergeTree history, `SINK_MODE=current` -> `<t>_current` ReplacingMergeTree | Python 3.12, redis, clickhouse-connect |
| `ct_csv_feed/` | CSV snapshot feeds -- sorts each daily drop by primary key, merge-joins it against the previous snapshot, publishes I/U/D to `ct.replica`. The *initial* load of a csv feed goes through ct-batch's cdc seed instead | Python 3.12, redis |
| `ct_query/` | External read API over ClickHouse event data for BI/simulation clients; API-key auth, scopes, audit | Python 3.12, FastAPI, clickhouse-connect, sqlglot |
| `ct_odata/` | OData v4 read feed over `ct_reporting` (Power BI / Excel): `$metadata` from ClickHouse, `$filter` -> bound SQL, keyset paging, date windows; Power BI templates in `powerbi/` | Python 3.12, FastAPI, clickhouse-connect |
| `ct_api_proxy/` | Caddyfile for `ct-api-proxy`: hostname, certificate (`API_TLS`), routing | Caddy 2.8 |
| `docs/` | Architecture docs, DB2 CDC setup, Docker services guide, UI style guide, CT Query API guide |
| `scripts/` | Monitoring scripts for Redis streams |

## Quick Start

### Prerequisites

- Docker + Docker Compose
- A `.env` file at the repo root with `DB_PASSWORD=...` (the `csnx` Postgres role) and `PG_SUPERUSER_PASSWORD=...` (the container's `postgres` superuser), both consumed by `docker-compose.yml`
- Access to DB2 server at 34.60.17.146:50000
- Only for regenerating the Postgres seeds from the old Cloud SQL instance (`scripts/pg_dump_cloud.sh`): the Google service-account JSON `csnx-test-42670ac109b3.json` at the repo root. No running service needs it any more.

### Start everything

```bash
docker compose up -d --build
```

This brings up all six services. The UI is then available at http://localhost:5178 and the API at http://localhost:8001.

### Optional: host-mode dev for the UI or API

If you want hot-reload while iterating:

```bash
# UI hot-reload (will conflict with the ct-config container on :5178 -- stop that container first)
cd ct_config && npm install && npm run dev

# API hot-reload (will conflict with the ct-api container on :8001 -- stop that container first)
cd ct_api && python -m venv .venv && .venv/Scripts/activate && pip install -r requirements.txt
uvicorn app.main:app --port 8001 --reload
```

When running `ct_api` (or any Postgres client) on the host, point it at the container: `PG_HOST=localhost`, `PG_PORT=5441` (the host port; `ct_api` and `ct_batch` default to 5432, the port inside compose) plus `DB_PASSWORD` from `.env`. The same variables work for psql, GUI clients and Alembic (`cd ct_api && PG_HOST=localhost PG_PORT=5441 alembic current`). There is no proxy any more.

## Database Connections

### DB2 (Source -- warehouse data)

- **Host:** 34.60.17.146:50000
- **Database:** CLICKS
- **User:** db2inst1
- **Password:** WC55pwd1
- **CDC:** SQL Replication (ASN). Control tables in `ASN` schema, CD tables in `CSNX_CDC` schema.
- **Monitored tables:** SCWT_TASK, SCWT_ITEM_MOVEMENT, SCWT_ADJUSTMENT, SCWT_ASSIGN_DETAIL, SCWT_ASSIGN_HEADER

### PostgreSQL (Config + data -- compose service `postgres`)

- **Where:** the `postgres` compose service (`postgres:18-alpine`, named volume `pgdata`), published on `127.0.0.1:5441`
- **Databases:** `ct_config` (all configuration), `ct_data` (Postgres-targeted batch feed tables only)
- **User:** csnx / **Password:** `DB_PASSWORD` in the repo-root `.env`
- **Access from app code:** plain connection selected by `PG_HOST` (asyncpg in `ct_api/app/db.py`, pg8000 in `ct_batch/db.py`). With `PG_HOST` unset the services fall back to the Cloud SQL Python Connector -- kept only for rollback until the Azure move.
- **Access for ad-hoc tools (psql, Alembic, GUI clients):** `localhost:5441`
- **Seeds / reset / backups:** `postgres/README.md`. First boot on an empty volume restores `postgres/seed/*.sql`; `scripts/pg_verify.py` checks a restore; `scripts/pg_backup.sh` dumps both databases.
- **History:** moved off Cloud SQL `csnx-test:us-central1:prodbox` on 2026-09-13 (`docs/superpowers/specs/2026-09-13-postgres-to-docker-design.md`). Cloud SQL is left untouched, read-only by convention, until the Azure cutover; it still holds the stale Postgres copies of batch tables and a `dashboards` schema that were deliberately not migrated.

## CDC Mapping System

CDC mappings define how DB2 table changes become business events. Managed via Config UI or API.

Each mapping has:
- **Source:** schema + table + operations (INSERT/UPDATE/DELETE)
- **Trigger condition:** `trigger_field` + `trigger_from` + `trigger_to` -- fires only when a specific field transitions between values
- **Event type:** the business event name (e.g., `task_completed`)
- **Field mappings:** DB2 column → event field with optional transform
- **Computed fields:** expressions over multiple columns
- **Lookups:** join to related DB2 tables for enrichment
- **Row filter:** expression to skip rows
- **Change columns:** for UPDATEs, only fire if these columns changed

### Business Event Format

```json
{
  "event_type": "task_completed",
  "event_id": "uuid",
  "timestamp": "2026-04-11T13:24:55Z",
  "source": "csnx.scwt_task",
  "data": {
    "task_id": 110249212,
    "employee_code": "DJF",
    "complete_date": "2026-04-11"
  }
}
```

## Key Commands

```bash
# Docker
docker compose up -d --build          # Start/rebuild all
docker compose logs -f cdc-service    # Watch CDC service logs
docker compose down                   # Stop all

# Redis inspection
docker compose exec redis redis-cli XLEN ct.events
docker compose exec redis redis-cli XREVRANGE ct.events + - COUNT 5

# Monitoring scripts
python scripts/consume_ct_events.py   # Watch business events
python scripts/consume_cdc_raw.py     # Inspect all Redis streams

# Database migrations
cd ct_api && .venv/bin/alembic upgrade head
```

## Coding Conventions

- Python 3.12+ with modern type hints (`str | None`, not `Optional[str]`)
- Async SQLAlchemy with asyncpg for the Config API
- ibm_db (low-level) for CDC polling, ibm_db_dbi (DB-API 2.0) for lookups
- Pydantic v2 for API schemas
- React with TypeScript, TanStack Query for data fetching, Tailwind for styling
- No test framework currently in use for ct_csnx; tests are manual via Docker + DB2

## Important Notes

- The CDC service needs the Config API running to load mappings. Without it, it polls but skips all events. It retries every `MAPPING_REFRESH_INTERVAL_S` seconds.
- DB2 CDC uses SQL Replication (ASN), NOT Debezium/ASNCDC. CD tables have before/after column pairs (COL + XCOL prefix).
- The `trigger_field/trigger_from/trigger_to` columns were added to the `cdc_mappings` PostgreSQL table via direct ALTER TABLE, not Alembic. A migration file exists at `ct_api/alembic/versions/001_add_trigger_fields.py` but Alembic hasn't been formally initialized against the database.
- All inter-service hostnames in compose are docker DNS names (`redis`, `ct-api`, etc.) -- nothing depends on `host.docker.internal` since every service runs in compose.
- The `postgres` container runs `postgres/init/*.sh` **only on an empty volume**; `docker compose up` never re-seeds. To rebuild from the seeds: stop the Postgres clients, `docker compose rm -sf postgres`, `docker volume rm control-tower-poc_pgdata`, `docker compose up -d`. The volume mounts at `/var/lib/postgresql` (18+ image layout), not `.../data`.
- The Redis consumers (`ct-router`, `ct-writer`, `ct-event-store-clickhouse`, replica writers) will crash-loop if the `redis` container is missing (e.g., after a partial `docker compose down`). Recovery: `docker compose up -d redis` then `docker compose restart` those services.
- **Measures, not accumulators.** `ct-accumulator` and `ct-entity` were retired 2026-09-13; the `accumulators` table/API path remain as *measure* definitions. Entity lifecycles are views in `clickhouse/views/` (`scripts/ch_apply_views.sh`). Design: `docs/superpowers/specs/2026-09-13-measures-and-lifecycles-in-clickhouse-design.md`.
- **Measure views (`kv_`)** (built 2026-10-03; plan `docs/superpowers/plans/2026-10-02-metric-definitions.md`). A measure reads a `ct_reporting` `dv_`/`rv_` view (`source_kind=view`) or event types (`event`). Saving one builds `ct_reporting.kv_<id>` (`ct_api/app/metrics/ddl.py`, `builder.py`) as `ct_metric_builder` (`clickhouse/access/ct_metric_builder.sql`, its definer; nothing on `ct_master`). A definition that cannot build is a 422; a build ClickHouse rejects is stored as `build_status=error` and the deployed view stays. Any measure a metric uses is pre-aggregated automatically (`preaggregate` NULL = auto) into `ct_metric.agg_<id>` by a refreshable MV (plain MergeTree, explicit columns, `RANDOMIZE FOR`, retries) behind the same `kv_` view; refresh 2 min, 60 for daily measures. `GET /values` reads only `kv_` views, always as the user's tenant (`app/tenancy.py` `current_scope`; every query in `app/metrics/sql.py` requires a bound `tenant`), re-aggregating stored parts (`total`/`n`/`lo`/`hi`/`distinct_key`/`last_value`); never store a ratio. Every `kv_` view and `agg_` table starts with `tenant_id, company_code` taken from the source rows (`company_code`, else `cpy_cd`, else `''`; a source without `tenant_id` cannot build), so one view holds every tenant and readers are scoped outside it; `company_code` is implied on every measure (an explicit breakdown is dropped) and `warehouse_key` needs only facility and warehouse breakdowns (tenancy spec, `docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md`). `bucket` is tenant-local wall-clock as a zone-less DateTime: event rows are shifted by their own tenant's zone (one per tenant, `tenants` table); zones with DST are refused. Windows include the bucket in progress and compare to the same elapsed point. A metric may override its thresholds per company (`company_thresholds`); a card filtered to a company, or split by company, uses that company's rules. `kv__catalog`, `kv__status` (stale after two refresh intervals), `kv__thresholds` (one row per metric with `tenant_id` 0, plus one per company override) and `kv__metrics` (one row per metric: formula, measures, shared breakdowns, unit, raw thresholds -- a copy of `ct_config.metrics`; lists are comma-separated text because OData and Power BI cannot read an Array) are regenerated on every save. Power BI DAX: `GET /api/v1/metrics/export/powerbi.dax`. Rebuild everything with `POST /api/v1/accumulators/build` or reporting step 60 (`scripts/clickhouse/reporting/reporting_60_metrics.py`, whose `check` runs nightly). `RATE` is gone: a rate is a metric over two measures. The builder follows the designated event ClickHouse connection (D9), so the `ct_metric_builder` user and `ct_metric` database must exist on that server.
- **Budgets** (built 2026-10-16; spec `docs/superpowers/specs/2026-10-16-budgets-in-clickhouse-design.md`, plan `docs/superpowers/plans/2026-10-16-budgets-in-clickhouse.md`). Budgets and capacities are keyed in or uploaded in ct-config (Budgets) and stored in `ct_config.budgets` (the master copy; vocabulary in `budget_activities`, seeded insert-only). Every write commits to Postgres, then ct-api pushes it to `ct_plan.budget_values` as `ct_metric_builder` on the designated server (`app/budgets/sync.py`); a failed push leaves the row pending (`synced_at` NULL) and `POST /api/v1/budgets/resync` finishes it. Deletes are soft until the copy has them, writes are versioned (`sync_version`, the ReplacingMergeTree version), and a budget's key (scope, activity, period) cannot change in place. Saves refuse budgets that would be counted twice: overlapping periods for the same scope, or a whole-warehouse row (`section_code` '') against section rows. `ct_reporting.dv_budget` (step 40) spreads each row to days, the last day taking the remainder so a period always sums to what was keyed; a budget is then an ordinary measure on `dv_budget` (breakdowns named `warehouse`/`section` like `picks_shippers`) and a comparison an ordinary metric. A save refreshes the live pre-aggregated measures on `dv_budget` at once. The table DDL lives in `ct_api/app/budgets/ddl.py` (the ct-api image cannot see `clickhouse/`), runs at startup and is served at `GET /api/v1/budgets/ddl`; `ct_plan` itself comes from `clickhouse/access/ct_metric_builder.sql` and is under the tenant row policy (step 70, nightly check). Re-running that access file revokes step 70's grants to the builder: run step 70 `admin` straight after it.
- **CDC replica feeds** (`load_mode=cdc` batch feeds): `cdc-service` polls the table's CD table and publishes one entry per changed row to `ct.replica`; `ct-replica-raw` / `ct-replica-current` write ClickHouse. Poll offsets persist in the Redis hash `ct.cdc.offsets` and only ever point at the end of a complete commit. A new feed's starting rows come from **Seed Now** on the feed's edit page -- enable the feed *first* so capture is already running; seed rows carry version 0 and can never overwrite a real change. **Every cdc feed keeps a change history** -- `keep_history` is `true` on all of them, per ClickHouse Database Architecture v1.0 (15 Sep 2026), which withdrew v0.9's flat pattern for the 65 reference tables. So every cdc feed has both `<t>_raw` and `<t>_current`, and both `vh_<t>` and `v_<t>`. Every replica row carries `tenant_id` (always 1, from `TENANT_ID` on the writers *and* on `ct-batch`, which stamps the seed rows -- they must agree) as the first column of the sorting key, and `_commit_ts`, the real DB2 commit time from the `IBMSNAP_UOW` join, which is what `<t>_raw` partitions and expires by; `_captured_at` stays as poll time, so the difference is capture lag. `<t>_current` is `ReplacingMergeTree(_commitseq, is_deleted)`, so `FINAL` drops deleted keys on its own. Changing any of those three needs a rebuild, not an ALTER: `scripts/rebuild_replica_tables.py` (plan / drop / wait / seed / verify). Design: `docs/superpowers/specs/2026-09-12-cdc-replica-feeds-design.md`.
- **Almost every batch feed is a cdc replica now** (converted 2026-09-14): 114 enabled `load_mode=cdc` feeds, all landing in ClickHouse `ct_master` as `<t>_raw`/`<t>_current` with `v_`/`vh_` views. (Consolidated 2026-09-15: 107 of them used to target `ct`, but the split was never a rule -- `SCWT_TASK` was in `ct_master` while `SCWT_ITEM_BARCODES` was in `ct` -- so every new table needed a judgement call nothing downstream used. `scripts/move_replicas_to_ct_master.py` did it as cross-database `RENAME TABLE`, metadata-only on Atomic databases. `ct` now holds only the `scwt_pallet` daily snapshot.) `scwt_pallet_detail` and `csnx-scwt_pallet` were the last `snapshot_append` feeds; since 2026-10-17 they are audit-sourced cdc feeds (see **Pallet audit stream**). Six legacy duplicates (`SCWT_EMPLOYEE`, `SCWT_CUSTOMER`, `SCCT_VALIDVALDSC`, `SCWT_ITEM_PICKSLOT`, `SCWT_ITEM_VENDOR`, `csnx-scwt_task`) are disabled, not deleted -- one cdc feed per source table. Column mappings and primary keys were regenerated from the CLICKS catalog (exact `DECIMAL(p,s)`, DB2 PK). The superseded full-refresh tables were dropped the same day (`clickhouse/drop_superseded_full_refresh_tables.sql`).
- **Query cards (any type).** A Beacon card's `query_binding` (stored, guard-validated SELECT run as `ct_ai`) works for kpi/line/bar/donut as well as table: `GET /cards/{id}/query` shapes the result for the card type via `ct_api/app/atlas/query_shapes.py` (convention: first non-numeric column = label, numeric columns = series; kpi = one row or an ordered series; optional `shape` overrides). This is how the replica tables (`ct.*`, `ct_master.*`) reach a chart; metrics stay the path for business events. Beacon tool: `create_query_card`. Design: `docs/superpowers/specs/2026-09-14-sql-backed-chart-cards-design.md`.
- **Tenant isolation for direct readers** (tenancy phase 4, 2026-10-11). A `tenant_scope` row policy on every table carrying `tenant_id` in `ct_master`, `ct_metric` and `ct_events` (`scripts/clickhouse/reporting/reporting_70_tenant_scope.py`; the builder adds one to each new `agg_`). It applies TO the `ct_reporting` view definers (`default`, `ct_metric_builder`) and looks the reader up by `currentUser()` in `ct_admin.tenant_of_user`: service users (`''` = background refreshes and dictionary loads, `default`, `ct_metric_builder`, `ct_ai`) and the SQL console read every tenant, a registered reader their tenant, anyone else nothing. Register a Power BI or analyst account with `PUT /api/v1/tenants/readers/{clickhouse_user}`; ct-api rewrites `ct_admin.tenant_users` on every change and at startup. **A new replica feed's tables have no policy until step 70 `policies` runs again.** ct-api checks every night at `CT_TENANT_CHECK_AT` (02:30 tenant time) and raises the Beacon alert `tenant-scope-check` for a table without a policy or a reader without a tenant; `POST /api/v1/tenants/policy-check` runs it now, step 70 `check` runs the same queries. ct-api's query cache entries are not shared between ClickHouse users: a shared entry is served to any user whatever their policy.
- **Report cards** (built 2026-10-10; design `docs/superpowers/specs/2026-10-10-report-cards-design.md`). A Beacon `table` card can show a stored report: `reports` table in `ct_config` (SQL + typed criteria + learned columns; `system` / `shared` / `private`), card holds `report_binding = {report_id, params, sort}`. Criteria with a `column` filter the output; without one the SQL uses `{name:Type}` placeholders. Runs are wrapped, guard-validated and executed as `ct_ai` with bound values (`ct_api/app/reports/`). Reports are maintained in ct-config; system reports are seeded insert-only from `ct_api/app/reports/seed.py`, so a changed seed must be applied to an existing row through the API. Reports over `ct_reporting` need it in the assistant catalogue (`scripts/ai_catalog_bootstrap.py --only ct_reporting`). **Sparkline columns** (built 2026-10-16; plan `docs/superpowers/plans/2026-10-16-report-sparkline-columns.md`): a column with `format: spark` draws an array as a small chart -- either an `Array(number)` the SQL returns, or a column with `series` = its own query (`key`, `bucket` day/week/month, `points` 2-60, `sql`) returning `key, bucket, value` for `{keys:Array(String)}` (the page's values of the `key` column) between `{from:Date}` and `{to:Date}`; it runs **once per page**, the window ends with the bucket in progress (or the board's Date), empty buckets are 0, and a failing one blanks only that column (`series_errors`). Series columns are never in the SQL's result, so `infer_columns` keeps them and a seed may ship them (`item_sales_trend`). A key of several columns is one `concat(...)` built the same way in both queries. CSV writes the points space-separated with the dates in the heading. Sparkline columns cannot be sorted or filtered on.
- **Board variables** (built 2026-10-16). A Beacon board can carry variables -- a Date and breakdowns (`facility`, `warehouse`, `section`, `company_code`, or any other breakdown name) -- set once in a bar under the toolbar, stored in `atlas_boards.variables` (`PUT /api/v1/boards/{id}/variables`) and mirrored in the link (`?board=<id>&bv.facility=1`; link values show until the viewer changes one, which saves them). Metric cards send them to `GET /values` as `as_of` (ends the window at that day; a week/month bucket is cut there and compared to the same point) and `board_filter=k:v`, which the server applies only where the metric offers the breakdown and the card neither filters nor groups by it -- a card's own filter always wins, and `metric_binding.ignore_board` opts a card out. Report cards start criteria named after a variable (by name or filtered column, `_code` stripped) from the board value, date criteria from the Date, and date presets count from it (`as_of` on run/export/options). Query cards read them as `{name:Type}` placeholders bound by `app/atlas/board_vars.py` (`''` when unset, so write `({facility:String} = '' OR facility = {facility:String})`; `{date:Date}` / `{as_of:Date}` default to today); the assistant's `run_sql` / `create_query_card` bind the board's saved values and its board context lists them.
- **Chart types** (built 2026-10-17; reference `docs/beacon-charts.md`, plan `docs/superpowers/plans/2026-10-16-beacon-chart-types.md`). Beacon cards: `kpi`, `line`, `bar` (drawn across and sorted when saved from the dialog; older cards stay vertical), `bullet`, `heatmap`, `stacked_bar`, `waterfall` (query only), and `table` as an exception table (`shape.rag` / `rag_column`, breached-only with a hidden count). `donut` is no longer offered but still renders. A card's target is on its binding (`target`: metric / threshold / value); `GET /values` reads a target metric exactly as the card and never fails on it (`target: null` + `target_note`). `/values` also returns `has_data` (a gap is not a zero), `stack=true` (top 5 + Other, additive metrics only), `series_ly` with `compare=last_year`, and `bands` from the red/amber rules. `atlas_cards.type` gained the four types (alembic `017`, startup ALTER). `POST /api/v1/boards/examples` makes the "Chart examples" board once. **KPI value card** (built 2026-10-18; spec `docs/superpowers/specs/2026-10-18-beacon-kpi-value-card-design.md`): a `kpi` binding with `variant: 'value'` (and `show: percent | value`, a target required) draws the progress card -- the number in its RAG colour, a bar to value ÷ target with a tick at 100%, `1,260 of 1,500`. Its `/values` call adds `rag_basis=percent_of_target` (thresholds on value ÷ target × 100, `pct_of_target`) and `elapsed_target=true` (an additive plan metric cut to the share of today's shift gone, from the `shift_start` / `shift_end` parameters, else the clock day: `target`, `target_full`, `elapsed_share`). `picks_released` (plan lines' released shippers by ship date) is the like-for-like actual for `plan_pick_shippers_m`; `picks_shippers` counts by assignment time, pick-ahead included. `bind_card` is not strict (its strict grammar dropped `target_metric_id`).
- **AI question cards** (built 2026-10-18, Phase 1; spec `docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md`, plan `docs/superpowers/plans/2026-10-17-beacon-ai-question-card.md`). A Beacon `insight` card holds a question (`atlas_cards.insight_binding`: question, `max_age_s`, plan, `plan_status`). **Plan** (`POST /cards/{id}/insight/plan`, SSE): the agent loop (`run_turn` with `tool_names`, `behaviour=PLANNER`, `stop_after_tool='save_plan'`, `persist=False`) writes 1-8 steps; `save_plan` accepts only SQL the planner ran (`ctx.sql_ok`), metric steps that evaluate, and SQL with `tenant_id = {tenant:UInt16}` on tenant tables (`{tenant}` is bound from the reader's scope wherever board placeholders are). **Run** (`/insight/run`, SSE): the steps with no model (`app/ai/insight/runner.py`: metrics through `compute_values`, SQL re-validated and run as `ct_ai`), then one analyst call on `ai_insight_analyst_model` (Sonnet 5.5; `report_answer` is offered, not forced -- Sonnet refuses a forced tool), then `verify.py`: figures not in the cited rows are `verified: false`, and the status is what the data supports (RAG, breach flags, targets), not the model's. Runs are `insight_runs` rows (last 30 per card), cached per board scope (`scope_key` = Date + variables); `card.data` is the answer for the board's saved variables. A catalogue/schema failure sets `plan_status='failed'` and keeps the last answer. `POST /boards/questions` makes the "Operations questions" board (hand-written plans, `app/ai/insight/seed_cards.py`). Thresholds: only `scratch_pct` (red > 0.1) and `arrived_on_time_pct` (red < 95) so far; picking and receiving progress wait for a time-phased target. **Phase 2 data pack** (2026-10-18): status views `dv_receipt_due`, `dv_shipment_due`, `dv_putaway_backlog`, `dv_open_assignment` (step 40), measures from `scripts/create_question_measures.py`, three verified worked examples seeded at startup, `POST /boards/questions?refresh=true`. **Phase 3** (2026-10-18): Run history drawer; a failed plan re-plans itself once a day (`plan?auto=true`, `auto_replan_on`); Open in chat (`POST /cards/{id}/insight/chat`, a session seeded with the last answer); assistant tool `create_insight_card` (card plans itself on first show, `auto_plan`); `tenants.insight_daily_tokens` caps a tenant's daily tokens (over it: cached answer with `cap_note`, planning refused); `GET /values?compare=same_weekday_4w` (`baseline`, `baseline_series`, `delta_baseline`). A breach column must be NULL while its parameter is unset (a 0 reads as "checked and fine"). Late shipments cannot be judged from the data (no ship time, no shipment-complete status).
- **Operating parameters** (built 2026-10-18; `app/parameters/`). Shift times, tolerances, carrier cut-offs and amber/red levels keyed in ct-config (Parameters), stored in `ct_config.parameters` (master copy, typed by key in `app/parameters/keys.py`), pushed to `ct_plan.parameter_values` like budgets (versioned, pending + `POST /api/v1/parameters/resync`, tenant policy at ensure), read through `ct_reporting.dv_parameter` and the dictionary `param_dict` (step 20; facility value, then the all-facility value; missing is NULL). Only `arrival_tolerance_min = 30` is seeded; `dv_booking.is_on_time` reads it. `{now:DateTime}` is a reserved board placeholder (tenant-local now, or the end of a past board Date) beside `{date}` and `{tenant}`.
- **Naming for people vs code.** The manager-facing dashboard (`ct-ui`, :5174 -- boards, cards, alerts and its built-in AI assistant) is **Beacon** in everything a user reads. "Atlas" is its old working name and survives only in code identifiers (`atlas_*` routers, models, tables, `seed_atlas`) -- leave those as they are, but write "Beacon" in docs, UI copy and replies. `ct-config` (:5178) is the separate admin UI, not Beacon.
- **CSV snapshot feeds** (added 2026-09-29). A `cdc` feed's source can be `csv` instead of
  `db2`: daily complete-snapshot files in `data/csv/`, landing in the *same* `ct_master`
  replica tables through the same column mapping and the same replica writers. Two halves:
  the **initial load** is the existing **Seed Now** (`ct-batch`, `CSVSource`) straight into
  ClickHouse -- never through `ct.replica`, which a full snapshot of every table would
  overrun -- and every **later drop** is diffed by `ct-csv-feed` and published as changes.
  CSV rows carry `_commitseq = (1 << 100) | epoch_micros`, a reserved band well above any
  DB2 log sequence number, so **a CSV row always wins over a DB2 row on the same key** --
  which is why converting a table to CSV must take its DB2 feed out of service, and why
  `scripts/convert_feeds_to_csv.py` edits the feed in place (with a backup) rather than
  adding a second one. `_commitseq >= pow(2,100)` identifies CSV-sourced rows. After
  seeding, run `docker compose exec ct-csv-feed python service.py adopt <FEED>` once to
  record the first diff baseline; baselines live in `data/csv/.state/` and must survive
  restarts. Design:
  `docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md`.
  **Rows missing from a later drop are kept by default** (`source_config.missing_rows`,
  `keep` | `delete`, added 2026-10-01): no `D` is published, and the baseline becomes every
  row seen so far, so a drop may be a full snapshot or only new and changed rows. Rows
  the customer purged from DB2 stay in ClickHouse. `delete` restores the original
  full-snapshot behaviour for a table where a missing row really means deleted.
- **Ship tables write the plan tables** (built 2026-11-03; spec `docs/superpowers/specs/2026-11-03-ship-into-plan-tables-design.md`, plan `docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md`). CSnx moves a planned shipment from SCWT_PLAN_SHIP_HDR/LIN to SCWT_SHIP_HDR/LIN when it ships, so the csv feeds `csnx-scwt_ship_hdr` / `csnx-scwt_ship_lin` target `ct_master.scwt_plan_ship_hdr|lin`, and the `scwt_ship_*` tables and views are gone. Header status `4` = shipped, `6` = deleted. The ship feeds carry `source_config.final_state`: ct-csv-feed stamps their loads with `FINAL_BAND` (2^101) above the CSV band, so a shipped row always beats a plan row whatever order the files load in. Never Seed Now a final_state feed onto a populated table (ct-batch refuses: seed rows are version 0). `dv_shipment_line` reads the plan views with `shipment_status = '4'`. Several feeds may now write one table: ct-api builds the whole table on a feed save, makes one `rv_`/`rh_` pair per table, gives the registry objects to the oldest feed, and refuses a save whose key or shared column types disagree (`app/schema/shared_tables.py`); `rebuild_replica_tables.py` and `restore_csv_deletes.py` refuse shared tables without `--shared-ok`. The ct-config feed form keeps `source_config` keys it does not show (before this, any form save dropped `audit`, `trim_char` and `missing_rows`).
- **Pallet audit stream** (built 2026-10-17; spec `docs/superpowers/specs/2026-10-17-pallet-end-of-day-snapshots-design.md`). `csnx-scwt_pallet` and `scwt_pallet_detail` are `csv` cdc feeds whose changes come from the CSnx audit files `SCWA_PALLET*.csv` (`source_config.audit`), not from diffing drops; the `SCWT_PALLET*.csv` drop is only the snapshot that seeds the first load and checks it. ct-csv-feed reads each audit file after the last `AUDIT_ID` (`data/csv/.state/<feed_id>.audit.json`; overlapping pulls are fine), publishes I/UA as upserts and D as deletes, a UB only when it is a key's last row (a pushed pallet), versioned `CSV_BAND | epoch_s << 40 | AUDIT_ID`. `docker compose exec ct-csv-feed python service.py reconcile <FEED> [--at ISO]` compares the derived state with the snapshot. These two feeds trim CHAR padding (`trim_char`), and `location_dict` is keyed on `trimRight(location)` because warehouse 02's location codes are padded. End-of-day positions are `ct_master.pallet_eod` / `pallet_detail_eod` (state at Johannesburg midnight from `vh_` by `_commit_ts`), refreshed 22:30 UTC by `pallet*_eod_mv` (each run fills every day from the latest stored one to yesterday, so a missed night repairs itself; `refresh_retries = 3`; the schema check's invariants `pallet_eod_behind` and `refresh_failing` raise the Beacon alert) and filled or redone by section 4 of `clickhouse/snapshots/pallet_eod.sql`; `dv_inventory_position` and the new `dv_pallet_position` read them. **The audit misses things** (customer pallets built at picking and despatched leave no audit row; a pull can leave a gap), so after each pull, with the *full* `SCWT_PALLET*` extract of every facility in `data/csv` (not the routine facility-1, row-limited drop), run `python scripts/pallet_true_up.py plan` then `apply` (D16, `ct_csv_feed/trueup.py`): it corrects the replica to the snapshot at its extract time, deleting despatched pallets at their `v_scwt_shipped_pallet` time. Then delete and refill the end-of-day days touched (section 4; a redo without the delete keeps rows of pallets since removed). Done for the 19 Oct pull on 20 Oct. The old copies `ct_master.snapshot_pallet*` were dropped on 21 Oct (migration `20261021144731`; its down recreates them empty).
- **Schema manager** (built 2026-10-19/20, all four phases; spec `docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md`, plan `docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md`). ct-config -> Schema; ct-api `app/schema/`, routes `/api/v1/schema/`, tables `schema_*` (alembic `020`). The design of record for every ClickHouse object: **hand objects** are one file per object under `clickhouse/schema/<database>/<kind>/<name>.sql` (`_server` for roles, users, profiles, quotas and per-grantee grant files; users carry `'{password}'` + a `password_env` header, never a password); **generated objects** (replica tables and views, `rv_`/`rh_`, `kv_`/`agg_`, `kv__*`, event tables, tenant policies, the service tables) are registered from configuration (`app/schema/registry.py`, synced at startup and before every check). A **target** is a ClickHouse connection plus an environment (Cloud = `test`, the reference; the container = `development`). A **check** (nightly at `CT_SCHEMA_CHECK_AT`, 02:45, or Check now) reads `system.tables.create_table_query` and friends, hashes normalised DDL (`app/schema/normalise.py`: Shared engines, UUIDs, default granularity and the reader's own definer taken out; `HASH_FORMAT` prefix) and reports missing / drifted / extra plus the zero-row `clickhouse/schema/invariants.sql`; hand objects are also compared with their file through `formatQuery` (`file_match`). Problems raise the Beacon alert `schema-check-<target>`. The first check on the reference takes what is there as the baseline. ct-api mounts `./clickhouse` at `/app/clickhouse` (`CT_SCHEMA_ROOT`). **Changes** (Schema -> Changes): add objects, Propose up/down, Validate, Submit (writes `clickhouse/ch/migrations/<version>_<name>.yml` and the object files -- commit both), Approve, then Apply / Roll back per target. Houseplant 0.2.5 runs as a subprocess from `/opt/houseplant` in the ct-api image; the ledger is `ct_admin.schema_migrations` on each server (Initialise on Targets; both servers done 19 Oct, baseline `20261019000000`); success is read from the ledger, never the exit code. File rules (doubled braces, no `;` in strings, no comments, non-empty `down`) are in `clickhouse/ch/README.md`. **Releases** write `clickhouse/schema/snapshots/schema_<tag>.sql` (v1.0 = baseline); a download gets random user passwords. Until Phase 4 the numbered reporting steps still build ClickHouse and the old SQL files say so in a header: change both. **Generated objects are built by ct-api** (Phase 3, `app/schema/generators/`): saving or enabling a cdc feed builds its `_raw`/`_current`/`v_`/`vh_`/`rv_`/`rh_` and tenant policies in the background on the feed's connection, saving an event type its `ct_events` tables; the writers still run the same DDL (copies, guarded by `tests/test_generator_parity.py` -- change both together). Every ct-api build records its hash (`app/schema/record.py`), so generated drift alerts too. Feed and measure pages show a ClickHouse objects panel with Rebuild. Step 10 `generate`/`--apply` and step 70 `policies --apply` call the API and need no ClickHouse password. **Bootstrap** (Targets page, `POST /schema/targets/{id}/bootstrap`; refused on the reference) builds an empty server in about 20 s: databases, server objects (user passwords from the env var each file names, else random), every object in dependency order (hand files, generators, the reference's DDL for `kv_`/`agg_`/service tables), the tenant mapping, the Houseplant ledger with the migrations applied elsewhere, then the step 90/95 smoke tests, invariants and step 60/70 checks. The 120 cdc feeds have `retention_months = 36` since 20 Oct (matching Cloud's `_raw` TTL); before that only one did. **Catalogue** (Schema → Catalogue): the glossary is `ai_glossary` (with `aliases`, alembic `021`) and the domains are `catalog_domains` + ordered `catalog_domain_patterns`, seeded insert-only from `app/ai/seed/*.yaml`, which now only seed. `ai_catalog_bootstrap.py` reads domains from `GET /schema/catalog/domains`. Table and column descriptions are edited on an object's page (verified, then pushed as ClickHouse COMMENTs on the reference). `GET /schema/catalog/export?format=json|markdown`.
- Business `event_id` is deterministic (uuid5 of mapping id + CD row identity) so a re-polled batch collapses downstream. Events without a CD identity (simulator) keep a random id.
- ct-query resolves API clients and its ClickHouse target from ct-api at startup and on a refresh loop; without ct-api it serves 401s for unknown keys and falls back to env ClickHouse config.
- **OData API** (built 2026-10-19; spec `docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md`, plan `docs/superpowers/plans/2026-10-19-control-tower-odata-api.md`, service `ct_odata/README.md`). `ct-odata` serves `ct_reporting` to Power BI / Excel's OData connector (Import mode; live reports stay on ClickHouseWCS DirectQuery, same names). Sign-in is Basic: user = API client name, password = its key; scopes `odata:measures` (kv_ + kv__ views; adds `odata:dimensions`), `odata:detail:*` / `odata:detail:<view>`; per-client `odata_page_size`, `max_window_days`, `tenant_db` (alembic `019`). It reads through its own **OData connection** (app setting `odata_clickhouse_connection_id`, no fallback), signed in as `ct_odata_reader` (step 50 role; registered to tenant 1 with `PUT /api/v1/tenants/readers/ct_odata_reader`): the query connection is `default`, which reads every tenant, and a service account or unregistered user makes ct-odata serve `503 tenant_unset`. Audit goes to `api_audit_log` through the query connection. Which `rv_` / `dv_` views it serves is `ct_config.odata_views` (ct-config → OData Views: kind dimension/fact/detail, date column, key; dv_ rows seeded from `app/odata/seed.py` with keys checked on Cloud, rv_ rows from ClickHouse, insert-only); `kv_` keys come from `ddl.group_columns`, the same function that writes the view's GROUP BY. Fact tables, and detail (`rv_`) tables with a date column, need a `$filter` window on it (at most `max_window_days`), except a `$top` <= 1000 preview; an `rv_` row with no date column is read whole (reference tables have no business date; a window must be one that never changes for a row, so `maint_date` is wrong for incremental refresh). OData Views shows row counts. `dv_assignment_line` repeated every row once per warehouse until 19 Oct 2026 (its `v_item_pack` join missed `item_facl`/`item_whse`, doubling `picked_units` and the `pick_units` measure); fixed in step 40, with a fallback to the item's pack in another warehouse where all warehouses agree on its size, and reporting step 90 now asserts one row per key in every `dv_` view. Nightly check at `ODATA_CHECK_AT` -> Beacon alert `odata-catalog-check`. Public HTTPS via `ct-api-proxy` (`API_PUBLIC_HOST`, `API_TLS`, `ODATA_PUBLIC_URL`, `ODATA_TOKEN_SECRET` in `.env`; `ct_api_proxy/README.md`).
