"""Move batch feeds from one ClickHouse connection to another.

WHY THIS EXISTS

A feed names its target server through `target_connection_id`. There is no bulk
update: ct_api offers `PUT /batch-feeds/{id}` and nothing else. Moving ~115 feeds
from the local container to ClickHouse Cloud by hand in the UI is 115 edits, and
115 more to come back.

Connection names cannot be changed (ct_api rejects a rename, because CDC resolves
connections by name), so repointing the existing `clickhouse-local` record would
leave a connection called "local" pointing at Cloud. Hence: make a second
connection, and use this to move the feeds onto it.

USAGE

    python scripts/repoint_feeds.py list
    python scripts/repoint_feeds.py repoint --from clickhouse-local --to clickhouse-cloud
    python scripts/repoint_feeds.py repoint --from clickhouse-local --to clickhouse-cloud --yes

`list` shows every feed grouped by the connection it currently writes to.
`repoint` prints what it would change and does nothing until you add --yes.
To roll back, swap --from and --to.

--load-mode limits the move to cdc or batch feeds; the default is all of them.
"""

import argparse
import os
import sys

import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
TIMEOUT = 30


def connections() -> list[dict]:
    r = requests.get(f"{CT_API}/connections", timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def feeds(load_mode: str | None) -> list[dict]:
    params = {"load_mode": load_mode} if load_mode else {}
    r = requests.get(f"{CT_API}/batch-feeds", params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def resolve(conns: list[dict], wanted: str) -> dict:
    """Find one connection by exact name, or by id. Exits with the list on a miss."""
    for c in conns:
        if c.get("name") == wanted or c.get("id") == wanted:
            return c
    print(f"No connection called {wanted!r}. Connections that exist:")
    for c in sorted(conns, key=lambda x: x.get("name") or ""):
        print(f"  {c.get('name')}   (id {c.get('id')})")
    sys.exit(2)


def cmd_list(args) -> int:
    conns = {c["id"]: c for c in connections()}
    grouped: dict[str, list[dict]] = {}
    for f in feeds(args.load_mode):
        grouped.setdefault(f.get("target_connection_id") or "(none set)", []).append(f)

    for conn_id, fs in sorted(grouped.items(), key=lambda kv: len(kv[1]), reverse=True):
        name = conns.get(conn_id, {}).get("name", conn_id)
        params = conns.get(conn_id, {}).get("params", {}) or {}
        where = f"{params.get('host', '?')}:{params.get('port', '?')} secure={params.get('secure', '?')}"
        enabled = sum(1 for f in fs if f.get("enabled"))
        print(f"\n{name}  --  {where}")
        print(f"  {len(fs)} feeds, {enabled} enabled")
        for f in sorted(fs, key=lambda x: x.get("target_table") or "")[:5]:
            print(f"    {f.get('target_schema')}.{f.get('target_table')}  ({f.get('load_mode')})")
        if len(fs) > 5:
            print(f"    ... and {len(fs) - 5} more")
    return 0


def cmd_repoint(args) -> int:
    conns = connections()
    src = resolve(conns, args.src)
    dst = resolve(conns, args.dst)
    if src["id"] == dst["id"]:
        print("--from and --to are the same connection. Nothing to do.")
        return 1

    moving = [f for f in feeds(args.load_mode) if f.get("target_connection_id") == src["id"]]
    if not moving:
        print(f"No feeds are pointing at {src['name']!r}. Nothing to do.")
        return 0

    dp = dst.get("params", {}) or {}
    print(f"{len(moving)} feeds would move")
    print(f"  from  {src['name']}")
    print(f"  to    {dst['name']}  ({dp.get('host', '?')}:{dp.get('port', '?')} "
          f"secure={dp.get('secure', '?')})")
    if str(dp.get("secure", "")).lower() not in ("true", "1", "yes", "on"):
        print("\n  WARNING: the target connection does not have secure set. ClickHouse")
        print("  Cloud needs secure true and port 8443. ct_batch falls back to 8123")
        print("  plaintext when those fields are blank, and the connection will fail.")

    if not args.yes:
        print("\nDry run. Nothing changed. Add --yes to apply.")
        return 0

    ok, failed = 0, []
    for f in moving:
        try:
            r = requests.put(
                f"{CT_API}/batch-feeds/{f['id']}",
                json={"target_connection_id": dst["id"]},
                timeout=TIMEOUT,
            )
            r.raise_for_status()
            ok += 1
        except Exception as e:
            failed.append((f.get("target_table"), str(e)))

    print(f"\n{ok} feeds moved to {dst['name']}")
    if failed:
        print(f"{len(failed)} failed:")
        for table, err in failed:
            print(f"  ! {table}: {err}")
        print("\nRe-run to retry the failures; feeds already moved are skipped.")
        return 1

    print("\nRestart the writers so they create the tables on the new server:")
    print("  docker compose up -d cdc-service ct-replica-raw ct-replica-current ct-batch")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--load-mode", choices=["cdc", "batch"],
                   help="limit to one kind of feed (default: all)")
    sub = p.add_subparsers(dest="cmd", required=True)

    l = sub.add_parser("list", help="show feeds grouped by the connection they write to")
    l.set_defaults(fn=cmd_list)

    r = sub.add_parser("repoint", help="move feeds from one connection to another")
    r.add_argument("--from", dest="src", required=True, help="connection name or id to move off")
    r.add_argument("--to", dest="dst", required=True, help="connection name or id to move to")
    r.add_argument("--yes", action="store_true", help="apply the change (default is a dry run)")
    r.set_defaults(fn=cmd_repoint)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
