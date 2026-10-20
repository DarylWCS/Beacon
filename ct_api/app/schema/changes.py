"""Schema changes: the unit of work (spec, "Changes and migrations"; plan Task 2.5).

draft -> (propose, validate) -> submit: the Houseplant file and the hand object files are
written, status `review` -> approve -> apply to one target at a time (status `applied`
once any target has it; a failure is `failed` with ClickHouse's text) -> roll back on a
target where it is the latest migration.

Each entry in `schema_changes.objects` (P6):
    object_id, kind, database, name, origin, action (create|alter|replace|drop),
    before_sql (file text, or the reference's live DDL for a generated object),
    after_sql (the new file text; hand objects), up/down ({environment: SQL}), note
"""
from __future__ import annotations

import asyncio
import difflib
import os
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import (
    SchemaApplyRun, SchemaChange, SchemaObject, SchemaObjectState, SchemaTarget, object_id,
)
from app.schema import houseplant, introspect, migration_file, propose, registry
from app.schema.migration_file import Problem, Sections
from app.schema.normalise import ddl_hash
from app.schema.registry import SERVER, SERVER_KINDS, parse_header, schema_root

ACTIONS = ("create", "alter", "replace", "drop")
EDITABLE = ("draft",)
APPLICABLE = ("approved", "applied", "failed", "rolled_back")

# One schema operation per target at a time (P16). One ct-api process, so a lock in
# memory is enough; a second request waits rather than interleaving Houseplant runs.
_locks: dict[str, asyncio.Lock] = {}


def target_lock(target_id: str) -> asyncio.Lock:
    return _locks.setdefault(target_id, asyncio.Lock())


class ChangeError(Exception):
    def __init__(self, status: int, message: str, problems: list[dict] | None = None):
        super().__init__(message)
        self.status, self.problems = status, problems or []


def version_tuple(v: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ entries

def header_for(kind: str, database: str, name: str) -> str:
    q = name if database == SERVER else f"{database}.{name}"
    return f"-- object: {q}\n-- kind: {kind}\n"


def ensure_header(text: str, kind: str, database: str, name: str) -> str:
    head = parse_header(text)
    q = name if database == SERVER else f"{database}.{name}"
    if head.get("object") == q and head.get("kind") == kind:
        return text
    return header_for(kind, database, name) + "\n" + text.lstrip("\n")


async def new_entry(db: AsyncSession, spec: dict, ref_live: dict[str, str]) -> dict:
    """An entry for an object joining a change. `spec` has object_id (registered) or
    kind/database/name (a new hand object), and action. `ref_live` is the reference's
    create_table_query by object id."""
    action = spec.get("action") or "replace"
    if action not in ACTIONS:
        raise ChangeError(422, f"action must be one of {', '.join(ACTIONS)}")
    oid = spec.get("object_id")
    if oid:
        o = await db.get(SchemaObject, oid)
        if o is None:
            raise ChangeError(404, f"no object {oid!r} in the registry")
        kind, database, name, origin = o.kind, o.database, o.name, o.origin
        before = registry.read_hand_file(o.ddl_file) if o.ddl_file else ref_live.get(oid)
    else:
        kind, database, name = spec.get("kind"), spec.get("database"), spec.get("name")
        if not (kind and database and name) or not re.fullmatch(r"[A-Za-z_]\w*", name):
            raise ChangeError(422, "a new object needs kind, database and a plain name")
        oid, origin, before = object_id(kind, database, name), "hand", ""
        action = "create"
        if await db.get(SchemaObject, oid):
            raise ChangeError(409, f"{oid} already exists; add it by object_id")
    after = "" if action == "drop" else (spec.get("after_sql") or before or header_for(kind, database, name))
    return {"object_id": oid, "kind": kind, "database": database, "name": name, "origin": origin,
            "action": action, "before_sql": before or "", "after_sql": after,
            "up": {"development": "", "production": ""}, "down": {"development": "", "production": ""},
            "note": None}


def sections(change: SchemaChange) -> Sections:
    """The migration's SQL: every entry's up in order, every down in reverse order.
    `test` inherits development unless an entry has test SQL of its own (a server whose
    current state differs, e.g. a TTL Cloud has and the container has not); then each
    entry without its own test SQL contributes its development SQL."""
    def pick(e: dict, d: str, env: str) -> str:
        sql = (e[d].get(env) or "").strip()
        return sql if sql or env != "test" else (e[d].get("development") or "").strip()

    envs = ["development", "production"]
    if any((e["up"].get("test") or e["down"].get("test") or "").strip() for e in change.objects):
        envs.append("test")
    up, down = {}, {}
    for env in envs:
        up[env] = "\n".join(s for s in (pick(e, "up", env) for e in change.objects) if s)
        down[env] = "\n".join(s for s in (pick(e, "down", env) for e in reversed(change.objects)) if s)
    return Sections(up=up, down=down)


def table_key(change: SchemaChange) -> str:
    e = change.objects[0] if change.objects else None
    return propose.qualified(e) if e else "ct_admin.schema_migrations"


def render(change: SchemaChange, version: str | None = None) -> str:
    return migration_file.render(version or change.migration_version or "0" * 14,
                                 migration_file.slug(change.title), table_key(change), sections(change))


def diff(change: SchemaChange) -> list[dict]:
    out = []
    for e in change.objects:
        if e["origin"] != "hand":
            continue
        lines = difflib.unified_diff((e["before_sql"] or "").splitlines(), (e["after_sql"] or "").splitlines(),
                                     fromfile=f"a/{e['object_id']}", tofile=f"b/{e['object_id']}", lineterm="")
        out.append({"object_id": e["object_id"], "diff": "\n".join(lines)})
    return out


# ------------------------------------------------------------------ propose / validate

def _live_columns(ch, database: str, name: str) -> list[tuple[str, str]] | None:
    rows = ch.query("SELECT name, type FROM system.columns WHERE database = {d:String} AND table = {t:String} "
                    "ORDER BY position", {"d": database, "t": name})
    return [(r[0], r[1]) for r in rows] or None


def _live_ddl(ch, database: str, name: str) -> str | None:
    rows = ch.query("SELECT create_table_query FROM system.tables WHERE database = {d:String} AND name = {t:String}",
                    {"d": database, "t": name})
    return rows[0][0] if rows else None


def propose_all(change: SchemaChange, ref) -> list[dict]:
    """Fill up/down for every entry. `ref` is the reference target's client (or None)."""
    out = []
    for e in change.objects:
        cols = ddl = None
        if ref is not None and e["kind"] == "table" and e["database"] != SERVER:
            cols = _live_columns(ref, e["database"], e["name"])
            ddl = _live_ddl(ref, e["database"], e["name"])
        p = propose.propose(e, cols, ddl)
        # SQL the author wrote for `test` alone is theirs; the rules only fill the rest.
        for d in ("up", "down"):
            if (e[d].get("test") or "").strip():
                p[d]["test"] = e[d]["test"]
        out.append({**e, "up": p["up"], "down": p["down"], "note": p["note"]})
    return out


def min_version_problems(change: SchemaChange, objects: dict[str, SchemaObject],
                         targets: list[SchemaTarget]) -> list[Problem]:
    out = []
    for e in change.objects:
        head = parse_header(e.get("after_sql") or "")
        need = head.get("min_ch_version") or getattr(objects.get(e["object_id"]), "min_ch_version", None)
        if not need:
            continue
        for t in targets:
            if t.ch_version and version_tuple(t.ch_version) < version_tuple(need):
                out.append(Problem("error", "file", f"{e['object_id']} needs ClickHouse {need}; "
                                                    f"{t.name} runs {t.ch_version}"))
    return out


async def validate(db: AsyncSession, change: SchemaChange, ref) -> list[dict]:
    if not change.objects:
        return [Problem("error", "file", "the change has no objects").as_dict()]
    problems: list[Problem] = []
    for e in change.objects:
        if e["origin"] == "hand" and e["action"] != "drop":
            head = parse_header(e.get("after_sql") or "")
            if not registry.statements_of(e.get("after_sql") or "").strip():
                problems.append(Problem("error", e["object_id"], "the file has no SQL"))
            if head.get("kind") and head["kind"] != e["kind"]:
                problems.append(Problem("error", e["object_id"], f"the header says kind {head['kind']}"))
    text = render(change)
    problems += migration_file.validate_text(text)
    if ref is not None and not any(p.level == "error" for p in problems):
        problems += await asyncio.to_thread(migration_file.check_syntax, ref, text)
    objects = {o.id: o for o in (await db.execute(select(SchemaObject))).scalars()}
    targets = (await db.execute(select(SchemaTarget))).scalars().all()
    problems += min_version_problems(change, objects, list(targets))
    return [p.as_dict() for p in problems]


# ------------------------------------------------------------------ submit / approve

def next_version(root: str | None = None) -> str:
    v = _now().strftime("%Y%m%d%H%M%S")
    existing = migration_file.list_files(root)
    while v in existing or (existing and v <= max(existing)):
        v = str(int(v) + 1)
    return v


def _hand_path(e: dict, root: str) -> str:
    return os.path.join(root, "schema", e["database"], e["kind"], f"{e['name']}.sql")


async def submit(db: AsyncSession, change: SchemaChange, ref, root: str | None = None) -> SchemaChange:
    if change.status not in EDITABLE:
        raise ChangeError(409, f"the change is {change.status}; only a draft can be submitted")
    problems = await validate(db, change, ref)
    if any(p["level"] == "error" for p in problems):
        raise ChangeError(422, "the change does not validate", problems)
    root = root or schema_root()
    version = next_version(root)
    path = migration_file.write(version, change.title, table_key(change), sections(change), root)
    for e in change.objects:
        if e["origin"] != "hand":
            continue
        fpath = _hand_path(e, root)
        if e["action"] == "drop":
            if os.path.exists(fpath):
                os.remove(fpath)
        else:
            os.makedirs(os.path.dirname(fpath), exist_ok=True)
            with open(fpath, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(ensure_header(e["after_sql"], e["kind"], e["database"], e["name"]).rstrip() + "\n")
    change.migration_version, change.migration_file, change.status = version, path, "review"
    await db.commit()
    await registry.sync(db, root)
    return change


async def approve(db: AsyncSession, change: SchemaChange, who: str) -> SchemaChange:
    from app.schema.auth import can_approve
    if change.status != "review":
        raise ChangeError(409, f"the change is {change.status}; only one in review can be approved")
    ok, why = can_approve(who, change.created_by)
    if not ok:
        raise ChangeError(403, why or "not allowed")
    change.status, change.approved_by, change.approved_at = "approved", who, _now()
    await db.commit()
    return change


# ------------------------------------------------------------------ apply / roll back

async def record_expected(db: AsyncSession, target: SchemaTarget, ch, entries: list[dict]) -> None:
    """After an apply or roll back: what is live now is what is expected on this target."""
    wanted_server: dict[str, set[str]] = {}
    for e in entries:
        if e["kind"] in SERVER_KINDS:
            wanted_server.setdefault(e["kind"], set()).add(e["name"])
    live = {lo.id: lo for lo in await asyncio.to_thread(introspect.read_all, ch, wanted_server)}
    now = _now()
    for e in entries:
        lo = live.get(e["object_id"])
        state = await db.get(SchemaObjectState, (target.id, e["object_id"]))
        if lo is None:
            if state is not None:
                await db.delete(state)
            continue
        h = ddl_hash(lo.ddl, ch.user)
        if state is None:
            state = SchemaObjectState(target_id=target.id, object_id=e["object_id"])
            db.add(state)
        state.exists, state.live_ddl, state.live_ddl_hash, state.expected_ddl_hash = True, lo.ddl, h, h
        state.status, state.checked_at = "ok", now


def restore_files(change: SchemaChange, root: str | None = None) -> None:
    """Once no target has the change any more, its hand files go back to how they were
    before it (a created object's file is removed), so the design matches the servers.
    The developer commits that too; the migration file stays as history."""
    root = root or schema_root()
    for e in change.objects:
        if e["origin"] != "hand":
            continue
        fpath = _hand_path(e, root)
        if e["action"] == "create" or not e.get("before_sql"):
            if os.path.exists(fpath):
                os.remove(fpath)
        else:
            os.makedirs(os.path.dirname(fpath), exist_ok=True)
            with open(fpath, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(e["before_sql"].rstrip() + "\n")


def _ledger_to_target(target: SchemaTarget, rows) -> None:
    if rows is None:
        return
    target.ledger = [[v, a] for v, a in rows]
    active = houseplant.active_versions(rows)
    target.schema_version = active[-1] if active else None


async def _run(db: AsyncSession, change: SchemaChange | None, target: SchemaTarget, kind: str,
               direction: str | None, outcome: houseplant.Outcome, started: datetime) -> None:
    db.add(SchemaApplyRun(change_id=change.id if change else None, target_id=target.id, kind=kind,
                          direction=direction, started_at=started, finished_at=_now(), ok=outcome.ok,
                          output=outcome.output, error=outcome.error))


async def init_target(db: AsyncSession, target: SchemaTarget, ch, params: dict, say=lambda _: None) -> dict:
    started = _now()
    async with target_lock(target.id):
        outcome = await houseplant.init(ch, params, target.environment, say)
    _ledger_to_target(target, outcome.ledger)
    await _run(db, None, target, "init", None, outcome, started)
    await db.commit()
    return {"ok": outcome.ok, "error": outcome.error, "schema_version": target.schema_version}


async def apply(db: AsyncSession, change: SchemaChange, target: SchemaTarget, ch, params: dict,
                say=lambda _: None) -> dict:
    if change.status not in APPLICABLE:
        raise ChangeError(409, f"the change is {change.status}; approve it first")
    objects = {o.id: o for o in (await db.execute(select(SchemaObject))).scalars()}
    problems = min_version_problems(change, objects, [target])
    if problems:
        raise ChangeError(422, problems[0].message, [p.as_dict() for p in problems])
    started = _now()
    async with target_lock(target.id):
        outcome = await houseplant.apply_up(ch, params, target.environment, change.migration_version, say)
        if outcome.ok:
            await record_expected(db, target, ch, change.objects)
    _ledger_to_target(target, outcome.ledger)
    await _run(db, change, target, "apply", "up", outcome, started)
    if outcome.ok:
        change.status = "applied"
    elif change.status != "applied":
        change.status = "failed"
    await db.commit()
    return {"ok": outcome.ok, "error": outcome.error, "output": outcome.output,
            "schema_version": target.schema_version}


async def rollback(db: AsyncSession, change: SchemaChange, target: SchemaTarget, ch, params: dict,
                   say=lambda _: None) -> dict:
    if not change.migration_version:
        raise ChangeError(409, "the change has no migration yet")
    text = migration_file.read(change.migration_version)
    started = _now()
    async with target_lock(target.id):
        outcome = await houseplant.apply_down(ch, params, target.environment, change.migration_version, text, say)
        if outcome.ok:
            await record_expected(db, target, ch, change.objects)
    _ledger_to_target(target, outcome.ledger)
    await _run(db, change, target, "rollback", "down", outcome, started)
    if outcome.ok:
        still = [t for t in (await db.execute(select(SchemaTarget))).scalars()
                 if change.migration_version in houseplant.active_versions(t.ledger or [])]
        if not still:
            change.status = "rolled_back"
            restore_files(change)
            await registry.sync(db)
    await db.commit()
    if not outcome.ok and outcome.output == "" and outcome.error:
        raise ChangeError(409, outcome.error)
    return {"ok": outcome.ok, "error": outcome.error, "output": outcome.output,
            "schema_version": target.schema_version}


def applied_on(change: SchemaChange, targets: list[SchemaTarget]) -> list[dict]:
    out = []
    for t in targets:
        active = houseplant.active_versions(t.ledger or [])
        out.append({"target_id": t.id, "target": t.name, "environment": t.environment,
                    "has_ledger": t.ledger is not None,
                    "applied": bool(change.migration_version) and change.migration_version in active,
                    "latest": bool(active) and active[-1] == change.migration_version})
    return out


def pending_versions(target: SchemaTarget, root: str | None = None,
                     retired: set[str] | frozenset = frozenset()) -> list[str]:
    """Migration files this target has not applied. `retired` are the versions of changes
    rolled back everywhere (rolled_back_versions): history, not work to do, so they are
    not pending (the Phase 2 acceptance change sat there as "1 pending" for ever)."""
    active = set(houseplant.active_versions(target.ledger or []))
    return [v for v in migration_file.list_files(root) if v not in active and v not in retired]


async def rolled_back_versions(db: AsyncSession) -> set[str]:
    return {c.migration_version for c in (await db.execute(select(SchemaChange))).scalars()
            if c.migration_version and c.status == "rolled_back"}
