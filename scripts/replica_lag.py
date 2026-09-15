"""Show replica pipeline health: stream length, consumer-group lag, poller offsets and status.

Usage: python scripts/replica_lag.py [redis://localhost:6379]
"""

import json
import sys

import redis


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "redis://localhost:6379"
    r = redis.from_url(url, decode_responses=True)

    stream = "ct.replica"
    print(f"== {stream}: length={r.xlen(stream) if r.exists(stream) else 0}")
    if r.exists(stream):
        for g in r.xinfo_groups(stream):
            print(f"   group={g['name']:<18} pending={g['pending']:<8} lag={g.get('lag')}  last-delivered={g['last-delivered-id']}")
    dlq = "ct.replica._dlq"
    print(f"== {dlq}: length={r.xlen(dlq) if r.exists(dlq) else 0}")

    for key in ("ct.cdc.offsets", "ct.cdc.status", "ct.replica.status.raw", "ct.replica.status.current"):
        h = r.hgetall(key)
        print(f"== {key} ({len(h)} entries)")
        for field, value in sorted(h.items()):
            try:
                value = json.dumps(json.loads(value))
            except (TypeError, json.JSONDecodeError):
                pass
            print(f"   {field}: {value}")


if __name__ == "__main__":
    main()
