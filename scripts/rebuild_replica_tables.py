"""Rebuild the ClickHouse replica tables after a change to their shape, then reseed.

Needed because neither of the two changes made on 2026-09-15 can be ALTERed in:

  * `tenant_id` joins the sorting key, and a MergeTree's ORDER BY can only be extended
    at the end, never prefixed.
  * `<t>_current` becomes `ReplacingMergeTree(_commitseq, is_deleted)`; the engine
    arguments are fixed at creation.

`_raw` also moves its partition key from `_captured_at` to `_commit_ts`, which is a
rebuild for the same reason. Dropping is safe while every row in these tables is a seed
row (`_commitseq = 0`) -- `plan` says how many are not, and refuses to pretend otherwise.

Run it in this order (the restart is what makes the writers re-create what was dropped;
their `_ensured` cache skips tables they have already created this process):

    python scripts/rebuild_replica_tables.py plan
    python scripts/rebuild_replica_tables.py drop --yes
    docker compose up -d --build cdc-service ct-replica-raw ct-replica-current ct-batch
    python scripts/rebuild_replica_tables.py wait
    python scripts/rebuild_replica_tables.py seed
    python scripts/rebuild_replica_tables.py verify

ClickHouse is the one the enabled cdc feeds write to, read from their target connection
in ct-api (needs CT_INTERNAL_TOKEN, taken from .env). Every command prints which one.
CLICKHOUSE_HOST/PORT/USER/PASSWORD/SECURE override it; with no target connection on any
feed it is the local compose ClickHouse.
"""

import argparse
import os
import sys
import time

import clickhouse_connect
import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
CT_BATCH = os.getenv("CT_BATCH_URL", "http://localhost:8002")

CH = dict(
    host=os.getenv("CLICKHOUSE_HOST", "localhost"),
    port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
    username=os.getenv("CLICKHOUSE_USER", "ct"),
    password=os.getenv("CLICKHOUSE_PASSWORD", "ct_local_pw"),
    secure=os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true",
)

# What `verify` insists on. Kept in step with ct_replica_writer/schema.py by hand: this
# script talks to the server, that module builds the DDL, and neither imports the other.
CURRENT_ENGINE = "ReplacingMergeTree(_commitseq, is_deleted)"
RAW_PARTITION = "toYYYYMM(_commit_ts)"
REQUIRED_COLUMNS = ("tenant_id", "_commit_ts")


def feeds() -> list[dict]:
    r = requests.get(f"{CT_API}/batch-feeds", params={"load_mode": "cdc"}, timeout=30)
    r.raise_for_status()
    return [f for f in r.json() if f.get("enabled")]


def shared_tables(fs: list[dict]) -> dict[tuple[str, str], list[str]]:
    """(database, table) -> feed names, for every table more than one feed writes.

    The CSnx ship feeds write the plan tables (3 Nov 2026). Such a table's state cannot
    be rebuilt by reseeding: seed rows are all version 0, so the plan and ship seeds tie
    and whichever lands last wins, where the ship row must always win (it carries
    ct_csv_feed's FINAL_BAND). Restore it with a final-band copy instead -- see
    scripts/clickhouse/oneoff/20261103_ship_into_plan.sql.
    """
    by: dict[tuple[str, str], list[str]] = {}
    for f in fs:
        by.setdefault((f["target_schema"], f["target_table"]), []).append(f["name"])
    return {k: sorted(v) for k, v in by.items() if len(v) > 1}


def refuse_shared(fs: list[dict], shared_ok: bool, what: str) -> bool:
    """Print the shared tables. True means stop: there are some and --shared-ok was not given."""
    shared = shared_tables(fs)
    if not shared:
        return False
    print(f"{len(shared)} table(s) are written by more than one feed:")
    for (db, t), names in sorted(shared.items()):
        print(f"  {db}.{t}: {', '.join(names)}")
    if shared_ok:
        print(f"--shared-ok given: {what} goes ahead for them too.")
        return False
    print(f"Refusing to {what} them: reseeding cannot restore which feed's row wins. "
          "Leave them out with --only, or pass --shared-ok if you mean it "
          "(docs/superpowers/plans/2026-11-03-ship-into-plan-tables.md).")
    return True


def tables_of(feed: dict) -> list[tuple[str, str]]:
    """(database, name) for everything this feed owns, views before tables."""
    db, t = feed["target_schema"], feed["target_table"]
    out = [(db, f"v_{t}"), (db, f"{t}_current")]
    if feed.get("keep_history", True):
        out = [(db, f"vh_{t}")] + out + [(db, f"{t}_raw")]
    return out


def _internal_token() -> str:
    """CT_INTERNAL_TOKEN from the environment, else from the repo's .env file."""
    tok = os.getenv("CT_INTERNAL_TOKEN", "")
    if tok:
        return tok
    env = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
    try:
        with open(env, encoding="utf-8") as fh:
            for line in fh:
                k, _, v = line.strip().partition("=")
                if k == "CT_INTERNAL_TOKEN":
                    return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _target_clickhouse() -> tuple[dict, str]:
    """Connection settings for the ClickHouse the enabled cdc feeds write to.

    CLICKHOUSE_HOST in the environment wins. Otherwise the feeds' target connection is
    read from ct-api (with its password), so the script works on the same database the
    replica writers do. No target connection on any feed means the local Docker ClickHouse.
    """
    if os.getenv("CLICKHOUSE_HOST"):
        return CH, f"{CH['host']}:{CH['port']} (from CLICKHOUSE_* environment variables)"
    ids = {f.get("target_connection_id") for f in feeds()}
    if ids == {None}:
        return CH, f"{CH['host']}:{CH['port']} (local default; no feed names a target connection)"
    if len(ids) > 1:
        raise SystemExit(
            f"The enabled cdc feeds write to {len(ids)} different ClickHouse connections "
            f"({sorted(str(i) for i in ids)}). Set CLICKHOUSE_HOST/PORT/USER/PASSWORD/SECURE "
            "for the one to rebuild."
        )
    conn_id = ids.pop()
    token = _internal_token()
    if not token:
        raise SystemExit("CT_INTERNAL_TOKEN not found in the environment or .env; cannot read the "
                         "feeds' ClickHouse connection. Set CLICKHOUSE_* instead.")
    r = requests.get(f"{CT_API}/connections/{conn_id}/resolved",
                     headers={"X-Internal-Token": token}, timeout=30)
    r.raise_for_status()
    c = r.json()
    p, sec = c.get("params") or {}, c.get("secrets") or {}
    secure = str(p.get("secure", False)).lower() in ("true", "1", "yes")
    cfg = dict(
        host=p.get("host", "localhost"),
        port=int(p.get("port") or (8443 if secure else 8123)),
        username=p.get("user", "default"),
        password=sec.get("password", ""),
        secure=secure,
    )
    return cfg, f"{cfg['host']}:{cfg['port']} (connection '{c.get('name')}', used by the feeds)"


_CLIENT = None


def client():
    global _CLIENT
    if _CLIENT is None:
        cfg, label = _target_clickhouse()
        print(f"ClickHouse: {label}")
        _CLIENT = clickhouse_connect.get_client(**cfg)
    return _CLIENT


def existing(ch, wanted: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """(db, name) -> engine, for those of `wanted` that exist."""
    dbs = sorted({db for db, _ in wanted})
    res = ch.query(
        "SELECT database, name, engine FROM system.tables WHERE database IN %(dbs)s",
        parameters={"dbs": dbs},
    )
    return {(d, n): e for d, n, e in res.result_rows if (d, n) in wanted}


def dependents(ch, objs: set[tuple[str, str]]) -> list[tuple[str, str]]:
    """Objects outside `objs` that ClickHouse records as loading from one of them --
    in practice the ct_reporting dictionaries whose source query reads a v_ view.

    Read from the dependent's side (its loading_dependencies), which survives the views
    being dropped and re-created; the views' own loading_dependent lists do not.
    """
    res = ch.query(
        "SELECT database, name, loading_dependencies_database, loading_dependencies_table "
        "FROM system.tables "
        "WHERE database NOT IN ('system', 'information_schema', 'INFORMATION_SCHEMA') "
        "AND notEmpty(loading_dependencies_table)"
    )
    out = set()
    for d, n, dep_dbs, dep_names in res.result_rows:
        if (d, n) not in objs and any(t in objs for t in zip(dep_dbs, dep_names)):
            out.add((d, n))
    return sorted(out)


def reload_dictionaries(ch, fs) -> int:
    """Reload the dictionaries that read the feeds' views, so they pick up the new rows
    now rather than at the end of their LIFETIME. Returns the number that failed."""
    objs = {t for f in fs for t in tables_of(f)}
    deps = dependents(ch, objs)
    dicts = {(d, n) for d, n in ch.query(
        "SELECT database, name FROM system.dictionaries").result_rows}
    failed = 0
    for db, name in deps:
        if (db, name) not in dicts:
            continue
        try:
            ch.command(f"SYSTEM RELOAD DICTIONARY {db}.`{name}`")
            print(f"  reloaded {db}.{name}")
        except Exception as e:  # report and carry on; one bad dictionary must not hide the rest
            failed += 1
            print(f"  FAILED to reload {db}.{name}: {str(e).splitlines()[0][:200]}")
    return failed


# --- commands ----------------------------------------------------------------


def cmd_plan(args) -> int:
    fs = feeds()
    ch = client()
    wanted = {t for f in fs for t in tables_of(f)}
    have = existing(ch, wanted)
    data_tables = [(db, n) for (db, n) in have if not n.startswith(("v_", "vh_"))]

    print(f"{len(fs)} enabled cdc feeds -> {len(wanted)} objects, {len(have)} of them exist")
    refuse_shared(fs, True, "a drop")     # plan only reports them

    live = 0
    for db, name in sorted(data_tables):
        res = ch.query(f"SELECT count() FROM {db}.`{name}` WHERE _commitseq > 0")
        n = res.result_rows[0][0]
        if n:
            live += n
            print(f"  ! {db}.{name}: {n} captured rows (not seed rows) would be dropped")
    if live:
        print(f"\n{live} captured rows across those tables cannot be recovered by reseeding.")
        print("They can be re-read from DB2 only while Capture still holds them (7-day retention).")
    else:
        print("\nEvery row is a seed row (_commitseq = 0); a reseed restores all of it.")
    return 0


def cmd_drop(args) -> int:
    if not args.yes:
        print("Refusing to drop without --yes. Run `plan` first.")
        return 1
    fs = feeds()
    if refuse_shared(fs, args.shared_ok, "drop"):
        return 1
    ch = client()
    objs = {t for f in fs for t in tables_of(f)}
    deps = dependents(ch, objs)
    if deps:
        # ClickHouse refuses to drop a view a dictionary loads from (code 630). The
        # dictionaries keep their last loaded data while the views are gone; `seed`
        # reloads them at the end, and `reload` does it on its own.
        print(f"{len(deps)} object(s) outside the replicas read these views and keep their "
              "last loaded data until reloaded:")
        for db, name in deps:
            print(f"  {db}.{name}")
    dropped = 0
    # Each feed lists views before tables; a table two feeds share is dropped once.
    for db, name in dict.fromkeys(t for f in fs for t in tables_of(f)):
        kind = "VIEW" if name.startswith(("v_", "vh_")) else "TABLE"
        ch.command(f"DROP {kind} IF EXISTS {db}.`{name}`",
                   settings={"check_table_dependencies": 0})
        dropped += 1
    print(f"Dropped {dropped} objects across {len(fs)} feeds.")
    print("Now restart the writers so they re-create them:")
    print("  docker compose up -d --build cdc-service ct-replica-raw ct-replica-current ct-batch")
    return 0


def cmd_wait(args) -> int:
    fs = feeds()
    ch = client()
    wanted = {t for f in fs for t in tables_of(f)}
    deadline = time.monotonic() + args.timeout
    while True:
        have = existing(ch, wanted)
        missing = wanted - have.keys()
        if not missing:
            print(f"All {len(wanted)} objects exist.")
            return 0
        if time.monotonic() > deadline:
            print(f"Timed out with {len(missing)} still missing, e.g.:")
            for db, n in sorted(missing)[:10]:
                print(f"  {db}.{n}")
            print("Check `docker compose logs ct-replica-raw ct-replica-current`.")
            return 1
        print(f"  waiting: {len(wanted) - len(missing)}/{len(wanted)} recreated", flush=True)
        time.sleep(args.interval)


def _last_run(feed_id: str) -> dict | None:
    r = requests.get(f"{CT_API}/batch-feeds/{feed_id}/runs", params={"limit": 1}, timeout=30)
    r.raise_for_status()
    runs = r.json()
    return runs[0] if runs else None


def cmd_seed(args) -> int:
    """Seed every feed, `--concurrency` at a time.

    Submitting all 114 at once would hand APScheduler's pool 114 simultaneous DB2
    extracts to queue; waves keep the load on CLICKS in the range a normal day already
    produces, and make a failure easy to attribute.
    """
    fs = feeds()
    if args.only:
        names = set(args.only)
        fs = [f for f in fs if f["name"] in names]
        if not fs:
            print(f"No enabled cdc feed matches {sorted(names)}")
            return 1
    if refuse_shared(fs, args.shared_ok, "seed"):
        return 1
    print(f"Seeding {len(fs)} feeds, {args.concurrency} at a time")

    failed: list[tuple[str, str]] = []
    for i in range(0, len(fs), args.concurrency):
        wave = fs[i:i + args.concurrency]
        before = {f["id"]: (_last_run(f["id"]) or {}).get("id") for f in wave}
        for f in wave:
            r = requests.post(f"{CT_BATCH}/feeds/{f['id']}/run", timeout=30)
            r.raise_for_status()
        pending = {f["id"]: f["name"] for f in wave}
        deadline = time.monotonic() + args.timeout
        while pending:
            time.sleep(args.interval)
            for fid, name in list(pending.items()):
                run = _last_run(fid)
                if run is None or run["id"] == before[fid] or run["status"] == "running":
                    continue
                del pending[fid]
                rows = run.get("rows_written")
                if run["status"] == "success":
                    print(f"  ok   {name}: {rows} rows")
                else:
                    print(f"  FAIL {name}: {run.get('error_message')}")
                    failed.append((name, str(run.get("error_message"))))
            if time.monotonic() > deadline:
                for name in pending.values():
                    print(f"  ??   {name}: still running after {args.timeout}s, not waiting")
                break

    print("\nReloading the dictionaries that read these views:")
    reload_dictionaries(client(), fs)

    if failed:
        print(f"\n{len(failed)} feeds failed to seed:")
        for name, err in failed:
            print(f"  {name}: {err}")
        return 1
    print("\nAll feeds seeded.")
    return 0


def _engine_matches(expected: str, engine_full: str) -> bool:
    """ClickHouse Cloud turns ReplacingMergeTree(_commitseq, is_deleted) into
    SharedReplacingMergeTree('/clickhouse/tables/{uuid}/{shard}', '{replica}', _commitseq, is_deleted)
    and MergeTree into SharedMergeTree(...). Compare the engine name and, for the
    current table, the trailing version/is_deleted arguments, not the exact text."""
    if expected in engine_full:
        return True
    head = engine_full.split("(", 1)[0].strip()
    base = expected.split("(", 1)[0]
    if head not in (base, f"Shared{base}", f"Replicated{base}"):
        return False
    if "(" not in expected:
        return True
    args = expected.split("(", 1)[1].rstrip(")")
    return f"{args})" in engine_full.split(" ORDER BY", 1)[0]


def cmd_verify(args) -> int:
    fs = feeds()
    ch = client()
    problems: list[str] = []
    for f in fs:
        db = f["target_schema"]
        checks = [(f"{f['target_table']}_current", CURRENT_ENGINE, None)]
        if f.get("keep_history", True):
            checks.append((f"{f['target_table']}_raw", "MergeTree", RAW_PARTITION))
        for name, engine, partition in checks:
            res = ch.query(
                "SELECT engine_full FROM system.tables WHERE database = %(db)s AND name = %(t)s",
                parameters={"db": db, "t": name},
            )
            if not res.result_rows:
                problems.append(f"{db}.{name}: missing")
                continue
            full = res.result_rows[0][0]
            if not _engine_matches(engine, full):
                problems.append(f"{db}.{name}: engine is not {engine}")
            if partition and f"PARTITION BY {partition}" not in full:
                problems.append(f"{db}.{name}: not partitioned by {partition}")
            if not full.split("ORDER BY (", 1)[-1].startswith("tenant_id"):
                problems.append(f"{db}.{name}: tenant_id does not lead the sorting key")
            cols = {
                r[0] for r in ch.query(
                    "SELECT name FROM system.columns WHERE database = %(db)s AND table = %(t)s",
                    parameters={"db": db, "t": name},
                ).result_rows
            }
            for c in REQUIRED_COLUMNS:
                if c not in cols:
                    problems.append(f"{db}.{name}: no {c} column")
            bad = ch.query(f"SELECT count() FROM {db}.`{name}` WHERE tenant_id != 1").result_rows[0][0]
            if bad:
                problems.append(f"{db}.{name}: {bad} rows with tenant_id != 1")

    if problems:
        print(f"{len(problems)} problems:")
        for p in problems:
            print(f"  {p}")
        return 1
    print(f"All {len(fs)} feeds' tables have the current shape.")
    return 0


def cmd_reload(args) -> int:
    failed = reload_dictionaries(client(), feeds())
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("plan", help="what would be dropped, and what would be lost")

    p = sub.add_parser("drop", help="drop every replica table and view")
    p.add_argument("--yes", action="store_true", help="actually drop")
    p.add_argument("--shared-ok", action="store_true",
                   help="also drop tables more than one feed writes (they cannot be reseeded)")

    p = sub.add_parser("wait", help="wait for the writers to re-create them")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--interval", type=float, default=5)

    p = sub.add_parser("seed", help="run Seed Now for every cdc feed, in waves")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--timeout", type=int, default=1800, help="seconds to wait per wave")
    p.add_argument("--interval", type=float, default=5)
    p.add_argument("--only", nargs="+", help="feed names, for a single-table retry")
    p.add_argument("--shared-ok", action="store_true",
                   help="also seed tables more than one feed writes (the seeds tie at version 0)")

    sub.add_parser("verify", help="check engine, partition key, sorting key and tenant")
    sub.add_parser("reload", help="reload the dictionaries that read the replica views")

    args = ap.parse_args()
    return {
        "plan": cmd_plan, "drop": cmd_drop, "wait": cmd_wait,
        "seed": cmd_seed, "verify": cmd_verify, "reload": cmd_reload,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
