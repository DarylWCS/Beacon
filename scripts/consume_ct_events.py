#!/usr/bin/env python3
"""Consume and display normalized CT events from the output Kafka topic."""

import json
import signal
import sys
from confluent_kafka import Consumer, KafkaError

KAFKA_BOOTSTRAP = "localhost:9092"
TOPIC = "ct.events"
GROUP_ID = "ct-events-viewer"

running = True


def signal_handler(sig, frame):
    global running
    running = False


def main():
    signal.signal(signal.SIGINT, signal_handler)

    print(f"Consuming from '{TOPIC}' on {KAFKA_BOOTSTRAP}...")
    print("Press Ctrl+C to stop.\n")

    consumer = Consumer({
        "bootstrap.servers": KAFKA_BOOTSTRAP,
        "group.id": GROUP_ID,
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([TOPIC])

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
            value = json.loads(msg.value().decode("utf-8"))
            key = msg.key().decode("utf-8") if msg.key() else ""

            print(f"--- Event #{count} (key={key}) ---")
            print(json.dumps(value, indent=2))
            print()

    finally:
        consumer.close()
        print(f"\nConsumed {count} events total.")


if __name__ == "__main__":
    main()
