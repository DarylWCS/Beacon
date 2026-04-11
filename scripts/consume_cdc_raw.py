#!/usr/bin/env python3
"""Consume and display raw CDC events from all cdc.csnx.* Redis Streams."""

import json
import os
import signal
import sys

import redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
STREAM_PREFIX = os.getenv("STREAM_PREFIX", "cdc.csnx")

running = True


def signal_handler(sig, frame):
    global running
    running = False


def main():
    signal.signal(signal.SIGINT, signal_handler)

    r = redis.from_url(REDIS_URL, decode_responses=True)

    # Discover CDC streams
    streams = set()
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor, match=f"{STREAM_PREFIX}.*", count=100, _type="stream")
        streams.update(keys)
        if cursor == 0:
            break

    # Filter out the output stream
    streams = sorted(s for s in streams if not s.endswith(".events"))

    if not streams:
        print(f"No {STREAM_PREFIX}.* streams found yet.")
        print("Streams will appear after the first change on a monitored table.")
        return

    print(f"Reading from {len(streams)} CDC streams:")
    for s in streams:
        print(f"  - {s}")
    print("Press Ctrl+C to stop.\n")

    # Start reading from the beginning
    last_ids = {s: "0-0" for s in streams}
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

                table = stream_name.replace(f"{STREAM_PREFIX}.", "")
                op = value.get("op", "?")
                op_name = {"c": "INSERT", "u": "UPDATE", "d": "DELETE", "r": "READ"}.get(op, op)

                print(f"--- #{count} [{table}] {op_name} (id={msg_id}) ---")
                payload = value
                if op in ("c", "u", "r"):
                    print(json.dumps(payload.get("after", payload), indent=2, default=str))
                elif op == "d":
                    print(json.dumps(payload.get("before", payload), indent=2, default=str))
                print()

    print(f"\nRead {count} raw CDC events total.")


if __name__ == "__main__":
    main()
