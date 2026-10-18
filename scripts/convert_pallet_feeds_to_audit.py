"""Convert the two pallet feeds from DB2 snapshot_append to audit-sourced cdc feeds.

Design: docs/superpowers/specs/2026-10-17-pallet-end-of-day-snapshots-design.md (D1, D2).

`csnx-scwt_pallet` and `scwt_pallet_detail` were the last two tables on the old path
(DB2 source, snapshot_append into ct_master.snapshot_pallet*). They become ordinary cdc
feeds into ct_master.scwt_pallet / scwt_pallet_detail whose change source is the CSnx
audit file (SCWA_PALLET*.csv, loaded by ct-csv-feed from an AUDIT_ID watermark), with the
SCWT_PALLET*.csv drop as the snapshot that seeds the first load and checks it.

Converted in place, not added beside: feed names are unique, and the old feeds already
hold the keys and the 60/61-column mapping (built from the CLICKS catalogue, which is
no longer reachable). The old snapshot_pallet* tables are left alone (D14).

USAGE

    python scripts/convert_pallet_feeds_to_audit.py plan
    python scripts/convert_pallet_feeds_to_audit.py convert --yes          # leaves them disabled
    python scripts/convert_pallet_feeds_to_audit.py enable --yes
    python scripts/convert_pallet_feeds_to_audit.py restore --from pallet_feeds_backup_<stamp>.json

`convert` writes a backup of both feed rows first and leaves the feeds DISABLED, so
nothing loads until the replica writers and ct-csv-feed run the new code; `enable` then
turns them on, and ct-csv-feed's next pass seeds and replays them.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
TIMEOUT = 30

FEEDS = {
    "csnx-scwt_pallet": {"target_table": "scwt_pallet", "file": "SCWT_PALLET.csv",
                         "audit": "SCWA_PALLET.csv", "table": "SCWT_PALLET"},
    "scwt_pallet_detail": {"target_table": "scwt_pallet_detail", "file": "SCWT_PALLET_DETAIL.csv",
                           "audit": "SCWA_PALLET_DETAIL.csv", "table": "SCWT_PALLET_DETAIL"},
}
# Fields PUT /batch-feeds/{id} accepts (as scripts/convert_feeds_to_csv.py).
MUTABLE = (
    "name", "description", "source_type", "source_config", "target_type", "target_config",
    "target_schema", "target_table", "load_mode", "watermark_column", "snapshot_date_column",
    "primary_key_columns", "schedule_cron", "enabled", "batch_size", "auto_create_target",
    "keep_history", "retention_months", "source_connection_id", "target_connection_id",
)


def api(method, path, **kw):
    r = requests.request(method, f"{CT_API}{path}", timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r.json() if r.content else None


def current() -> dict[str, dict]:
    return {f["name"]: f for f in api("GET", "/batch-feeds") if f["name"] in FEEDS}


def csv_connection_id(feeds: list[dict]) -> str:
    """The connection the other csv feeds use."""
    ids = {f.get("source_connection_id") for f in feeds if f.get("source_type") == "csv"}
    ids.discard(None)
    if len(ids) != 1:
        raise SystemExit(f"expected one csv connection among the csv feeds, found {sorted(ids)}")
    return ids.pop()


def converted(f: dict, conn_id: str) -> dict:
    spec = FEEDS[f["name"]]
    body = {k: f.get(k) for k in MUTABLE}
    body.update(
        source_type="csv",
        source_connection_id=conn_id,
        load_mode="cdc",
        target_schema="ct_master",
        target_table=spec["target_table"],
        snapshot_date_column=None,
        schedule_cron=None,
        watermark_column=None,
        keep_history=True,
        retention_months=None,
        enabled=False,
        source_config={
            "file": spec["file"], "table": spec["table"], "schema": "CSV",
            "delimiter": ",", "encoding": "cp1252", "null_token": "(null)",
            "business_date_from": "mtime",
            # a pallet absent from a full snapshot has gone (D2); reconcile assumes it
            "missing_rows": "delete",
            # CHAR padding trimmed for these two feeds only (D11)
            "trim_char": True,
            "audit": {"file": spec["audit"], "id": "AUDIT_ID", "action": "AUDIT_ACTION",
                      "date": "AUDIT_DATE", "time": "AUDIT_TIME", "timezone": "Africa/Johannesburg"},
            "converted_from_db2": f.get("source_config") or {},
        },
    )
    return body


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["plan", "convert", "enable", "restore"])
    p.add_argument("--yes", action="store_true")
    p.add_argument("--from", dest="backup")
    a = p.parse_args(argv)

    if a.command == "restore":
        rows = json.load(open(a.backup, encoding="utf-8"))
        for f in rows:
            api("PUT", f"/batch-feeds/{f['id']}", json={k: f.get(k) for k in MUTABLE})
            print(f"restored {f['name']}")
        return 0

    feeds = current()
    missing = set(FEEDS) - set(feeds)
    if missing:
        print(f"no feed named {', '.join(sorted(missing))}", file=sys.stderr)
        return 2

    if a.command == "enable":
        for name, f in feeds.items():
            if f["load_mode"] != "cdc" or not (f.get("source_config") or {}).get("audit"):
                print(f"{name} is not converted yet; run convert first", file=sys.stderr)
                return 2
            print(f"  enable {name}")
            if a.yes:
                api("PUT", f"/batch-feeds/{f['id']}", json={**{k: f.get(k) for k in MUTABLE}, "enabled": True})
        print("done" if a.yes else "nothing changed; add --yes")
        return 0

    conn = csv_connection_id(api("GET", "/batch-feeds"))
    for name, f in feeds.items():
        b = converted(f, conn)
        print(f"  {name}: {f['load_mode']} {f['target_schema']}.{f['target_table']} "
              f"-> cdc ct_master.{b['target_table']}, audit {b['source_config']['audit']['file']}, "
              f"snapshot {b['source_config']['file']}, {len(f.get('columns') or [])} columns, "
              f"key {f['primary_key_columns']}")
    if a.command == "plan" or not a.yes:
        print("nothing changed" + ("" if a.command == "plan" else "; add --yes"))
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    backup = f"pallet_feeds_backup_{stamp}.json"
    with open(backup, "w", encoding="utf-8") as fh:
        json.dump(list(feeds.values()), fh, indent=2, default=str)
    print(f"backup: {backup}")
    for name, f in feeds.items():
        api("PUT", f"/batch-feeds/{f['id']}", json=converted(f, conn))
        print(f"  converted {name} (disabled)")
    print(f"rollback: python scripts/convert_pallet_feeds_to_audit.py restore --from {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
