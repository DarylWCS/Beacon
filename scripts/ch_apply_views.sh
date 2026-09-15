#!/usr/bin/env bash
# Apply every ClickHouse view definition in clickhouse/views/ (CREATE OR REPLACE VIEW,
# idempotent) through the compose `clickhouse` container. Stops on the first error.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
shopt -s nullglob
files=(clickhouse/views/*.sql)
[ ${#files[@]} -gt 0 ] || { echo "no view files in clickhouse/views/"; exit 1; }
for f in "${files[@]}"; do
  echo "applying $f"
  docker compose exec -T clickhouse clickhouse client --user ct --password ct_local_pw --multiquery < "$f" 2>&1 | grep -v 'level=warning' || true
done
echo "views applied: ${#files[@]}"
