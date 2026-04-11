#!/usr/bin/env bash
# Register the Debezium DB2 connector with Kafka Connect.
# Usage: ./scripts/register-connector.sh [connect-url]

set -euo pipefail

CONNECT_URL="${1:-http://localhost:8083}"
CONFIG_FILE="$(dirname "$0")/../ct_csnx/debezium/connector-config.json"

echo "Waiting for Kafka Connect at ${CONNECT_URL}..."
until curl -sf "${CONNECT_URL}/connectors" > /dev/null 2>&1; do
  sleep 2
done
echo "Kafka Connect is ready."

# Check if connector already exists
CONNECTOR_NAME=$(jq -r '.name' "$CONFIG_FILE")
if curl -sf "${CONNECT_URL}/connectors/${CONNECTOR_NAME}" > /dev/null 2>&1; then
  echo "Connector '${CONNECTOR_NAME}' already exists. Updating config..."
  jq '.config' "$CONFIG_FILE" | curl -sf -X PUT \
    "${CONNECT_URL}/connectors/${CONNECTOR_NAME}/config" \
    -H "Content-Type: application/json" \
    -d @-
else
  echo "Creating connector '${CONNECTOR_NAME}'..."
  curl -sf -X POST \
    "${CONNECT_URL}/connectors" \
    -H "Content-Type: application/json" \
    -d @"$CONFIG_FILE"
fi

echo ""
echo "Connector status:"
curl -s "${CONNECT_URL}/connectors/${CONNECTOR_NAME}/status" | jq .
