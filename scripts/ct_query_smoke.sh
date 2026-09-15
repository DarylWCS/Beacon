#!/usr/bin/env bash
#
# ct_query_smoke.sh — create a throwaway CT Query API client and exercise both
# query tiers end-to-end, then verify the audit trail landed.
#
# This doubles as living documentation of how a consumer (Power BI / anyLogistix)
# authenticates and calls ct-query. It provisions its own API key via ct-api,
# so nothing needs to be clicked in the Config UI.
#
# Prerequisites:
#   - ct-api reachable (default http://localhost:8001) and ct-query reachable
#     (default http://localhost:8003), both up via `docker compose up -d`.
#   - The read-only ClickHouse user + query connection cutover is done (or
#     ct-query is falling back to the event connection) — see
#     docs/ct-query-api.md "Ops runbook".
#   - jq installed (for parsing the create-client response).
#
# Usage:
#   scripts/ct_query_smoke.sh
#   API_BASE=http://host:8001 QUERY_BASE=http://host:8003 DATASET=task_completed_raw \
#     scripts/ct_query_smoke.sh
#
# Note on the created client: the ct-api api_clients table is revoke-only (there
# is no DELETE endpoint), so this script REVOKES the throwaway client at the end
# rather than deleting it. A revoked client is inert (its key 401s within the
# registry refresh window) but the row remains. Re-runs create a fresh
# uniquely-named client each time so they never collide on the unique name.

set -euo pipefail

API_BASE="${API_BASE:-http://localhost:8001}"
QUERY_BASE="${QUERY_BASE:-http://localhost:8003}"
DATASET="${DATASET:-task_completed_raw}"          # an auto-derived <event>_raw dataset
# Unique per run so repeated runs don't 409 on the unique client name.
CLIENT_NAME="${CLIENT_NAME:-smoke-$(date +%Y%m%d-%H%M%S)}"

api="${API_BASE%/}/api/v1"
q="${QUERY_BASE%/}"

echo "== ct-query smoke test =="
echo "ct-api:   $api"
echo "ct-query: $q"
echo "client:   $CLIENT_NAME"
echo "dataset:  $DATASET"
echo

# ---------------------------------------------------------------------------
# 1. Create a throwaway client scoped to all datasets + the raw-SQL tier.
#    POST /api-clients returns the full api_key EXACTLY ONCE (never again).
# ---------------------------------------------------------------------------
echo "-- 1. create client --"
create_resp="$(curl -sS -X POST "$api/api-clients" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"$CLIENT_NAME\",\"description\":\"ephemeral smoke-test client\",\"scopes\":[\"dataset:*\",\"sql\"]}")"

KEY="$(echo "$create_resp" | jq -r '.api_key')"
CLIENT_ID="$(echo "$create_resp" | jq -r '.id')"
if [[ -z "$KEY" || "$KEY" == "null" ]]; then
  echo "FAILED to create client. Response was:" >&2
  echo "$create_resp" >&2
  exit 1
fi
echo "client id: $CLIENT_ID"
echo "api key:   ${KEY:0:12}…  (full key held only in this shell)"
echo

# Revoke on exit no matter how the script ends (keeps the shared DB tidy-ish).
cleanup() {
  echo
  echo "-- cleanup: revoke client $CLIENT_ID --"
  curl -sS -o /dev/null -w "revoke HTTP %{http_code}\n" \
    -X POST "$api/api-clients/$CLIENT_ID/revoke" || true
}
trap cleanup EXIT

# The registry refreshes on an interval (CLIENT_REFRESH_INTERVAL_S, default 30s),
# so a brand-new key may 401 until ct-query next polls ct-api. Poll /v1/whoami
# until the key is recognized (or give up after ~40s).
echo "-- 2. wait for ct-query to see the new key (registry refresh) --"
for i in $(seq 1 20); do
  code="$(curl -sS -o /dev/null -w '%{http_code}' "$q/v1/whoami" -H "X-API-Key: $KEY")"
  if [[ "$code" == "200" ]]; then
    echo "recognized after ~$(( (i-1) * 2 ))s"
    break
  fi
  sleep 2
done
curl -sS "$q/v1/whoami" -H "X-API-Key: $KEY"; echo
echo

# Small helper: print a labeled request with its HTTP status and body.
call() {  # call METHOD URL [curl args...]
  local method="$1"; local url="$2"; shift 2
  echo "\$ curl -X $method $url"
  curl -sS -X "$method" "$url" -H "X-API-Key: $KEY" -w '\n[HTTP %{http_code}]\n' "$@"
  echo
}

# ---------------------------------------------------------------------------
# 3. Tier 1 — curated dataset endpoints.
# ---------------------------------------------------------------------------
echo "-- 3. tier 1: list datasets visible to this key --"
call GET "$q/v1/datasets"

echo "-- 3a. tier 1: JSON rows --"
call GET "$q/v1/datasets/$DATASET?limit=5"

echo "-- 3b. tier 1: CSV (streamed, what anyLogistix pulls) --"
call GET "$q/v1/datasets/$DATASET?limit=5&format=csv"

# ---------------------------------------------------------------------------
# 4. Tier 2 — restricted SQL. One allowed query, one that MUST be rejected.
# ---------------------------------------------------------------------------
echo "-- 4a. tier 2: allowed SELECT (expect 200) --"
call POST "$q/v1/sql" \
  -H 'Content-Type: application/json' \
  -d "{\"query\":\"SELECT count() FROM $DATASET\"}"

echo "-- 4b. tier 2: forbidden system table (expect 400 from the validator) --"
call POST "$q/v1/sql" \
  -H 'Content-Type: application/json' \
  -d '{"query":"SELECT * FROM system.users"}'

echo "-- 4c. tier 2: foreign database qualifier (expect 400) --"
call POST "$q/v1/sql" \
  -H 'Content-Type: application/json' \
  -d "{\"query\":\"SELECT * FROM otherdb.$DATASET\"}"

# ---------------------------------------------------------------------------
# 5. Auth failure sanity checks.
# ---------------------------------------------------------------------------
echo "-- 5a. no key (expect 401) --"
curl -sS -o /dev/null -w '[HTTP %{http_code}]\n' "$q/v1/datasets"
echo "-- 5b. bogus key (expect 401) --"
curl -sS -o /dev/null -w '[HTTP %{http_code}]\n' "$q/v1/datasets" -H 'X-API-Key: ctq_not_a_real_key'
echo

# ---------------------------------------------------------------------------
# 6. Health + audit-trail note.
# ---------------------------------------------------------------------------
echo "-- 6. healthz --"
curl -sS "$q/healthz"; echo
echo
echo "Audit rows for these calls flush to ClickHouse ct_events.api_audit_log"
echo "within AUDIT_FLUSH_INTERVAL_S (default 5s). Verify with, e.g.:"
echo
echo "  SELECT client_name, endpoint, status, query_text"
echo "  FROM ct_events.api_audit_log"
echo "  WHERE client_name = '$CLIENT_NAME'"
echo "  ORDER BY timestamp DESC"
echo
echo "(Every call above should appear — including the 400s and 401s.)"
