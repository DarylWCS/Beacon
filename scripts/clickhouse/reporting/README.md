# Building the ct_reporting database

These are the scripts that build `ct_reporting`, the only database a consumer
ever reads. Run them in number order.

> **Since October 2026 the schema manager owns this** (ct-config → Schema; see
> `docs/architecture.md`, "How ClickHouse objects are created").
>
> - A new server is built with **Bootstrap** on the Targets page. It runs the
>   equivalent of every step here, plus the users, grants and migrations, and then
>   steps 90, 95, 60 `check` and 70 `check`. These scripts are the manual route and
>   the record of what bootstrap does.
> - Change a `dv_` view, a dictionary or a grant through a **schema change**. The
>   design of record is the file under `clickhouse/schema/`; the numbered SQL files
>   here say so in their header. Until they are retired, change both.
> - Step 10 and step 70 `policies --apply` only call ct-api now, and need no
>   ClickHouse password. Saving a cdc feed builds its views and policies by itself.

Nothing here creates or changes `ct_master`. Those tables are built by
`ct_replica_writer` from the feed definitions in `ct_config`.

---

## Before you start

You need:

1. ClickHouse running, with `ct_master` populated.
2. The Config API running, because step 10 asks it which feeds exist.
3. Python with `clickhouse_connect` and `requests`, for step 10 only.

Check ClickHouse is ready. Run this in DbVisualizer:

```sql
SELECT multiIf(endsWith(name,'_raw'),'raw',
               endsWith(name,'_current'),'current',
               startsWith(name,'vh_'),'vh_view',
               startsWith(name,'v_'),'v_view','other') AS kind,
       count() AS n
FROM system.tables WHERE database = 'ct_master' GROUP BY kind ORDER BY kind;
```

You want four roughly equal counts: `raw`, `current`, `v_view`, `vh_view`. If
`v_view` and `vh_view` are missing or short, the writers have not created them
yet. Start them and wait:

```
docker compose up -d ct-replica-raw ct-replica-current
```

---

## The build

| Step | File | Creates |
|---|---|---|
| 00 | `reporting_00_database.sql` | the `ct_reporting` database |
| 10 | `reporting_10_generate_views.py` | every `rv_` and `rh_` view (built by ct-api since 20 Oct; the script calls the API) |
| 20 | `reporting_20_dictionaries.sql` | 9 label dictionaries and `param_dict` (operating parameters) |
| 30 | `reporting_30_calendar.sql` | `dv_calendar` |
| 40 | `reporting_40_curated_views.sql` | `dv_` business views (4 FRD measure views added 5 Oct 2026, `dv_budget` 16 Oct, `dv_pallet_position` 17 Oct, `dv_parameter` and the status views `dv_receipt_due` / `dv_shipment_due` / `dv_putaway_backlog` / `dv_open_assignment` 18 Oct) |
| 50 | `reporting_50_roles_grants.sql` | 3 roles granted on `ct_reporting` (Power BI, app, ct-odata), the `ct_odata_profile` settings profile; the `ct_odata_reader` user is created by hand (password) |
| 60 | `reporting_60_metrics.py` | every `kv_` measure view and the `kv__` support views, through the Config API |
| 70 | `reporting_70_tenant_scope.py` | `ct_admin` tenant mapping, a `tenant_scope` row policy on every tenant table (`ct_master`, `ct_metric`, `ct_events`, `ct_plan`), the reader settings profile. Saving a cdc feed applies its own tables' policies (20 Oct); `policies --apply` asks ct-api for every table; `check` exits non-zero when a table has no policy |
| 90 | `reporting_90_smoke_tests.sql` | nothing — checks the result |

Order matters in two places: step 40 calls `dictGet`, so step 20 must run first;
and step 40's `dv_budget` reads `ct_plan.budget_values` (and `dv_parameter` / step 20's `param_dict` read `ct_plan.parameter_values`), which must exist first.
ct-api creates that table on startup on the server its event connection points at,
provided the `ct_plan` database exists (`clickhouse/access/ct_metric_builder.sql`).
On a server ct-api has not reached, create `ct_plan` with that file, then run the
DDL that `GET /api/v1/budgets/ddl` returns.

### Step 00

Run `reporting_00_database.sql` in DbVisualizer.

### Step 10

This is the only step that is not SQL. Run it from a shell, in this folder.

Since 20 Oct 2026 the views are built by ct-api (the schema manager's generator,
`ct_api/app/schema/generators/reporting_views.py`), on the server its event
connection points at, and recorded for the nightly schema check. Saving or
enabling a cdc feed in ct-config builds that feed's two views by itself. The
script now only asks the API, so `generate` and `--apply` need **no ClickHouse
password**; the file is the same as before, byte for byte. Only `check` still
reads ClickHouse directly.

Generate the file and read it before running anything:

```
python reporting_10_generate_views.py generate
```

It writes `generated/ct_reporting_views.sql` and changes nothing in the
database. It prints how many views it made and warns about any feed whose
`ct_master` source view is missing.

When the file looks right:

```
python reporting_10_generate_views.py generate --apply
```

`check` (and step 60) default to the ClickHouse Cloud service that every cdc feed
targets (`eel0w2zdr2.eu-west-2.aws.clickhouse.cloud:8443`, user `default`,
secure). Set the password first, every time:

```powershell
$env:CLICKHOUSE_PASSWORD = "<Clickhouse-Cloud password>"
```

The script stops with a message if it is not set. The Docker container
(`localhost:8123`, user `ct`) is **not** the data server. Only override
`CLICKHOUSE_HOST` / `CLICKHOUSE_PORT` / `CLICKHOUSE_USER` / `CLICKHOUSE_SECURE`
when you really mean another server. `CT_API_URL` still defaults to
`http://localhost:8001/api/v1`.

### Steps 20, 30, 40, 50

Run each file in DbVisualizer, in order.

### Step 60

Measure views (`ct_reporting.kv_<id>`) are defined in the Config UI and built by
the Config API as `ct_metric_builder` when a measure is saved. Step 00 drops them
with the database, so step 60 asks the API to build them all again. It never
writes SQL itself: there is one generator, in `ct_api/app/metrics/ddl.py`.

```
python reporting_60_metrics.py generate      # writes generated/ct_reporting_measures.sql, changes nothing
python reporting_60_metrics.py apply         # rebuilds every measure; exit 1 if any fails
```

You need the `ct_metric_builder` user and the `ct_metric` database on the server
first: run `control-tower-poc/scripts/ch_apply_access.sh` (or apply
`clickhouse/access/ct_metric_builder.sql` by hand on a server that script does not
reach). Pre-aggregated measures keep their data in `ct_metric`, which step 00 does
not touch, so they come back without recomputing.

The Config API builds on the server its event ClickHouse connection points at.
Run step 60 with `CLICKHOUSE_*` pointing at the same server.

### Step 90

Run `reporting_90_smoke_tests.sql`. Every statement is labelled:

- `COUNT` should return a number.
- `ASSERT` should return **zero rows**. A row means something is wrong, and the
  row tells you what.

---

## The three layers

Worth knowing before you change anything.

**Layer 1 — base tables.** `ct_master.<table>_raw` holds every change.
`ct_master.<table>_current` holds the latest version of each row. Both are
written by `ct_replica_writer`.

**Layer 2 — physical views.** `ct_master.v_<table>` and `ct_master.vh_<table>`.
**These are created by the writer, not by any file here.** `v_` applies `FINAL`
so you get one row per key, hides deleted rows, and hides the bookkeeping
columns. It still returns `tenant_id`.

**Layer 3 — the consumer contract.** `ct_reporting.rv_<table>` and
`ct_reporting.rh_<table>`, built by step 10. Named column list, definer
rights, and `tenant_id` kept (it was dropped until 2026-10-11). The `dv_` views
in step 40 return `tenant_id` too, as the column before `company_code`.

### Do not edit layer 2

`ct_replica_writer` runs `CREATE OR REPLACE VIEW` on those every time it starts
a feed, so a hand-edit to `ct_master.v_<table>` is overwritten. No data is lost
— the tables use `CREATE TABLE IF NOT EXISTS` and the Docker volume persists —
but your view definition goes.

Business logic belongs in step 40, which the writer never touches.

### Why `rv_` and not `v_`

Because `ct_master` already has views called `v_<table>`. Two views with the
same name in two databases is unreadable in a query log or an error message.
Decided 16 Sep 2026.

---

## Nightly checks

Run these two every night from the same cron job (or scheduled agent) and alert
on a non-zero exit:

```
python reporting_60_metrics.py check
clickhouse client ... --multiquery < reporting_95_source_check.sql
```

`check` fails when a live measure has no view, a `kv_` view has no measure, a
build or a refresh has failed, or a pre-aggregated measure has not refreshed
within two of its intervals. It warns when a refresh takes more than half its
interval; that measure is a candidate for the hot/cold split (plan Phase 7).

`python reporting_60_metrics.py reconcile --days 30` compares every live SUM or
COUNT measure view with the same total taken straight from its source.

### After a ClickHouse restart

On the Docker stack refreshable materialized views are not coordinated through
Keeper, so after a restart every pre-aggregated measure refreshes at once.
`RANDOMIZE FOR` spreads later cycles, not the first one. Expect a few minutes of
high load and stale tiles after a restart. On ClickHouse Cloud, keep Keeper
coordination on.

---

## Supporting script

`reporting_95_source_check.sql` is not part of the build. It is a read-only
health check on `ct_master` — ten assertions covering table pairs, engines,
partition keys, sorting keys, the `tenant_id` type, and whether the writer's
`v_`/`vh_` views exist. Run it when something looks wrong, or nightly.

Its last section lists pre-CDC leftover tables sorted by size. Worth running
once to see what the rebuild left behind.

---

## When something changes

**A column is added to a source table.** ClickHouse fixes a view's column list
when the view is created, so the new column stays invisible until you re-run
step 10. Re-run it in the same step that restarts the writers.

**A new feed is added.** Nothing to do: saving it builds its six objects and
policies (ct-config shows them on the feed page). Step 10 is still safe to re-run. It picks up whatever the Config API
reports as enabled.

**A view points at a source that has gone.** Find them with:

```
python reporting_10_generate_views.py check
```

---

## Not covered here

**`snapshot_pallet_detail`.** Loaded by the daily batch job, not by CDC, so it
has no `v_` view and step 10 skips it. `dv_inventory_position` in step 40 still
reads the table directly with `FINAL`. The `vs_pallet_detail` series view from
the August build does not exist yet. Still to settle: which of
`snapshot_pallet_detail` and `snapshot_pallet_detail_new` is live.

**Testing the grants.** Step 50 creates roles but no user. To test properly,
create a real account, grant it `ct_powerbi_reader`, and confirm it can read
`ct_reporting` and cannot read `ct_master`.

**Multi-tenancy.** Every view returns `tenant_id`; nothing in a view filters on
it. A reader is limited to their own tenant by a row policy on the ct_master
tables keyed on `currentUser()` (phase 4 of
`docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md`,
which also records why a policy works through these definer views).

---

## Superseded files in the parent folder

Do not run these. They were written for the pre-CDC single-table layout.

- `10_replica_views.sql` — 120 views over tables that no longer exist
- `06_engine_remediation.sql` — writes to `ct_master`; section 7 withdrawn 15 Sep
- `00_databases.sql`, `20_dictionaries*.sql`, `30_calendar.sql`,
  `40_curated_views*.sql`, `50_roles_grants.sql`, `90_smoke_tests*.sql`,
  `05_base_tables_capture*.sql` — all replaced by the numbered files here

`control-tower-poc/scripts/generate_ct_reporting.py` is the same script as step
10. Keeping two copies invites them to drift. Either delete the repo copy, or
move this whole folder into the repo so it is under git — that is the better
option if you want the build history.
