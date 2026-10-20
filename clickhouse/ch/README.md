# ClickHouse migrations (Houseplant)

The schema manager (ct-config → Schema → Changes) writes these files when a change is
submitted. Commit them with the object files under `clickhouse/schema/` that the same
change wrote. Applying them is done from the change page, one target at a time. Each
server records what it has run in its ledger, `ct_admin.schema_migrations`.

Design: `docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md`.
Plan: `docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md`.

## File format

`ch/migrations/<version>_<name>.yml`. The version is a UTC timestamp, and Houseplant reads it **from the file name**, not from the `version:` key.

```yaml
version: "20261019225555"
name: ttl_24_months_on_scwt_cust_profile_raw
table: ct_master.scwt_cust_profile_raw     # required by Houseplant; any object name will do
development: &development
  up: |
    ALTER TABLE ... ;
  down: |
    ALTER TABLE ... ;
test: *development                          # or a section of its own when the test server differs
production:
  up: |
    ...
  down: |
    ...
```

`HOUSEPLANT_ENV` is the target's environment, and it picks the section. Today `development` is the compose container and `test` is ClickHouse Cloud.

## Rules, if you ever edit one by hand

The tool checks all of these when a change is validated or submitted, and when the Changes page loads.

- **Braces are doubled.** Houseplant passes the SQL through Python `str.format`, so `{d:Date}` must be written `{{d:Date}}`, and a map literal `{'a': 1}` must be written `{{'a': 1}}`. The only placeholder is `{table}`.
- **No `;` inside a string, a quoted identifier or a comment, and no comments at all.** Houseplant splits on every `;`, and it sends a trailing comment as a query of its own.
- **Every section has a non-empty `up` and `down`.** Write `SELECT 1` for a no-op. An empty `up` is never recorded. An empty `down` makes Houseplant roll back the *previous* migration instead.
- **Make statements safe to run twice** (`IF NOT EXISTS`, `IF EXISTS`, `OR REPLACE`). Houseplant has no transactions. A migration that fails halfway leaves its earlier statements applied, and a re-run starts again from the first one.
- **Never change a version once applied anywhere.** Make a new change instead.

## The baseline

`20261019000000_baseline.yml` holds no SQL. It means "everything that existed when the server was first managed". Initialise on the Targets page writes its ledger row directly, so Houseplant's `db:schema:load` is never used: that command marks every file as applied.

## Running Houseplant yourself

Houseplant 0.2.5 is installed in its own virtualenv in the ct-api image, at `/opt/houseplant`. Run it from `/app/clickhouse` with only the target's connection in the environment, for example `migrate:status`:

```bash
docker compose exec -w /app/clickhouse \
  -e CLICKHOUSE_HOST=clickhouse -e CLICKHOUSE_PORT=9000 -e CLICKHOUSE_USER=ct \
  -e CLICKHOUSE_PASSWORD=ct_local_pw -e CLICKHOUSE_DB=ct_admin -e HOUSEPLANT_ENV=development \
  ct-api /opt/houseplant/bin/houseplant migrate:status
```

When it runs a migration itself, ct-api judges success by reading the ledger before and after, never by the exit code: several Houseplant failures exit 0. A migration applied by hand shows up in the nightly check as "applied outside the tool".

`ch/schema.sql` is Houseplant's own single-database dump. It is git-ignored; releases write the real snapshot to `clickhouse/schema/snapshots/`.
