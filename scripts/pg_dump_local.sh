#!/usr/bin/env bash
# Refresh postgres/seed/ from the running `postgres` container (the source of truth since
# the Cloud SQL cutover). Same file layout and exclusions as pg_dump_cloud.sh:
#   ct_config.sql               whole database, connections table schema only
#   ct_config_connections.sql   connections rows (encrypted credentials) -- gitignored
#   ct_data.sql                 whole database (feed target tables included)
#   manifest.txt                db|schema.table|rowcount for pg_verify.py
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
SEED=postgres/seed
PG="docker compose exec -T postgres"

echo "dumping ct_config ..."
$PG pg_dump -U csnx -d ct_config --no-owner --no-privileges --encoding=UTF8 \
  --exclude-table-data=public.connections > "$SEED/ct_config.sql"
$PG pg_dump -U csnx -d ct_config --no-owner --no-privileges --encoding=UTF8 \
  --data-only --table=public.connections > "$SEED/ct_config_connections.sql"
echo "dumping ct_data ..."
$PG pg_dump -U csnx -d ct_data --no-owner --no-privileges --encoding=UTF8 > "$SEED/ct_data.sql"

echo "writing manifest ..."
COUNT_SQL="SELECT current_database()||'|'||n.nspname||'.'||c.relname||'|'||
  (xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM '||quote_ident(n.nspname)||'.'||quote_ident(c.relname), false, true, '')))[1]::text
  FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1"
{
  for db in ct_config ct_data; do $PG psql -U csnx -d "$db" -At -c "$COUNT_SQL"; done
  echo "# dumped $(date -u +%FT%TZ) from the local postgres container"
  echo "# ct_data excluded tables: "
  echo "# ct_data excluded schemas: "
} > "$SEED/manifest.txt"
sed -i 's/\r$//' "$SEED"/*.sql "$SEED/manifest.txt" 2>/dev/null || true
ls -la "$SEED"; echo "manifest rows: $(grep -vc '^#' "$SEED/manifest.txt")"
echo "ciphertext in committed seed (expect 0): $(grep -c gAAAA "$SEED/ct_config.sql" || true)"
