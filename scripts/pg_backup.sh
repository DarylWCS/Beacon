#!/usr/bin/env bash
# Dump both local databases (custom format) into backups/<UTC timestamp>/ and keep the last 14.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$ROOT/backups/$TS"
mkdir -p "$OUT"
for db in ct_config ct_data; do
  docker compose -f "$ROOT/docker-compose.yml" exec -T postgres pg_dump -U csnx -Fc "$db" > "$OUT/$db.dump"
  echo "backed up $db -> $OUT/$db.dump ($(wc -c < "$OUT/$db.dump") bytes)"
done
# prune: keep newest 14 directories
ls -1d "$ROOT"/backups/*/ 2>/dev/null | sort | head -n -14 | while read -r old; do rm -rf "$old"; echo "pruned $old"; done
