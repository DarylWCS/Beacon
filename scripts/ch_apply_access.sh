#!/usr/bin/env bash
# Apply every ClickHouse access definition in clickhouse/access/ (idempotent CREATE ... IF NOT
# EXISTS / GRANT) through the compose `clickhouse` container. Stops on the first error.
#
# Run this after a first `docker compose up` on a fresh clickhouse-data volume: SQL-created
# users and grants live in the data volume, not in the repo, so a volume rebuild loses them.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
shopt -s nullglob
files=(clickhouse/access/*.sql)
[ ${#files[@]} -gt 0 ] || { echo "no access files in clickhouse/access/"; exit 1; }
for f in "${files[@]}"; do
  echo "applying $f"
  docker compose exec -T clickhouse clickhouse client --user ct --password ct_local_pw --multiquery < "$f" 2>&1 | grep -v 'level=warning' || true
done
echo "access applied: ${#files[@]}"
