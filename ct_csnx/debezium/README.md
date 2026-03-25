# Debezium DB2 CDC Setup for CSNX

## Overview

This directory contains the Kafka Connect connector configuration for capturing
changes from the CSNX DB2 database using Debezium's DB2 connector.

```
DB2 (CSNX on AIX)
  |
  | ASN capture (CDC tables)
  |
  v
Debezium DB2 Connector (Kafka Connect plugin)
  |
  | Produces change events
  |
  v
Kafka topics: cdc.csnx.CSNX.SHIPMENT_HEADER
              cdc.csnx.CSNX.EXCEPTION_LOG
              cdc.csnx.CSNX.DISPATCH_RECORD
  |
  v
ct_csnx Transformer Service --> Kafka topic: ct.events
```

## Prerequisites

### 1. DB2 Side -- Enable ASN Capture

Debezium's DB2 connector uses IBM's ASN (SQL Replication) capture mechanism.
This must be enabled on the DB2 server for each table you want to capture.

```sql
-- Connect to DB2 as admin
-- Enable CDC for target tables:

CALL ASNCDC.ADDTABLE('CSNX', 'SHIPMENT_HEADER');
CALL ASNCDC.ADDTABLE('CSNX', 'EXCEPTION_LOG');
CALL ASNCDC.ADDTABLE('CSNX', 'DISPATCH_RECORD');

-- Start the ASN capture agent (if not already running):
CALL ASNCDC.REINIT();
```

Verify capture is working:
```sql
SELECT * FROM ASNCDC.IBMSNAP_REGISTER WHERE SOURCE_TABLE IN ('SHIPMENT_HEADER', 'EXCEPTION_LOG', 'DISPATCH_RECORD');
```

### 2. Kafka Connect -- Deploy Debezium DB2 Plugin

Download the Debezium DB2 connector plugin and place it in Kafka Connect's
plugin directory:

```bash
# Download from https://debezium.io/releases/
# Extract to Kafka Connect plugin.path
mkdir -p /opt/kafka-connect/plugins/debezium-db2
cd /opt/kafka-connect/plugins/debezium-db2
# Extract debezium-connector-db2-*.tar.gz here

# Also ensure the DB2 JDBC driver (db2jcc4.jar) is in the plugin directory
```

Restart Kafka Connect to pick up the new plugin.

### 3. Create the Signal Table (Optional)

Debezium uses a signal table for ad-hoc snapshots and incremental snapshots:

```sql
CREATE TABLE CSNX.DEBEZIUM_SIGNAL (
    id VARCHAR(42) NOT NULL PRIMARY KEY,
    type VARCHAR(32) NOT NULL,
    data VARCHAR(2048) NULL
);
```

## Deploying the Connector

### Submit via Kafka Connect REST API

Replace placeholders in `connector-config.json` and submit:

```bash
# Set environment variables
export DB2_HOST=your-db2-host
export DB2_PORT=50000
export DB2_USER=your-user
export DB2_PASSWORD=your-password
export DB2_DATABASE=your-database
export KAFKA_BOOTSTRAP_SERVERS=localhost:9092

# Substitute env vars and submit (using envsubst)
envsubst < connector-config.json | curl -X POST \
  http://localhost:8083/connectors \
  -H "Content-Type: application/json" \
  -d @-
```

### Check connector status

```bash
# List connectors
curl http://localhost:8083/connectors

# Check status
curl http://localhost:8083/connectors/csnx-db2-connector/status

# Check tasks
curl http://localhost:8083/connectors/csnx-db2-connector/tasks
```

### Verify CDC events

```bash
# Consume from a CDC topic to see events
kafka-console-consumer \
  --bootstrap-server localhost:9092 \
  --topic cdc.csnx.CSNX.SHIPMENT_HEADER \
  --from-beginning \
  --max-messages 5
```

## Debezium Event Format

Each event has this structure (with `schemas.enable=false`):

```json
{
  "before": null,
  "after": {
    "CARRIER_CODE": "FedEx",
    "DEST_REGION": "EU",
    "SHIP_COST": "45.50",
    "ON_TIME_FLG": "Y",
    "WEIGHT_KG": "12.3"
  },
  "source": {
    "version": "2.x",
    "connector": "db2",
    "name": "cdc.csnx",
    "ts_ms": 1706000000000,
    "schema": "CSNX",
    "table": "SHIPMENT_HEADER",
    "change_lsn": "...",
    "commit_lsn": "..."
  },
  "op": "c",
  "ts_ms": 1706000000000
}
```

The `ct_csnx` transformer service consumes these events, looks up the CDC
mapping configuration, and produces normalized CT events to `ct.events`.

## Adding New Tables

1. Enable ASN capture on the DB2 table
2. Update `table.include.list` in the connector config (or restart with the new list)
3. Create a CDC Mapping in the Control Tower Config UI
4. The transformer service will automatically pick up the new mapping on its next refresh

## Troubleshooting

- **Connector fails to start**: Check DB2 JDBC connectivity and ASN capture status
- **No events appearing**: Verify ASN capture agent is running, check connector task status
- **Events but no CT events**: Check transformer service logs, verify CDC mapping is active
- **Schema changes**: Debezium handles DDL changes automatically; the transformer uses column names from the mapping config
