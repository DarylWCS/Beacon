"""One-off: consolidate every cdc replica into the `ct_master` ClickHouse database.

The `ct` / `ct_master` split was never a rule. `SCWT_TASK` (transactional) sat in
`ct_master` while `SCWT_ITEM_BARCODES`, `SCWT_ITEM_WHSE` and `SCWT_ITEM_PICKSLOT` (master
data) sat in `ct`, so every table added in future needed a judgement call that nothing
downstream actually used. One database removes the decision.

What moves: the enabled `load_mode=cdc` feeds whose `target_schema` is `ct` -- their
`<t>_raw` and `<t>_current` tables and `v_`/`vh_` views. `ct` keeps the `scwt_pallet`
daily snapshot. Disabled feeds are left alone: `csnx-scwt_task` (disabled, full_refresh)
targets `ct.scwt_task`, the name the live `scwt_task_replica` already uses in `ct_master`,
and moving it would be the one name collision in the set.

Why it is cheap: both databases are Atomic, so `RENAME TABLE` across them is
metadata-only -- the table keeps its UUID and its parts are never rewritten.

Views cannot be renamed: a view's body hardcodes `FROM ct.<t>_current`, so the old ones
are dropped and the replica writers rebuild them in the new database on their next
`ensure()` -- changing `target_schema` makes the feed compare unequal, which is what
triggers that.

Run order (the writers MUST be down, or they re-create the tables under the new name
between the config change and the rename):

    docker compose stop ct-replica-raw ct-replica-current ct-batch
    python scripts/move_replicas_to_ct_master.py plan
    python scripts/move_replicas_to_ct_master.py move --yes
    docker compose start ct-replica-raw ct-replica-current ct-batch
    python scripts/move_replicas_to_ct_master.py verify
"""

import argparse
import os
import sys

import clickhouse_connect
import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
SRC_DB = os.getenv("SRC_DB", "ct")
DST_DB = os.getenv("DST_DB", "ct_master")

CH = dict(
    host=os.getenv("CLICKHOUSE_HOST", "localhost"),
    port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
    username=os.getenv("CLICKHOUSE_USER", "ct"),
    password=os.getenv("CLICKHOUSE_PASSWORD", "ct_local_pw"),
    secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
)

RENAME_CHUNK = 20   # one statement per chunk; keeps any failure easy to attribute


def feeds() -> list[dict]:
    """The enabled cdc feeds still pointing at the source database."""
    r = requests.get(CT_API + "/batch-feeds", params={"load_mode": "cdc"}, timeout=30)
    r.raise_for_status()
    return sorted(
        (f for f in r.json() if f.get("enabled") and f["target_schema"] == SRC_DB),
        key=lambda f: f["target_table"],
    )


def client():
    return clickhouse_connect.get_client(**CH)


def _q(ident: str) -> str:
    return "`" + ident.replace("`", "``") + "`"


def tables_and_views(fs: list[dict]) -> tuple[list[str], list[str]]:
    tables, views = [], []
    for f in fs:
        t = f["target_table"]
        tables.append(f"{t}_current")
        views.append(f"v_{t}")
        if f.get("keep_history", True):
            tables.append(f"{t}_raw")
            views.append(f"vh_{t}")
    return tables, views


def cmd_plan(args) -> int:
    fs = feeds()
    tables, views = tables_and_views(fs)
    ch = client()

    existing = {
        r[0] for r in ch.query(
            "SELECT name FROM system.tables WHERE database = %(db)s", parameters={"db": SRC_DB}
        ).result_rows
    }
    clash = {
        r[0] for r in ch.query(
            "SELECT name FROM system.tables WHERE database = %(db)s", parameters={"db": DST_DB}
        ).result_rows
    } & set(tables)

    rows = ch.query(
        "SELECT sum(total_rows) FROM system.tables WHERE database = %(db)s AND name IN %(t)s",
        parameters={"db": SRC_DB, "t": tables},
    ).result_rows[0][0]

    print(f"{len(fs)} enabled cdc feeds in {SRC_DB} -> {DST_DB}")
    print(f"  {len(tables)} tables ({rows} rows) renamed, metadata only")
    print(f"  {len(views)} views dropped and rebuilt by the writers")
    missing = [t for t in tables if t not in existing]
    if missing:
        print(f"  ! {len(missing)} expected tables do not exist: {missing[:5]}")
    if clash:
        print(f"  ! {len(clash)} names already exist in {DST_DB}: {sorted(clash)}")
        return 1
    staying = ch.query(
        "SELECT name FROM system.tables WHERE database = %(db)s AND name NOT IN %(t)s AND name NOT IN %(v)s",
        parameters={"db": SRC_DB, "t": tables, "v": views},
    ).result_rows
    print(f"  {len(staying)} object(s) stay in {SRC_DB}: {[r[0] for r in staying]}")
    return 0


def cmd_move(args) -> int:
    if not args.yes:
        print("Refusing to move without --yes. Run `plan` first.")
        return 1
    fs = feeds()
    tables, views = tables_and_views(fs)
    ch = client()

    for i in range(0, len(tables), RENAME_CHUNK):
        chunk = tables[i:i + RENAME_CHUNK]
        pairs = ", ".join(
            f"{_q(SRC_DB)}.{_q(t)} TO {_q(DST_DB)}.{_q(t)}" for t in chunk
        )
        ch.command(f"RENAME TABLE {pairs}")
        print(f"  renamed {i + len(chunk)}/{len(tables)}")

    for v in views:
        ch.command(f"DROP VIEW IF EXISTS {_q(SRC_DB)}.{_q(v)}")
    print(f"  dropped {len(views)} stale views in {SRC_DB}")

    # Config last: until this lands, a writer coming back up would re-create the tables in
    # SRC_DB, which is the recoverable direction. Through the API rather than straight SQL
    # so the load-mode rules run and `updated_at` moves -- the writers compare the whole
    # feed, and an unchanged `updated_at` is what a stale snapshot looks like.
    for f in fs:
        r = requests.put(f"{CT_API}/batch-feeds/{f['id']}", json={"target_schema": DST_DB}, timeout=30)
        r.raise_for_status()
    print(f"  repointed {len(fs)} feeds to {DST_DB}")

    print("\nStart the writers so they rebuild the views:")
    print("  docker compose start ct-replica-raw ct-replica-current ct-batch")
    return 0


def cmd_verify(args) -> int:
    ch = client()
    problems = []

    r = requests.get(CT_API + "/batch-feeds", params={"load_mode": "cdc"}, timeout=30)
    r.raise_for_status()
    left = [f["name"] for f in r.json() if f.get("enabled") and f["target_schema"] == SRC_DB]
    if left:
        problems.append(f"{len(left)} enabled cdc feeds still point at {SRC_DB}: {left[:5]}")

    stale = ch.query(
        "SELECT name FROM system.tables WHERE database = %(db)s "
        "AND (name LIKE '%%\\_raw' OR name LIKE '%%\\_current' OR name LIKE 'v\\_%%' OR name LIKE 'vh\\_%%')",
        parameters={"db": SRC_DB},
    ).result_rows
    if stale:
        problems.append(f"{len(stale)} replica objects left in {SRC_DB}: {[s[0] for s in stale][:5]}")

    # every _current must have its view, and the view must read the new database
    bad_views = ch.query(
        "SELECT t.name FROM system.tables t WHERE t.database = %(db)s AND t.name LIKE '%%\\_current' "
        "AND NOT EXISTS (SELECT 1 FROM system.tables v WHERE v.database = %(db)s "
        "AND v.name = concat('v_', substring(t.name, 1, length(t.name) - 8)))",
        parameters={"db": DST_DB},
    ).result_rows
    if bad_views:
        problems.append(f"{len(bad_views)} _current tables without a v_ view: {[b[0] for b in bad_views][:5]}")

    crossed = ch.query(
        "SELECT name FROM system.tables WHERE database = %(dst)s AND engine = 'View' "
        "AND position(create_table_query, %(ref)s) > 0",
        parameters={"dst": DST_DB, "ref": f"FROM {SRC_DB}."},
    ).result_rows
    if crossed:
        problems.append(f"{len(crossed)} views in {DST_DB} still read {SRC_DB}: {[c[0] for c in crossed][:5]}")

    if problems:
        print("problems:")
        for p in problems:
            print(f"  {p}")
        return 1
    n = ch.query(
        "SELECT countIf(engine LIKE '%%MergeTree%%'), countIf(engine = 'View'), "
        "sum(total_rows) FROM system.tables WHERE database = %(db)s",
        parameters={"db": DST_DB},
    ).result_rows[0]
    print(f"{DST_DB}: {n[0]} tables, {n[1]} views, {n[2]} rows. Nothing left behind in {SRC_DB}.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan", help="what would move, and what would stay")
    p = sub.add_parser("move", help="rename the tables, drop the views, repoint the feeds")
    p.add_argument("--yes", action="store_true")
    sub.add_parser("verify", help="nothing left behind, every view rebuilt")
    args = ap.parse_args()
    return {"plan": cmd_plan, "move": cmd_move, "verify": cmd_verify}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
