#!/usr/bin/env python3
"""Send sample Debezium-format CDC events to Kafka for testing the transformer."""

import json
import time
import sys
from confluent_kafka import Producer

KAFKA_BOOTSTRAP = "localhost:9092"

# Debezium CDC topics (must match what the transformer subscribes to)
TOPIC_SHIPMENT = "cdc.csnx.CSNX.SHIPMENT_HEADER"
TOPIC_EXCEPTION = "cdc.csnx.CSNX.EXCEPTION_LOG"
TOPIC_DISPATCH = "cdc.csnx.CSNX.DISPATCH_RECORD"


def make_debezium_event(op, table, schema="CSNX", before=None, after=None, ts_ms=None):
    """Build a Debezium-format change event envelope."""
    return {
        "before": before,
        "after": after,
        "source": {
            "version": "2.5.0",
            "connector": "db2",
            "name": "cdc.csnx",
            "ts_ms": ts_ms or int(time.time() * 1000),
            "schema": schema,
            "table": table,
        },
        "op": op,
        "ts_ms": ts_ms or int(time.time() * 1000),
    }


def delivery_callback(err, msg):
    if err:
        print(f"  ERROR: {err}")
    else:
        print(f"  -> Sent to {msg.topic()} partition {msg.partition()}")


def send(producer, topic, event):
    key = event.get("source", {}).get("table", "unknown")
    producer.produce(
        topic,
        key=key.encode("utf-8"),
        value=json.dumps(event).encode("utf-8"),
        callback=delivery_callback,
    )
    producer.poll(0)


def main():
    print(f"Connecting to Kafka at {KAFKA_BOOTSTRAP}...")
    producer = Producer({"bootstrap.servers": KAFKA_BOOTSTRAP})

    print("\n=== Test 1: INSERT on SHIPMENT_HEADER (should create delivery event) ===")
    event1 = make_debezium_event(
        op="c",  # INSERT
        table="SHIPMENT_HEADER",
        after={
            "SHIPMENT_ID": "SH001",
            "CARRIER_CODE": "FedEx",
            "DEST_REGION": "EU",
            "SHIP_COST": "45.50",
            "ON_TIME_FLG": "Y",
            "WEIGHT_KG": "12.3",
            "STATUS": "COMPLETED",
            "ORIGIN_LOC": "Sydney",
            "DEST_LOC": "London",
            "SHIPMENT_STATUS": "DELIVERED",
        },
    )
    send(producer, TOPIC_SHIPMENT, event1)

    print("\n=== Test 2: UPDATE on SHIPMENT_HEADER (change column test) ===")
    event2 = make_debezium_event(
        op="u",  # UPDATE
        table="SHIPMENT_HEADER",
        before={
            "SHIPMENT_ID": "SH002",
            "CARRIER_CODE": "DHL",
            "DEST_REGION": "NA",
            "SHIP_COST": "32.00",
            "ON_TIME_FLG": "Y",
            "WEIGHT_KG": "8.5",
            "STATUS": "COMPLETED",
            "SHIPMENT_STATUS": "IN_TRANSIT",
        },
        after={
            "SHIPMENT_ID": "SH002",
            "CARRIER_CODE": "DHL",
            "DEST_REGION": "NA",
            "SHIP_COST": "32.00",
            "ON_TIME_FLG": "N",
            "WEIGHT_KG": "8.5",
            "STATUS": "COMPLETED",
            "SHIPMENT_STATUS": "DELIVERED",
        },
    )
    send(producer, TOPIC_SHIPMENT, event2)

    print("\n=== Test 3: UPDATE where change_columns didn't change (should be SKIPPED) ===")
    event3 = make_debezium_event(
        op="u",
        table="SHIPMENT_HEADER",
        before={
            "SHIPMENT_ID": "SH003",
            "CARRIER_CODE": "UPS",
            "DEST_REGION": "APAC",
            "SHIP_COST": "50.00",
            "ON_TIME_FLG": "Y",
            "WEIGHT_KG": "15.0",
            "STATUS": "COMPLETED",
            "SHIPMENT_STATUS": "DELIVERED",
        },
        after={
            "SHIPMENT_ID": "SH003",
            "CARRIER_CODE": "UPS",
            "DEST_REGION": "APAC",
            "SHIP_COST": "55.00",  # cost changed, but not a watched column
            "ON_TIME_FLG": "Y",    # unchanged
            "WEIGHT_KG": "15.0",
            "STATUS": "COMPLETED",
            "SHIPMENT_STATUS": "DELIVERED",  # unchanged
        },
    )
    send(producer, TOPIC_SHIPMENT, event3)

    print("\n=== Test 4: INSERT on EXCEPTION_LOG (should create exception event) ===")
    event4 = make_debezium_event(
        op="c",
        table="EXCEPTION_LOG",
        after={
            "EXCEPTION_ID": "EX001",
            "SHIPMENT_ID": "SH001",
            "CARRIER_CODE": "FedEx",
            "REGION_CODE": "EU",
            "EXCEPTION_TYPE": "DAMAGE",
            "SEVERITY_LEVEL": "HIGH",
        },
    )
    send(producer, TOPIC_EXCEPTION, event4)

    print("\n=== Test 5: INSERT on DISPATCH_RECORD (inactive mapping -- should be SKIPPED) ===")
    event5 = make_debezium_event(
        op="c",
        table="DISPATCH_RECORD",
        after={
            "DISPATCH_ID": "D001",
            "ORIGIN_LOC": "Melbourne",
            "DEST_LOC": "Tokyo",
            "CARRIER_CODE": "DHL",
            "DISPATCH_DATE": "2025-01-15",
            "TOTAL_COST": "120.00",
        },
    )
    send(producer, TOPIC_DISPATCH, event5)

    print("\n=== Flushing... ===")
    remaining = producer.flush(timeout=10)
    if remaining > 0:
        print(f"WARNING: {remaining} messages not delivered")
    else:
        print("All messages delivered successfully!")

    print("\nDone. Check transformer logs: docker compose logs -f transformer")
    print("Check output events: python scripts/consume_ct_events.py")


if __name__ == "__main__":
    main()
