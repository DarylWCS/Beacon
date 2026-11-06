"""Check a target against the registry (plan Task 1.5).

For every registered object: `missing`, `drifted` (its normalised DDL hash differs from
the expected one) or `ok`; for every live object in our databases the registry does not
know: `extra`. Then the zero-row invariants in clickhouse/schema/invariants.sql, and the
Houseplant ledger once Phase 2 has created it.

The expected hash (spec, "Expected DDL and the hash"): once the tool has applied or
built an object on a target it records the hash it saw then. Until then -- every object,
on day one -- the reference target's live hash is expected, and on the reference target
itself the first check takes what is there as the baseline. Generated objects are rebuilt
by the writers and builders, which do not record their hash until Phase 3, so their drift
was shown without raising the alert until Phase 3; now every
build records its hash (app/schema/record.py) and generated drift alerts too.

Hand objects also get `file_match`: the file and the live object compared through
ClickHouse's formatQuery (D3; 43 of 47 matched on Cloud on 19 Oct 2026, the four misses
being tables whose files take their columns from a SELECT).

A failure raises one Beacon alert per target, `schema-check-<target>`, refreshed and
marked unread on every failing run; a passing run removes it.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.atlas import Alert, AlertRead
from app.models.schema import SchemaObject, SchemaObjectState, SchemaTarget
from app.schema import introspect, registry
from app.schema.normalise import current_format, ddl_hash, normalise_ddl
from app.schema.registry import SERVER_KINDS, read_hand_file, schema_root, statements_of

log = logging.getLogger("uvicorn.error").getChild("schema_check")

ALERT_PREFIX = "schema-check-"
RUN_AT = os.getenv("CT_SCHEMA_CHECK_AT", "02:45")
FILE_COMPARABLE = {"table", "view", "materialized_view", "dictionary"}
# Live kinds that can be "extra". Server objects are only ever looked up by name.
EXTRA_KINDS = {"database", "table", "view", "materialized_view", "dictionary", "row_policy"}

# The column list ClickHouse adds to a view, or after a materialised view's TO target.
# formatQuery puts a REFRESH clause on its own line (and the TO target at its end), so
# REFRESH may follow a newline (pallet_eod_mv and agg_putaway_by_receipt_mv never
# matched their files until 6 Nov 2026).
_VIEW_COLUMNS = re.compile(
    r"^(CREATE (?:MATERIALIZED )?VIEW \S+(?:\s+REFRESH [^\n]*)?(?: TO \S+)?)\n\(\n.*?\n\)\n", re.S)
_OR_REPLACE = re.compile(r"\bCREATE\s+OR\s+REPLACE\b", re.I)
_IF_NOT_EXISTS = re.compile(r"\bIF\s+NOT\s+EXISTS\s+", re.I)


@dataclass
class Invariant:
    name: str
    says: str
    sql: str


def load_invariants(root: str | None = None) -> list[Invariant]:
    path = os.path.join(root or schema_root(), "schema", "invariants.sql")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    out = []
    for chunk in re.split(r"^;\s*$", text, flags=re.M):
        name = re.search(r"^--\s*name:\s*(\S+)", chunk, re.M)
        if not name:
            continue
        says = re.search(r"^--\s*says:\s*(.+)$", chunk, re.M)
        out.append(Invariant(name.group(1), says.group(1).strip() if says else "",
                             statements_of(chunk)))
    return out


@dataclass
class Collected:
    """What a check read from ClickHouse. Built in a thread; no database session."""
    ch_version: str
    live: dict[str, introspect.LiveObject]
    file_match: dict[str, bool | None] = field(default_factory=dict)
    invariants: list[dict] = field(default_factory=list)
    ledger: list[tuple[str, int]] | None = None


def _file_sql(text: str) -> str:
    s = statements_of(text).rstrip().rstrip(";")
    return _IF_NOT_EXISTS.sub("", _OR_REPLACE.sub("CREATE", s))


def compare_file(ch, file_text: str, live_ddl: str) -> bool | None:
    """Both through formatQuery, the view column list ClickHouse adds taken off the live
    side, then normalised. None when ClickHouse cannot format one of them."""
    try:
        a, b = ch.query("SELECT formatQuery({a:String}), formatQuery({b:String})",
                        {"a": _file_sql(file_text), "b": live_ddl})[0]
    except Exception:  # noqa: BLE001 -- a statement formatQuery does not take
        return None
    return normalise_ddl(a, ch.user) == normalise_ddl(_VIEW_COLUMNS.sub(r"\1\n", b), ch.user)


def collect(ch, registered: list[SchemaObject], invariants: list[Invariant],
            say: Callable[[str], None] = lambda _: None) -> Collected:
    wanted_server: dict[str, set[str]] = {}
    for o in registered:
        if o.kind in SERVER_KINDS:
            wanted_server.setdefault(o.kind, set()).add(o.name)
    version = ch.query("SELECT version()")[0][0]
    say(f"connected: ClickHouse {version} as {ch.user}")
    live = {lo.id: lo for lo in introspect.read_all(ch, wanted_server)}
    say(f"read {len(live)} live objects")
    out = Collected(ch_version=version, live=live)

    for o in registered:
        if o.origin == "hand" and o.kind in FILE_COMPARABLE and o.id in live and o.ddl_file:
            text = read_hand_file(o.ddl_file)
            out.file_match[o.id] = compare_file(ch, text, live[o.id].ddl) if text else None
    say(f"compared {len(out.file_match)} hand objects with their files")

    for inv in invariants:
        try:
            rows = ch.query(inv.sql)
            out.invariants.append({"name": inv.name, "says": inv.says, "ok": not rows,
                                   "count": len(rows),
                                   "rows": [[str(c) for c in r[:2]] for r in rows[:200]]})
        except Exception as e:  # noqa: BLE001 -- a broken invariant is reported, not fatal
            out.invariants.append({"name": inv.name, "says": inv.says, "ok": False, "count": 0,
                                   "rows": [], "error": str(e).splitlines()[0][:300]})
    say(f"ran {len(invariants)} invariants: "
        f"{sum(1 for i in out.invariants if not i['ok'])} failing")

    if "database:ct_admin.ct_admin" in live:
        try:
            out.ledger = [(v, int(a)) for v, a in ch.query(
                "SELECT version, active FROM ct_admin.schema_migrations FINAL ORDER BY version")]
        except Exception:  # noqa: BLE001 -- no ledger yet (Houseplant init is Phase 2)
            out.ledger = None
    return out


def classify(registered: list[SchemaObject], collected: Collected, current_user: str,
             previous: dict[str, SchemaObjectState], reference: dict[str, str | None],
             is_reference: bool) -> list[dict]:
    """One dict per object: id, status, exists, live/expected hash, live ddl, file_match."""
    out = []
    known = set()
    for o in registered:
        known.add(o.id)
        lo = collected.live.get(o.id)
        prev = previous.get(o.id)
        expected = prev.expected_ddl_hash if prev else None
        if not current_format(expected):
            expected = None
        if lo is None:
            out.append({"id": o.id, "status": "missing", "exists": False, "live_hash": None,
                        "expected": expected, "ddl": None, "file_match": None})
            continue
        live_hash = ddl_hash(lo.ddl, current_user)
        if expected is None:
            ref_hash = reference.get(o.id)
            expected = live_hash if is_reference or not current_format(ref_hash) else ref_hash
        out.append({"id": o.id, "status": "ok" if live_hash == expected else "drifted",
                    "exists": True, "live_hash": live_hash, "expected": expected, "ddl": lo.ddl,
                    "file_match": collected.file_match.get(o.id)})
    for oid, lo in collected.live.items():
        if oid not in known and lo.kind in EXTRA_KINDS:
            out.append({"id": oid, "status": "extra", "exists": True,
                        "live_hash": ddl_hash(lo.ddl, current_user), "expected": None,
                        "ddl": lo.ddl, "file_match": None})
    return out


def summarise(states: list[dict], registered: dict[str, SchemaObject], collected: Collected,
              known_versions: set[str]) -> dict:
    def ids(status, origin=None):
        return sorted(s["id"] for s in states if s["status"] == status and (
            origin is None or (registered[s["id"]].origin == "hand") == (origin == "hand")))
    ledger = collected.ledger
    from app.schema.houseplant import BASELINE_VERSION
    outside = sorted(v for v, active in (ledger or [])
                     if active and v not in known_versions and v != BASELINE_VERSION)
    failing = [i for i in collected.invariants if not i["ok"]]
    summary = {
        "ch_version": collected.ch_version,
        "objects": len(registered),
        "ok": sum(1 for s in states if s["status"] == "ok"),
        "missing": ids("missing"),
        "drifted_hand": ids("drifted", "hand"),
        "drifted_generated": ids("drifted", "generated"),
        "extra": ids("extra"),
        "file_mismatch": sorted(s["id"] for s in states if s["file_match"] is False),
        "invariants": collected.invariants,
        "ledger": None if ledger is None else {"versions": len(ledger), "outside_tool": outside},
    }
    # Generated drift counts since Phase 3: everything ct-api builds records its hash
    # (app/schema/record.py), so a generated object that changed was changed by something else.
    summary["ok_overall"] = not (summary["missing"] or summary["drifted_hand"] or summary["drifted_generated"]
                                 or summary["extra"] or failing or outside)
    return summary


async def run_check(db: AsyncSession, target: SchemaTarget, ch,
                    say: Callable[[str], None] = lambda _: None) -> dict:
    """Check one target: read ClickHouse, write schema_object_state and the target's
    summary, raise or clear its alert. `ch` is a TargetClient (or a fake)."""
    now = datetime.now(timezone.utc)
    registered = (await db.execute(select(SchemaObject).where(
        SchemaObject.retired_at.is_(None)))).scalars().all()
    by_id = {o.id: o for o in registered}
    invariants = load_invariants()
    try:
        collected = await asyncio.to_thread(collect, ch, list(registered), invariants, say)
    except Exception as e:  # noqa: BLE001 -- unreachable ClickHouse is itself a failure
        error = str(e).splitlines()[0][:500] if str(e) else type(e).__name__
        summary = {"ok_overall": False, "error": error}
        target.last_check, target.last_check_at = summary, now
        await _raise_alert(db, target, summary)
        await db.commit()
        say(f"check failed: {error}")
        return summary

    previous = {s.object_id: s for s in (await db.execute(select(SchemaObjectState).where(
        SchemaObjectState.target_id == target.id))).scalars().all()}
    reference: dict[str, str | None] = {}
    if not target.is_reference:
        ref = (await db.execute(select(SchemaTarget).where(
            SchemaTarget.is_reference.is_(True)))).scalars().first()
        if ref is not None:
            reference = {s.object_id: s.live_ddl_hash for s in (await db.execute(
                select(SchemaObjectState).where(SchemaObjectState.target_id == ref.id))).scalars()}

    states = classify(list(registered), collected, ch.user, previous, reference,
                      target.is_reference)
    await db.execute(delete(SchemaObjectState).where(SchemaObjectState.target_id == target.id))
    for s in states:
        db.add(SchemaObjectState(
            target_id=target.id, object_id=s["id"], exists=s["exists"], live_ddl_hash=s["live_hash"],
            expected_ddl_hash=s["expected"], live_ddl=s["ddl"], file_match=s["file_match"],
            status=s["status"], checked_at=now))

    from app.models.schema import SchemaChange
    versions = {v for v in (await db.execute(select(SchemaChange.migration_version))).scalars() if v}
    summary = summarise(states, by_id, collected, versions)
    target.ch_version = collected.ch_version
    if collected.ledger:
        active = [v for v, a in collected.ledger if a]
        target.schema_version = max(active) if active else None
    target.drift_count = len(summary["drifted_hand"]) + len(summary["drifted_generated"])
    target.last_check, target.last_check_at = summary, now
    await (_clear_alert(db, target) if summary["ok_overall"] else _raise_alert(db, target, summary))
    await db.commit()
    say(f"done: {summary['ok']} ok, {len(summary['missing'])} missing, "
        f"{target.drift_count} drifted, {len(summary['extra'])} extra")
    log.info("schema check %s: %s", target.name, "ok" if summary["ok_overall"] else "problems")
    return summary


# ------------------------------------------------------------------ alert

def alert_id(target: SchemaTarget) -> str:
    return ALERT_PREFIX + target.id[:8]


async def _clear_alert(db: AsyncSession, target: SchemaTarget) -> None:
    await db.execute(delete(AlertRead).where(AlertRead.alert_id == alert_id(target)))
    await db.execute(delete(Alert).where(Alert.id == alert_id(target)))


async def _raise_alert(db: AsyncSession, target: SchemaTarget, summary: dict) -> None:
    if summary.get("error"):
        title = f"Schema check could not run on {target.name}"
        text = f"The check could not read ClickHouse: {summary['error']}"
        stats = [["Checked", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M") + " UTC"]]
    else:
        failing = [i for i in summary["invariants"] if not i["ok"]]
        parts = []
        for key, label in (("missing", "missing"), ("drifted_hand", "changed by hand"),
                           ("drifted_generated", "generated, changed since ct-api built them"),
                           ("extra", "not in the design")):
            if summary[key]:
                parts.append(f"{len(summary[key])} object(s) {label}: {', '.join(summary[key][:5])}"
                             f"{' …' if len(summary[key]) > 5 else ''}.")
        for i in failing:
            parts.append(f"Invariant {i['name']}: {i.get('error') or str(i['count']) + ' row(s)'}.")
        if summary["ledger"] and summary["ledger"]["outside_tool"]:
            parts.append(f"Migrations applied outside the tool: {', '.join(summary['ledger']['outside_tool'])}.")
        title = f"Schema differs from the design on {target.name}"
        text = " ".join(parts)
        stats = [["Missing", str(len(summary["missing"]))],
                 ["Drifted", str(len(summary["drifted_hand"]) + len(summary["drifted_generated"]))],
                 ["Extra", str(len(summary["extra"]))],
                 ["Invariants failing", str(len(failing))]]
    detail = {"summary": text[:4000], "stats": stats, "series": [0, 0],
              "seriesLabel": "Nightly schema check", "actions": ["Open Schema", "Acknowledge"]}
    # Beacon seeds its starter alerts only into an empty table; seed first, so this alert
    # never stops them appearing on a new database.
    from app.api.routes.atlas_alerts import _ensure_alerts_seeded
    from app.atlas.deps import DEFAULT_USER
    await _ensure_alerts_seeded(db, DEFAULT_USER)
    alert = await db.get(Alert, alert_id(target))
    if alert is None:
        alert = Alert(id=alert_id(target), position=-1)
        db.add(alert)
    alert.sev = "high" if (summary.get("error") or summary.get("missing")) else "med"
    alert.icon = "alert"
    alert.title = title[:300]
    alert.meta = "Schema · ClickHouse"
    alert.time_label = "Nightly check"
    alert.detail = detail
    await db.execute(delete(AlertRead).where(AlertRead.alert_id == alert_id(target)))


# ------------------------------------------------------------------ nightly

async def check_all(session_factory, client_factory) -> None:
    async with session_factory() as db:
        await registry.sync(db)
        targets = (await db.execute(select(SchemaTarget))).scalars().all()
        # The reference first, so the others compare with tonight's reference hashes.
        for t in sorted(targets, key=lambda t: not t.is_reference):
            try:
                ch = await client_factory(db, t)
            except Exception as e:  # noqa: BLE001
                summary = {"ok_overall": False, "error": str(e)[:500]}
                t.last_check, t.last_check_at = summary, datetime.now(timezone.utc)
                await _raise_alert(db, t, summary)
                await db.commit()
                continue
            await run_check(db, t, ch)


async def nightly_loop(session_factory, client_factory) -> None:
    """Runs forever inside ct-api; started from the app lifespan after the tenant check."""
    from app.metrics.tz import tenant_tz
    from app.tenant_check import seconds_until
    while True:
        try:
            async with session_factory() as db:
                tz = await tenant_tz(db)
            wait = seconds_until(RUN_AT, tz)
            log.info("next schema check at %s %s (in %.0f min)", RUN_AT, tz, wait / 60)
            await asyncio.sleep(wait)
            await check_all(session_factory, client_factory)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- never let the loop die
            log.exception("nightly schema check failed; retrying in an hour")
            await asyncio.sleep(3600)
