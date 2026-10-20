"""The consumer contract over a cdc feed: ct_reporting.rv_<t> (current state, reads
ct_master.v_<t>) and rh_<t> (change history, reads vh_<t>).

Moved here from scripts/clickhouse/reporting/reporting_10_generate_views.py, which now
asks the API for this file (plan Task 3.3). The column list is read from the server the
views are built on, so a column added to a source table stays invisible to consumers
until the views are generated again -- on purpose: the named list is the contract.

    rv_ / rh_ prefixes: ct_master already has v_<t> / vh_<t>, and two views with one name
    in two databases is unreadable in a query log (decided 16 Sep 2026).
    Hidden from both: _intentseq, _captured_at, _ingested_at, is_deleted.
    History only, first: _op, _commit_ts, _commitseq.
"""
from __future__ import annotations

import datetime as dt

from app.schema.generators import Statement

REPORTING_DB = "ct_reporting"
CURRENT_PREFIX = "rv_"
HISTORY_PREFIX = "rh_"
HIDDEN = {"_intentseq", "_captured_at", "_ingested_at", "is_deleted"}
HISTORY_LEAD = ("_op", "_commit_ts", "_commitseq")


def q(ident: str) -> str:
    return "`" + ident.replace("`", "``") + "`"


def columns_of(ch, database: str, name: str) -> list[str]:
    return [r[0] for r in ch.query(
        "SELECT name FROM system.columns WHERE database = {d:String} AND table = {t:String} ORDER BY position",
        {"d": database, "t": name})]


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
        f"FROM {q(source_db)}.{q(source_view)};"
    )


def pairs(feed) -> list[tuple[str, str, bool]]:
    """(source view, reporting view, is history) for a feed (row or dict)."""
    table = feed["target_table"] if isinstance(feed, dict) else feed.target_table
    keep = feed.get("keep_history", True) if isinstance(feed, dict) else feed.keep_history
    out = [(f"v_{table}", CURRENT_PREFIX + table, False)]
    if keep:
        out.append((f"vh_{table}", HISTORY_PREFIX + table, True))
    return out


def statements(ch, feed) -> tuple[list[Statement], list[str]]:
    """The feed's rv_/rh_ views from the live source columns on `ch`, and the source views
    that do not exist there yet."""
    db = feed["target_schema"] if isinstance(feed, dict) else feed.target_schema
    out, missing = [], []
    for source, target, history in pairs(feed):
        cols = columns_of(ch, db, source)
        if not cols:
            missing.append(f"{db}.{source}")
            continue
        out.append(Statement("view", REPORTING_DB, target, build_view(target, db, source, cols, history),
                             [f"view:{db}.{source}"]))
    return out, missing


def render_file(stmts: list[Statement], n_feeds: int, today: dt.date | None = None) -> str:
    """generated/ct_reporting_views.sql exactly as step 10 always wrote it."""
    statements_sql = [
        f"CREATE DATABASE IF NOT EXISTS {q(REPORTING_DB)}\n"
        f"COMMENT 'Control Tower exposed view layer -- consumers read here, never ct_master';"
    ] + [s.sql for s in stmts]
    header = (
        "-- " + "=" * 74 + "\n"
        "-- Control Tower -- ct_reporting view layer\n"
        "--\n"
        "-- GENERATED FILE. Do not edit. Regenerate with:\n"
        "--   python scripts/generate_ct_reporting.py generate\n"
        "--\n"
        f"-- Generated {(today or dt.date.today()).isoformat()} from {n_feeds} enabled CDC feeds.\n"
        f"-- {len(stmts)} views. Source of truth for the column lists: system.columns on the\n"
        "-- ct_master v_/vh_ views, so this file matches what is really there.\n"
        "--\n"
        "-- A column added to a source table is invisible here until this is re-run.\n"
        "-- Re-run it in the same step that restarts ct-replica-raw / ct-replica-current.\n"
        "-- " + "=" * 74 + "\n"
    )
    return header + "\n\n".join(statements_sql) + "\n"


def build(ch, feed, say=lambda _: None) -> tuple[list[Statement], list[str]]:
    stmts, missing = statements(ch, feed)
    ch.command(f"CREATE DATABASE IF NOT EXISTS {q(REPORTING_DB)}")
    for s in stmts:
        ch.command(s.sql.rstrip(";"))
    say(f"built {', '.join(s.id for s in stmts) or 'no reporting views'}"
        + (f"; not built (source missing): {', '.join(missing)}" if missing else ""))
    return stmts, missing
