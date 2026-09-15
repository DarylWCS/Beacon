#!/usr/bin/env bash
# Dump ct_config and ct_data from Cloud SQL into postgres/seed/ using only containers
# (Cloud SQL Auth Proxy + pg_dump 18). Nothing to install on the host.
#
# Windows: run from Git Bash. Path conversion is disabled below for the docker mounts.
#
# Output:
#   postgres/seed/ct_config.sql               whole database, plain SQL (connections table schema only)
#   postgres/seed/ct_config_connections.sql   connections rows (encrypted credentials) -- gitignored
#   postgres/seed/ct_data.sql     plain SQL without the stale batch-target tables and the
#                                 dashboards schema (decisions D2/D3)
#   postgres/seed/manifest.txt    db|schema.table|rowcount for every table on Cloud SQL
set -euo pipefail
export MSYS_NO_PATHCONV=1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SEED="$ROOT/postgres/seed"
mkdir -p "$SEED"

# Do NOT `source .env`: the password contains shell-significant characters (> , %).
env_value() { grep -E "^$1=" "$ROOT/.env" | head -1 | cut -d= -f2-; }
DB_PASSWORD="$(env_value DB_PASSWORD)"
[ -n "$DB_PASSWORD" ] || { echo "DB_PASSWORD not found in .env" >&2; exit 1; }
INSTANCE="${CLOUD_SQL_INSTANCE:-csnx-test:us-central1:prodbox}"
CREDS="$ROOT/csnx-test-42670ac109b3.json"
[ -f "$CREDS" ] || { echo "service-account key not found: $CREDS" >&2; exit 1; }

# D2/D3: stale Postgres copies of feeds that now target ClickHouse, and a schema that is not this repo's.
EXCLUDE_TABLES="public.location public.item_master public.item_pack public.item_vendor public.trader public.pick_slot public.customer public.employee public.vendor public.validvaldsc public.section"
EXCLUDE_SCHEMAS="dashboards"

PROXY_IMAGE="gcr.io/cloud-sql-connectors/cloud-sql-proxy:2.14.0"
PG_IMAGE="postgres:18-alpine"
NET="ctpgdump-$$"
PROXY="ctpgproxy-$$"

cleanup() { docker rm -f "$PROXY" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker network create "$NET" >/dev/null
echo "starting Cloud SQL Auth Proxy for $INSTANCE ..."
docker run -d --name "$PROXY" --network "$NET" \
  -v "$CREDS:/creds.json:ro" "$PROXY_IMAGE" \
  --credentials-file /creds.json --address 0.0.0.0 --port 5432 "$INSTANCE" >/dev/null

# wait for the proxy to accept connections
for i in $(seq 1 30); do
  if docker run --rm --network "$NET" -e PGPASSWORD="$DB_PASSWORD" "$PG_IMAGE" \
       pg_isready -h "$PROXY" -U csnx -d ct_config >/dev/null 2>&1; then break; fi
  sleep 1
done

PG=(docker run --rm --network "$NET" -e PGPASSWORD="$DB_PASSWORD" -v "$SEED:/out" "$PG_IMAGE")

# public.connections holds encrypted credentials (named-connections feature). Its schema stays in
# the committed seed but its rows go to a separate, gitignored file restored by init when present.
echo "dumping ct_config (plain SQL, without connections rows) ..."
"${PG[@]}" pg_dump -h "$PROXY" -U csnx -d ct_config --no-owner --no-privileges --encoding=UTF8 \
  --exclude-table-data=public.connections -f /out/ct_config.sql
echo "dumping ct_config connections rows (gitignored) ..."
"${PG[@]}" pg_dump -h "$PROXY" -U csnx -d ct_config --no-owner --no-privileges --encoding=UTF8 \
  --data-only --table=public.connections -f /out/ct_config_connections.sql

EXC=()
for t in $EXCLUDE_TABLES; do EXC+=(--exclude-table="$t"); done
for s in $EXCLUDE_SCHEMAS; do EXC+=(--exclude-schema="$s"); done
echo "dumping ct_data (plain SQL, without stale batch tables and dashboards) ..."
"${PG[@]}" pg_dump -h "$PROXY" -U csnx -d ct_data --no-owner --no-privileges --encoding=UTF8 "${EXC[@]}" -f /out/ct_data.sql

echo "writing manifest ..."
COUNT_SQL="SELECT current_database()||'|'||n.nspname||'.'||c.relname||'|'||
  (xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM '||quote_ident(n.nspname)||'.'||quote_ident(c.relname), false, true, '')))[1]::text
  FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1"
{
  for db in ct_config ct_data; do
    "${PG[@]}" psql -h "$PROXY" -U csnx -d "$db" -At -c "$COUNT_SQL"
  done
  echo "# dumped $(date -u +%FT%TZ) from $INSTANCE"
  echo "# ct_data excluded tables: $EXCLUDE_TABLES"
  echo "# ct_data excluded schemas: $EXCLUDE_SCHEMAS"
} > "$SEED/manifest.txt"

echo
ls -la "$SEED"
echo "manifest rows: $(grep -vc '^#' "$SEED/manifest.txt")"
