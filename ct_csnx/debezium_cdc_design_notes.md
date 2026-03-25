# Debezium CDC Design Notes

## Decision: Debezium for DB2 Change Data Capture

Use Debezium's DB2 connector to capture changes from DB2 on AIX and publish them to Kafka. This avoids writing a custom log reader and provides production-grade CDC out of the box.

## DB2 on AIX Compatibility

Debezium's DB2 connector targets DB2 for LUW (Linux, Unix, Windows). AIX is a Unix platform so falls under that umbrella. Key points:

- **Debezium doesn't run on the DB2 host** — it runs as a Kafka Connect plugin on its own JVM (typically Linux), connecting to DB2 remotely via JDBC
- **DB2 on AIX supports ASN capture** — this is core DB2 for LUW functionality and AIX is IBM's flagship Unix platform for DB2
- **Verify against your specific DB2 version** — confirm it supports ASN capture tables (ASNCDC) and check Debezium docs for tested DB2 versions
- **Recommend a proof-of-concept** against a non-production instance before committing

Fallback: if compatibility issues arise, a polling-based Python approach using ibm_db with timestamp-based change detection would work — it only needs JDBC/ODBC access with no platform dependency.

## Implementation Steps

1. **DB2 side** — enable ASN capture on the tables you care about
2. **Kafka Connect side** — deploy Debezium's DB2 connector with config specifying which tables/columns to capture
3. **Event normalisation** — transform Debezium's change event envelope into the common event format before writing to Kafka

## Event Normalisation Strategy

Multiple data sources will write to the same Kafka topic(s). All events should be normalised into a common format **before** they hit Kafka, so the consumer doesn't need source-specific logic.

For Debezium, use a **Single Message Transform (SMT)** — a lightweight transformation that runs inside Kafka Connect before the message is written to the topic. Debezium supports custom SMTs, so the change event envelope can be reshaped into the standard event format without deploying additional services.

For non-Debezium sources, each producer is responsible for serialising into the same common event schema before publishing.

```
DB2 (Debezium) --> SMT (normalise) ---\
                                       +--> Kafka (common event format) --> Consumer
Other sources --> serialise -----------/
```

This keeps the consumer simple — one event format, one deserialisation path, no source-specific branching. New sources can be added without touching the consumer.
