"""Generate the ct_reporting view layer from the CDC feed manifest.

WHAT THIS BUILDS

For every enabled CDC feed it writes two views into `ct_reporting`:

    ct_reporting.rv_<table>   current state   reads ct_master.v_<table>
    ct_reporting.rh_<table>   change history  reads ct_master.vh_<table>

The `rv_` / `rh_` prefixes are deliberate. `ct_master` already holds views named
`v_<table>` and `vh_<table>`, created by ct_replica_writer. Those are the physical
layer: they apply FINAL, hide the bookkeeping columns, and still carry `tenant_id`.
Two views with the same name in two databases is unreadable in a query log, so the
exposed copies get their own prefix.

WHY A SECOND LAYER AT ALL

  * named column list -- a column added to a source table stays invisible to
    consumers until this script is re-run and the change is reviewed
  * `tenant_id` is dropped -- it is not part of the consumer contract
  * definer rights -- a Power BI or UI account is granted SELECT on ct_reporting
    alone and needs no permission on ct_master
  * somewhere to put the tenant filter that ct_replica_writer will not overwrite

WHAT IT DOES NOT COVER

Batch feeds. `snapshot_pallet_detail` and its `vs_` series view are hand-written;
this script reads `load_mode=cdc` only.

USAGE

    python reporting_10_generate_views.py generate
    python reporting_10_generate_views.py generate --apply
    python reporting_10_generate_views.py check

`generate` writes generated/ct_reporting_views.sql beside this script and
changes nothing in the database. Add `--apply` to
also run it. `check` lists exposed views whose ct_master source has gone away.

Defaults point at the compose stack on localhost; every one is overridable by env var.
"""

import argparse
import datetime as dt
import os
import sys

import clickhouse_connect
import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")

CH = dict(
    # Defaults are the ClickHouse Cloud service every cdc feed targets (connection
    # "Clickhouse-Cloud" in the Config API). The Docker container (clickhouse:8123,
    # user ct) is NOT the data server; pointing here at it by mistake produced a
    # ct_reporting layer nobody reads (4 Oct 2026). Override with CLICKHOUSE_* only
    # when you really mean another server. The password has no default on purpose.
    host=os.getenv("CLICKHOUSE_HOST", "eel0w2zdr2.eu-west-2.aws.clickhouse.cloud"),
    port=int(os.getenv("CLICKHOUSE_PORT", "8443")),
    username=os.getenv("CLICKHOUSE_USER", "default"),
    password=os.environ["CLICKHOUSE_PASSWORD"] if "CLICKHOUSE_PASSWORD" in os.environ
        else sys.exit("CLICKHOUSE_PASSWORD is not set. Set it to the Clickhouse-Cloud password before running."),
    secure=os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true",
)

REPORTING_DB = os.getenv("CT_REPORTING_DB", "ct_reporting")

CURRENT_PREFIX = "rv_"
HISTORY_PREFIX = "rh_"

DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "generated", "ct_reporting_views.sql")

# Never exposed to a consumer, in either view.
#   tenant_id     -- how the platform separates customers; not the consumer's business
#   _intentseq    -- position within one DB2 transaction; ordering detail
#   _captured_at  -- when the poller read the row, not when the change happened
#   _ingested_at  -- when ClickHouse wrote it
#   is_deleted    -- already applied by ct_master.v_, always 0 through it
HIDDEN = {"tenant_id", "_intentseq", "_captured_at", "_ingested_at", "is_deleted"}

# Exposed on the history view only, in this order, ahead of the source columns.
#   _op         I / U / D -- what kind of change this row is
#   _commit_ts  when DB2 committed it
#   _commitseq  DB2's commit sequence; the deterministic sort order
HISTORY_LEAD = ("_op", "_commit_ts", "_commitseq")

# The multi-tenant filter, emitted commented out. Switch it on when ct_admin and the
# tenant registry exist. A view can filter on a column it does not return, so this
# works even though tenant_id is not in the projection.
TENANT_PREDICATE = (
    "WHERE tenant_id = dictGetOrDefault('ct_admin.tenant_of_user', 'tenant_id', "
    "tuple(currentUser()), toUInt16(0))"
)


def q(ident: str) -> str:
    """Backtick-quote a ClickHouse identifier, doubling any embedded backticks."""
    return "`" + ident.replace("`", "``") + "`"


def feeds() -> list[dict]:
    r = requests.get(f"{CT_API}/batch-feeds", params={"load_mode": "cdc"}, timeout=30)
    r.raise_for_status()
    return [f for f in r.json() if f.get("enabled")]


def client():
    return clickhouse_connect.get_client(**CH)


def columns_of(ch, database: str, name: str) -> list[str]:
    """Column names of one object, in declared order. Empty list if it does not exist."""
    res = ch.query(
        "SELECT name FROM system.columns "
        "WHERE database = %(db)s AND table = %(t)s ORDER BY position",
        parameters={"db": database, "t": name},
    )
    return [row[0] for row in res.result_rows]


def build_view(target: str, source_db: str, source_view: str, cols: list[str], history: bool) -> str:
    if history:
        lead = [c for c in HISTORY_LEAD if c in cols]
        rest = [c for c in cols if c not in HIDDEN and c not in lead]
        projected = lead + rest
    else:
        projected = [c for c in cols if c not in HIDDEN]

    body = ",\n    ".join(q(c) for c in projected)
    return (
        f"CREATE OR REPLACE VIEW {q(REPORTING_DB)}.{q(target)}\n"
        f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
        f"SELECT\n    {body}\n"
        f"FROM {q(source_db)}.{q(source_view)}\n"
        f"-- multi-tenant: uncomment when ct_admin.tenant_of_user exists\n"
        f"-- {TENANT_PREDICATE}\n;"
    )


def generate(args) -> int:
    fs = feeds()
    ch = client()

    statements = [
        f"CREATE DATABASE IF NOT EXISTS {q(REPORTING_DB)}\n"
        f"COMMENT 'Control Tower exposed view layer -- consumers read here, never ct_master';"
    ]
    made = 0
    missing: list[str] = []

    for f in sorted(fs, key=lambda x: (x["target_schema"], x["target_table"])):
        db, table = f["target_schema"], f["target_table"]

        pairs = [(f"v_{table}", CURRENT_PREFIX + table, False)]
        if f.get("keep_history", True):
            pairs.append((f"vh_{table}", HISTORY_PREFIX + table, True))

        for source_view, target, history in pairs:
            cols = columns_of(ch, db, source_view)
            if not cols:
                missing.append(f"{db}.{source_view}")
                continue
            statements.append(build_view(target, db, source_view, cols, history))
            made += 1

    header = (
        "-- " + "=" * 74 + "\n"
        "-- Control Tower -- ct_reporting view layer\n"
        "--\n"
        "-- GENERATED FILE. Do not edit. Regenerate with:\n"
        "--   python scripts/generate_ct_reporting.py generate\n"
        "--\n"
        f"-- Generated {dt.date.today().isoformat()} from {len(fs)} enabled CDC feeds.\n"
        f"-- {made} views. Source of truth for the column lists: system.columns on the\n"
        "-- ct_master v_/vh_ views, so this file matches what is really there.\n"
        "--\n"
        "-- A column added to a source table is invisible here until this is re-run.\n"
        "-- Re-run it in the same step that restarts ct-replica-raw / ct-replica-current.\n"
        "-- " + "=" * 74 + "\n"
    )
    sql = header + "\n\n".join(statements) + "\n"

    out = args.out
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(sql)
    print(f"{made} views written to {out} ({len(fs)} enabled cdc feeds)")

    if missing:
        print(f"\n{len(missing)} ct_master source views do not exist yet:")
        for m in sorted(missing)[:20]:
            print(f"  ! {m}")
        if len(missing) > 20:
            print(f"  ... and {len(missing) - 20} more")
        print("The writers have not ensured those feeds. Start them, then re-run:")
        print("  docker compose up -d ct-replica-raw ct-replica-current")

    if args.apply:
        for stmt in statements:
            ch.command(stmt.rstrip(";"))
        print(f"applied {len(statements)} statements to {CH['host']}:{CH['port']}")
    else:
        print("nothing applied -- add --apply to run it")

    return 1 if missing else 0


def check(args) -> int:
    ch = client()
    res = ch.query(
        "SELECT name FROM system.tables WHERE database = %(rdb)s AND engine = 'View' "
        "ORDER BY name",
        parameters={"rdb": REPORTING_DB},
    )
    exposed = [r[0] for r in res.result_rows]

    orphans = []
    for name in exposed:
        if name.startswith(CURRENT_PREFIX):
            src = "v_" + name[len(CURRENT_PREFIX):]
        elif name.startswith(HISTORY_PREFIX):
            src = "vh_" + name[len(HISTORY_PREFIX):]
        else:
            continue  # hand-written dv_ / dictionary views, not this script's business
        if not columns_of(ch, "ct_master", src):
            orphans.append((name, f"ct_master.{src}"))

    print(f"{len(exposed)} views in {REPORTING_DB}")
    if not orphans:
        print("every generated view has its ct_master source. Nothing to do.")
        return 0
    print(f"\n{len(orphans)} views point at a source that is gone:")
    for name, src in orphans:
        print(f"  ! {REPORTING_DB}.{name} -> {src}")
    print("\nRe-run `generate` after the writers have rebuilt ct_master, or drop them.")
    return 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write the .sql file; --apply also runs it")
    g.add_argument("--out", default=DEFAULT_OUT,
               help="output path (default: generated/ct_reporting_views.sql beside this script)")
    g.add_argument("--apply", action="store_true", help="also execute against ClickHouse")
    g.set_defaults(fn=generate)

    c = sub.add_parser("check", help="find exposed views whose ct_master source is gone")
    c.set_defaults(fn=check)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
