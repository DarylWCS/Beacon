#!/usr/bin/env python3
"""Consume and display normalized CT events from the ct.events Redis Stream."""

import json
import os
import signal
import sys

import redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
STREAM = os.getenv("OUTPUT_STREAM", "ct.events")

running = True


def signal_handler(sig, frame):
    global running
    running = False


def main():
    signal.signal(signal.SIGINT, signal_handler)

    r = redis.from_url(REDIS_URL, decode_responses=True)

    print(f"Consuming from '{STREAM}' on {REDIS_URL}...")
    print("Press Ctrl+C to stop.\n")

    last_id = "0-0"
    count = 0

    while running:
        results = r.xread({STREAM: last_id}, count=100, block=1000)
        if not results:
            continue

        for stream_name, messages in results:
            for msg_id, fields in messages:
                count += 1
                last_id = msg_id

                raw = fields.get("data", "{}")
                value = json.loads(raw)

                event_type = value.get("event_type", "")
                print(f"--- Event #{count} (type={event_type}, id={msg_id}) ---")
                print(json.dumps(value, indent=2))
                print()

    print(f"\nConsumed {count} events total.")


if __name__ == "__main__":
    main()
