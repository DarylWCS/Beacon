#!/usr/bin/env python3
"""Inspect all Redis Streams in the CT system."""

import json
import os
import signal
import sys

import redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")

running = True


def signal_handler(sig, frame):
    global running
    running = False


def main():
    signal.signal(signal.SIGINT, signal_handler)

    r = redis.from_url(REDIS_URL, decode_responses=True)

    # Discover all streams
    streams = set()
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor, match="*", count=100, _type="stream")
        streams.update(keys)
        if cursor == 0:
            break

    if not streams:
        print("No streams found.")
        return

    print(f"Found {len(streams)} stream(s):")
    for s in sorted(streams):
        length = r.xlen(s)
        print(f"  - {s} ({length} entries)")

    print(f"\nReading from all streams... Press Ctrl+C to stop.\n")

    last_ids = {s: "0-0" for s in sorted(streams)}
    count = 0

    while running:
        results = r.xread(last_ids, count=100, block=1000)
        if not results:
            continue

        for stream_name, messages in results:
            for msg_id, fields in messages:
                count += 1
                last_ids[stream_name] = msg_id

                raw = fields.get("data", "{}")
                value = json.loads(raw)

                event_type = value.get("event_type", value.get("op", "?"))
                print(f"--- #{count} [{stream_name}] {event_type} (id={msg_id}) ---")
                print(json.dumps(value, indent=2, default=str))
                print()

    print(f"\nRead {count} entries total.")


if __name__ == "__main__":
    main()
