"""Convert cdc batch feeds from a DB2 source to a CSV snapshot source.

WHY THIS EXISTS

The customer's daily CSV snapshots are the source of truth for the tables they cover,
and they share primary-key space with the existing CPY_CD='CLICK' test data. CSV rows
carry a commitseq in a reserved high band (ct_csv_feed/sequence.py), so on a colliding
key they outrank any DB2 change permanently. Leaving both sources live would make DB2's
changes visible in <t>_raw and invisible in <t>_current forever -- so the DB2 side has
to stop, and the cleanest way to stop it is to convert the feed rather than to add a
second one.

Converting in place keeps one cdc feed per source table (the rule in CLAUDE.md) and
keeps the column list, primary key and target tables exactly as they are -- they were
regenerated from the CLICKS catalog with exact DECIMAL(p,s) and nothing about them
changes. It also makes the poller disengage on its own: with no DB2 schema/table in
source_config, the table drops out of the CD registry on the next reconcile and the
stored offset is kept.

USAGE

    python scripts/convert_feeds_to_csv.py list
    python scripts/convert_feeds_to_csv.py convert --connection csv-customer SCWT_TASK
    python scripts/convert_feeds_to_csv.py convert --connection csv-customer --all --yes
    python scripts/convert_feeds_to_csv.py restore --from feed_backup_20260929T120000.json

`convert` prints what it would change and does nothing until you add --yes. Every run
writes a backup of the original feed rows first; `restore` puts them back.

AFTER CONVERTING, per feed:
    1. drop the first snapshot into the csv connection's root
    2. Seed Now on the feed (loads it straight into ClickHouse, bypassing ct.replica)
    3. docker compose exec ct-csv-feed python service.py adopt <FEED>
Then the daily drops are picked up automatically.

ROLLBACK IS NOT FREE. Restoring the DB2 source resumes polling from the stored offset,
but those changes carry DB2-magnitude commitseqs, which now lose to every CSV row
already written to <t>_current. A clean rollback means rebuilding the table
(scripts/rebuild_replica_tables.py), not just restoring the feed.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
TIMEOUT = 30

# Fields PUT /batch-feeds/{id} accepts. Anything else on the response (id, timestamps,
# watermark_value, column ids) is server-owned and must not be echoed back.
MUTABLE = (
    "name", "description", "source_type", "source_config", "target_type", "target_config",
    "target_schema", "target_table", "load_mode", "watermark_column", "snapshot_date_column",
    "primary_key_columns", "schedule_cron", "enabled", "batch_size", "auto_create_target",
    "keep_history", "retention_months", "source_connection_id", "target_connection_id",
)


def api_get(path, **params):
    r = requests.get(f"{CT_API}{path}", params=params or None, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def feeds() -> list[dict]:
    return api_get("/batch-feeds", load_mode="cdc")


def connections() -> list[dict]:
    return api_get("/connections")


def payload(feed: dict) -> dict:
    """The mutable subset of a feed, with its columns in the shape PUT expects."""
    body = {k: feed.get(k) for k in MUTABLE}
    body["columns"] = [
        {
            "source_column": c["source_column"],
            "source_type": c.get("source_type"),
            "target_column": c["target_column"],
            "target_type": c["target_type"],
            "transform": c.get("transform"),
            "nullable": c.get("nullable", True),
            "is_primary_key": c.get("is_primary_key", False),
            "ordinal": c.get("ordinal", i),
        }
        for i, c in enumerate(sorted(feed.get("columns", []), key=lambda c: c.get("ordinal", 0)))
    ]
    return body


def csv_source_config(feed: dict, args) -> dict:
    """Build the file spec, keeping the DB2 schema/table only as a label.

    They are *not* kept under "schema"/"table": ReplicaFeedLoader now ignores non-db2
    feeds by source_type, but leaving live-looking DB2 keys in place would invite
    someone to flip source_type back without thinking about the commitseq consequences.
    """
    old = feed.get("source_config") or {}
    table = str(old.get("table") or feed["target_table"]).upper()
    return {
        "file": args.file_pattern.format(table=table, name=feed["name"]),
        "delimiter": args.delimiter,
        "encoding": args.encoding,
        "null_token": args.null_token,
        "business_date_from": args.business_date_from,
        "missing_rows": args.missing_rows,
        "table": table,                     # cosmetic: stamped on the ct.replica envelope
        "schema": args.label_schema,
        "converted_from_db2": {"schema": old.get("schema"), "table": old.get("table"),
                               "where": old.get("where")},
    }


def backup(rows: list[dict], path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2, default=str)
    print(f"backup written: {path} ({len(rows)} feed(s))")


def cmd_list(args) -> int:
    by_type: dict[str, list[dict]] = {}
    for f in feeds():
        by_type.setdefault(f.get("source_type", "?"), []).append(f)
    for source_type in sorted(by_type):
        group = by_type[source_type]
        print(f"\n{source_type}  ({len(group)} cdc feed(s))")
        for f in sorted(group, key=lambda x: x["name"]):
            cfg = f.get("source_config") or {}
            where = f"  where={cfg['where']!r}" if cfg.get("where") else ""
            src = cfg.get("file") or f"{cfg.get('schema')}.{cfg.get('table')}"
            flag = "" if f.get("enabled") else "  [disabled]"
            print(f"  {f['name']:<34} {src:<40} -> {f['target_schema']}.{f['target_table']}{where}{flag}")
    return 0


def cmd_convert(args) -> int:
    conns = {c["name"]: c for c in connections()}
    conn = conns.get(args.connection)
    if conn is None:
        print(f"no connection named {args.connection!r}. Known: {', '.join(sorted(conns))}", file=sys.stderr)
        return 2
    if conn["conn_type"] != "csv":
        print(f"connection {args.connection!r} is {conn['conn_type']}, not csv", file=sys.stderr)
        return 2

    all_feeds = feeds()
    wanted = set(args.names)
    targets = [
        f for f in all_feeds
        if f.get("source_type") == "db2" and (args.all or f["name"] in wanted)
        and f["name"] not in set(args.exclude)
    ]
    missing = (wanted | set(args.exclude)) - {f["name"] for f in all_feeds}
    if missing:
        print(f"no cdc feed named: {', '.join(sorted(missing))}", file=sys.stderr)
        return 2
    if not targets:
        print("nothing to convert")
        return 0

    print(f"converting {len(targets)} feed(s) onto connection {args.connection!r}:\n")
    planned = []
    for f in targets:
        cfg = csv_source_config(f, args)
        old = f.get("source_config") or {}
        print(f"  {f['name']:<34} {old.get('schema')}.{old.get('table')} -> {cfg['file']}")
        planned.append((f, cfg))

    if not args.yes:
        print("\nnothing changed. Re-run with --yes to apply.")
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    backup_path = args.backup or f"feed_backup_{stamp}.json"
    backup([f for f, _ in planned], backup_path)

    failed = 0
    for f, cfg in planned:
        body = payload(f)
        body["source_type"] = "csv"
        body["source_config"] = cfg
        body["source_connection_id"] = conn["id"]
        try:
            r = requests.put(f"{CT_API}/batch-feeds/{f['id']}", json=body, timeout=TIMEOUT)
            r.raise_for_status()
            print(f"  converted {f['name']}")
        except Exception as e:
            failed += 1
            detail = getattr(getattr(e, "response", None), "text", "")[:300]
            print(f"  FAILED {f['name']}: {e} {detail}", file=sys.stderr)

    print(f"\ndone: {len(planned) - failed} converted, {failed} failed")
    print(f"rollback: python scripts/convert_feeds_to_csv.py restore --from {backup_path}")
    if failed == 0:
        print("\nnext, per feed: drop the first snapshot, press Seed Now, then")
        print("  docker compose exec ct-csv-feed python service.py adopt <FEED>")
    return 1 if failed else 0


def cmd_restore(args) -> int:
    with open(args.backup_file, encoding="utf-8") as fh:
        rows = json.load(fh)
    print(f"restoring {len(rows)} feed(s) from {args.backup_file}:\n")
    for f in rows:
        cfg = f.get("source_config") or {}
        print(f"  {f['name']:<34} back to {cfg.get('schema')}.{cfg.get('table')}")
    if not args.yes:
        print("\nnothing changed. Re-run with --yes to apply.")
        return 0

    print(
        "\nNOTE: restoring the DB2 source resumes polling from the stored offset, but those\n"
        "changes carry DB2-magnitude commitseqs and lose to every CSV row already in\n"
        "<t>_current. If this table has taken CSV data, rebuild it with\n"
        "scripts/rebuild_replica_tables.py rather than trusting the restore alone.\n"
    )
    failed = 0
    for f in rows:
        try:
            r = requests.put(f"{CT_API}/batch-feeds/{f['id']}", json=payload(f), timeout=TIMEOUT)
            r.raise_for_status()
            print(f"  restored {f['name']}")
        except Exception as e:
            failed += 1
            detail = getattr(getattr(e, "response", None), "text", "")[:300]
            print(f"  FAILED {f['name']}: {e} {detail}", file=sys.stderr)
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="show cdc feeds grouped by source type")

    c = sub.add_parser("convert", help="point db2 cdc feeds at csv snapshots")
    c.add_argument("names", nargs="*", help="feed names to convert")
    c.add_argument("--all", action="store_true", help="convert every db2 cdc feed")
    c.add_argument("--exclude", nargs="+", default=[], metavar="NAME",
                   help="feed names to leave on DB2, e.g. a table with no CSV file yet")
    c.add_argument("--connection", required=True, help="name of the csv connection")
    c.add_argument("--file-pattern", default="{table}_*.csv",
                   help="file name or glob; {table} and {name} are substituted (default: %(default)s)")
    c.add_argument("--delimiter", default=",")
    c.add_argument("--encoding", default="utf-8-sig")
    c.add_argument("--null-token", default="")
    c.add_argument("--business-date-from", default="filename", choices=["filename", "mtime"])
    c.add_argument("--missing-rows", default="keep", choices=["keep", "delete"],
                   help="rows a later file leaves out: keep them in ClickHouse (default) or delete them")
    c.add_argument("--label-schema", default="CSV", help="schema label on the ct.replica envelope")
    c.add_argument("--backup", help="backup file path (default: feed_backup_<timestamp>.json)")
    c.add_argument("--yes", action="store_true", help="actually apply the changes")

    r = sub.add_parser("restore", help="put converted feeds back the way they were")
    r.add_argument("--from", dest="backup_file", required=True)
    r.add_argument("--yes", action="store_true")

    args = p.parse_args()
    if args.command == "convert" and not args.all and not args.names:
        p.error("name at least one feed, or pass --all")
    return {"list": cmd_list, "convert": cmd_convert, "restore": cmd_restore}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
