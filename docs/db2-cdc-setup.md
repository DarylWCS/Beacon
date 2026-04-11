# DB2 CDC Setup Checklist for Debezium

This guide covers the DB2 configuration required to enable Change Data Capture (CDC) via Debezium for the Control Tower pipeline.

**Target Database:** CSNXCQA on 34.60.17.146:50000

---

## 1. Enable ASN Capture (One-Time Setup)

Verify ASN capture is installed on the DB2 instance:

```sql
SELECT * FROM SYSIBM.SYSTABLES WHERE CREATOR = 'ASNCDC';
```

If no results, ASN capture needs to be installed by a DBA.

Create the ASN control tables (if not already present):

```sql
-- Run as db2inst1 or DBA
CALL ASNCDC.ASNCDCSETUP('CSNX');
```

---

## 2. Enable CDC on Each Table

Register each table that needs change capture:

```sql
CALL ASNCDC.ADDTABLE('CSNX', 'SCWT_ITEM_MOVEMENT');
CALL ASNCDC.ADDTABLE('CSNX', 'SCWT_TASK');
CALL ASNCDC.ADDTABLE('CSNX', 'SCWT_ADJUSTMENT');
CALL ASNCDC.ADDTABLE('CSNX', 'SCWT_ASSIGN_DETAIL');
CALL ASNCDC.ADDTABLE('CSNX', 'SCWT_ASSIGN_HEADER');
```

Reinitialize the capture agent after adding tables:

```sql
CALL ASNCDC.REINIT();
```

---

## 3. Verify CDC is Active

Check registered tables:

```sql
SELECT SOURCE_OWNER, SOURCE_TABLE, CD_OWNER, CD_TABLE
FROM ASNCDC.IBMSNAP_REGISTER
WHERE SOURCE_OWNER = 'CSNX';
```

Should show a row for each registered table.

Check the capture agent is running:

```sql
SELECT STATE FROM ASNCDC.IBMSNAP_CAPMON
ORDER BY MONITOR_TIME DESC
FETCH FIRST 1 ROW ONLY;
```

Test by making a change and checking the CD table:

```sql
-- Insert or update a row in SCWT_ITEM_MOVEMENT, then:
SELECT * FROM ASNCDC.CDC_CSNX_SCWT_ITEM_MOVEMENT
ORDER BY IBMSNAP_COMMITSEQ DESC
FETCH FIRST 5 ROWS ONLY;
```

---

## 4. Create Debezium Signal Table (Optional but Recommended)

The signal table allows Debezium to perform ad-hoc and incremental snapshots:

```sql
CREATE TABLE CSNX.DEBEZIUM_SIGNAL (
    id VARCHAR(42) NOT NULL PRIMARY KEY,
    type VARCHAR(32) NOT NULL,
    data VARCHAR(2048) NULL
);
```

Register the signal table for CDC:

```sql
CALL ASNCDC.ADDTABLE('CSNX', 'DEBEZIUM_SIGNAL');
CALL ASNCDC.REINIT();
```

---

## 5. Network and Permissions

- DB2 must be reachable from the Kafka Connect host on port **50000**
- The **db2inst1** user must have SELECT access on all registered tables
- The **db2inst1** user must have access to the ASNCDC schema tables

Test connectivity from the Kafka Connect host:

```bash
# From the machine running Kafka Connect:
nc -zv 34.60.17.146 50000
```

---

## 6. Deploy Debezium Connector

### Prerequisites

1. **DB2 JDBC driver** (`db2jcc4.jar`) must be in the Kafka Connect plugins directory
2. **Debezium DB2 connector** plugin must be installed in Kafka Connect

```bash
# Download from https://debezium.io/releases/
mkdir -p /opt/kafka-connect/plugins/debezium-db2
# Extract debezium-connector-db2-*.tar.gz into the directory
# Copy db2jcc4.jar into the same directory
```

Restart Kafka Connect to pick up the new plugin.

### Submit Connector Config

The connector configuration template is at `ct_csnx/debezium/connector-config.json`.

Set environment variables and submit:

```bash
export DB2_HOST=34.60.17.146
export DB2_PORT=50000
export DB2_USER=db2inst1
export DB2_PASSWORD=WC55pwd1
export DB2_DATABASE=CSNXCQA
export KAFKA_BOOTSTRAP_SERVERS=localhost:9092

envsubst < ct_csnx/debezium/connector-config.json | curl -X POST \
  http://kafka-connect-host:8083/connectors \
  -H "Content-Type: application/json" \
  -d @-
```

### Verify Connector Status

```bash
# List connectors
curl http://kafka-connect-host:8083/connectors

# Check status
curl http://kafka-connect-host:8083/connectors/csnx-db2-connector/status

# Check tasks
curl http://kafka-connect-host:8083/connectors/csnx-db2-connector/tasks
```

---

## 7. Verify End-to-End

### Check CDC Topics in Kafka

```bash
kafka-topics --bootstrap-server localhost:9092 --list | grep cdc.csnx
```

Expected topics:
- `cdc.csnx.CSNX.SCWT_ITEM_MOVEMENT`
- `cdc.csnx.CSNX.SCWT_TASK`
- `cdc.csnx.CSNX.SCWT_ADJUSTMENT`
- `cdc.csnx.CSNX.SCWT_ASSIGN_DETAIL`
- `cdc.csnx.CSNX.SCWT_ASSIGN_HEADER`
- `cdc.csnx.schema-history`

### Consume Raw CDC Events

```bash
kafka-console-consumer \
  --bootstrap-server localhost:9092 \
  --topic cdc.csnx.CSNX.SCWT_ITEM_MOVEMENT \
  --from-beginning \
  --max-messages 5
```

### Check Transformer Processing

```bash
docker compose logs -f transformer
```

Should show events being consumed and transformed.

### Check Normalized Output

```bash
python scripts/consume_ct_events.py
```

Should show normalized CT events with correct field mappings and transforms.

### Make a Test Change

```sql
-- In DB2:
UPDATE CSNX.SHIPMENT_HEADER
SET ON_TIME_FLG = 'N', SHIPMENT_STATUS = 'DELAYED'
WHERE SHIPMENT_ID = 'TEST001';
```

Then verify:
1. Raw CDC event appears in `cdc.csnx.CSNX.SCWT_ITEM_MOVEMENT` topic
2. Transformer logs show the event being processed
3. Normalized event appears in `ct.events` topic

---

## Troubleshooting

| Issue | Check |
|---|---|
| Connector fails to start | Verify DB2 JDBC connectivity and ASN capture status |
| No events appearing in Kafka | Check ASN capture agent is running (`IBMSNAP_CAPMON`) |
| Events in Kafka but not in ct.events | Check transformer logs, verify CDC mapping is active in the UI |
| Connector shows FAILED status | Check Kafka Connect logs for DB2 connection errors |
| Schema changes on DB2 tables | Debezium handles DDL changes automatically |
| Need to re-snapshot a table | Insert a signal into `CSNX.DEBEZIUM_SIGNAL` |

---

## Adding New Tables

1. Enable ASN capture on the DB2 table:
   ```sql
   CALL ASNCDC.ADDTABLE('CSNX', 'NEW_TABLE_NAME');
   CALL ASNCDC.REINIT();
   ```
2. Update `table.include.list` in the Debezium connector config (or submit a new config)
3. Create a **CDC Mapping** in the Control Tower Config UI (`/cdc-mappings/new`)
4. The transformer service will automatically pick up the new mapping on its next refresh (every 30 seconds)
