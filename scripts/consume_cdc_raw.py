#!/usr/bin/env python3
"""Consume and display raw Debezium CDC events from all cdc.csnx.* topics."""

import json
import re
import signal
import sys
from confluent_kafka import Consumer, KafkaError
from confluent_kafka.admin import AdminClient

KAFKA_BOOTSTRAP = "localhost:9092"
TOPIC_PATTERN = re.compile(r"^cdc\.csnx\.CSNX\.")
GROUP_ID = "cdc-raw-viewer"

running = True


def signal_handler(sig, frame):
    global running
    running = False


def main():
    signal.signal(signal.SIGINT, signal_handler)

    admin = AdminClient({"bootstrap.servers": KAFKA_BOOTSTRAP})
    all_topics = admin.list_topics(timeout=5).topics.keys()
    cdc_topics = sorted(t for t in all_topics if TOPIC_PATTERN.match(t))

    if not cdc_topics:
        print("No cdc.csnx.CSNX.* topics found yet.")
        print("Topics will appear after the first change on a monitored table.")
        print(f"All topics: {sorted(all_topics)}")
        return

    print(f"Subscribing to {len(cdc_topics)} CDC topics:")
    for t in cdc_topics:
        print(f"  - {t}")
    print("Press Ctrl+C to stop.\n")

    consumer = Consumer({
        "bootstrap.servers": KAFKA_BOOTSTRAP,
        "group.id": GROUP_ID,
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe(cdc_topics)

    count = 0
    try:
        while running:
            msg = consumer.poll(timeout=1.0)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    continue
                print(f"ERROR: {msg.error()}")
                continue

            count += 1
            topic = msg.topic()
            table = topic.replace("cdc.csnx.", "")
            value = json.loads(msg.value().decode("utf-8"))

            op = value.get("payload", {}).get("op", "?")
            op_name = {"c": "INSERT", "u": "UPDATE", "d": "DELETE", "r": "READ"}.get(op, op)

            print(f"--- #{count} [{table}] {op_name} ---")
            payload = value.get("payload", value)
            # Show after-image for inserts/updates, before-image for deletes
            if op in ("c", "u", "r"):
                print(json.dumps(payload.get("after", payload), indent=2, default=str))
            elif op == "d":
                print(json.dumps(payload.get("before", payload), indent=2, default=str))
            print()

    finally:
        consumer.close()
        print(f"\nConsumed {count} raw CDC events total.")


if __name__ == "__main__":
    main()
