"""ClickHouse schema manager API, Phase 1: registry, targets and checks (read-only).

Design: docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md;
plan: docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.sse import sse_response
from app.db import async_session, get_db
from app.models.accumulator import Accumulator
from app.models.app_setting import EVENT_CH_KEY, AppSetting
from app.models.atlas import Card
from app.models.batch_feed import BatchFeed
from app.models.connection import Connection
from app.models.report import Report
from app.models.schema import (
    SchemaChange, SchemaRelease,
    ENVIRONMENTS, SchemaApplyRun, SchemaObject, SchemaObjectState, SchemaTarget,
)
from app.schema import changes
from app.schema import check as schema_check
from app.schema import registry
from app.schema.auth import actor
from app.schema.targets import TargetError, client_for, target_params

router = APIRouter(prefix="/schema", tags=["schema"])


def get_client_factory():
    """FastAPI dependency: `async (db, target) -> client`; tests override it with fakes."""
    return client_for


def get_params_factory():
    """FastAPI dependency: `async (db, target) -> clickhouse_connect params` for Houseplant."""
    return target_params


def get_session_factory():
    """Sessions for streamed runs, which outlive the request's own session."""
    return async_session


# ------------------------------------------------------------------ objects

def _object_out(o: SchemaObject, state: SchemaObjectState | None = None) -> dict:
    out = {"id": o.id, "database": o.database, "name": o.name, "kind": o.kind, "layer": o.layer,
           "origin": o.origin, "origin_ref": o.origin_ref, "ddl_file": o.ddl_file,
           "generator": o.generator, "owner": o.owner, "description": o.description,
           "min_ch_version": o.min_ch_version, "depends_on": o.depends_on or [],
           "retired_at": o.retired_at}
    if state is not None:
        out["status"] = state.status
        out["file_match"] = state.file_match
        out["checked_at"] = state.checked_at
    return out


@router.get("/objects")
async def list_objects(database: str | None = None, kind: str | None = None,
                       layer: str | None = None, origin: str | None = None,
                       target: str | None = None, status: str | None = None,
                       origin_ref: str | None = None,
                       retired: bool = False, db: AsyncSession = Depends(get_db)):
    """Registered objects, with their status on `target` when given. `status=extra` lists
    the live objects on that target the registry does not know."""
    stmt = select(SchemaObject)
    if not retired:
        stmt = stmt.where(SchemaObject.retired_at.is_(None))
    for col, value in ((SchemaObject.database, database), (SchemaObject.kind, kind),
                       (SchemaObject.layer, layer), (SchemaObject.origin, origin),
                       (SchemaObject.origin_ref, origin_ref)):
        if value:
            stmt = stmt.where(col == value)
    objects = (await db.execute(stmt.order_by(SchemaObject.database, SchemaObject.kind,
                                              SchemaObject.name))).scalars().all()
    states: dict[str, SchemaObjectState] = {}
    if target:
        states = {s.object_id: s for s in (await db.execute(select(SchemaObjectState).where(
            SchemaObjectState.target_id == target))).scalars()}
    out = [_object_out(o, states.get(o.id)) for o in objects]
    if target and status == "extra":
        return [{"id": s.object_id, "kind": s.object_id.split(":", 1)[0],
                 "database": s.object_id.split(":", 1)[1].split(".", 1)[0],
                 "name": s.object_id.split(":", 1)[1].split(".", 1)[1],
                 "status": "extra", "checked_at": s.checked_at}
                for s in states.values() if s.status == "extra"]
    if status:
        out = [o for o in out if o.get("status") == status]
    return out


async def _where_used(db: AsyncSession, o: SchemaObject) -> list[dict]:
    out = []
    if o.origin == "feed" and o.origin_ref:
        feed = await db.get(BatchFeed, o.origin_ref)
        if feed:
            out.append({"type": "feed", "id": feed.id, "name": feed.name, "role": "source"})
    if o.origin == "measure" and o.origin_ref:
        out.append({"type": "measure", "id": o.origin_ref, "name": o.origin_ref, "role": "source"})
    qualified = f"{o.database}.{o.name}"
    for acc in (await db.execute(select(Accumulator).where(
            Accumulator.source_view == o.name))).scalars():
        if o.database == "ct_reporting":
            out.append({"type": "measure", "id": acc.id, "name": acc.display_name, "role": "reads"})
    for rep in (await db.execute(select(Report))).scalars():
        if qualified in (rep.sql or "") or (o.database == "ct_reporting" and o.name in (rep.sql or "")):
            out.append({"type": "report", "id": rep.id, "name": rep.name, "role": "reads"})
    for card in (await db.execute(select(Card).where(Card.query_binding.is_not(None)))).scalars():
        sql = (card.query_binding or {}).get("sql") or ""
        if qualified in sql or (o.database == "ct_reporting" and o.name in sql):
            out.append({"type": "card", "id": card.id, "name": card.title, "role": "reads"})
    return out


@router.get("/objects/{object_id:path}")
async def get_object(object_id: str, db: AsyncSession = Depends(get_db)):
    o = await db.get(SchemaObject, object_id)
    if o is None:
        raise HTTPException(404, f"no object {object_id!r} in the registry")
    states = (await db.execute(select(SchemaObjectState, SchemaTarget).join(
        SchemaTarget, SchemaTarget.id == SchemaObjectState.target_id).where(
        SchemaObjectState.object_id == object_id))).all()
    out = _object_out(o)
    out["ddl"] = registry.read_hand_file(o.ddl_file) if o.ddl_file else None
    out["targets"] = [{"target_id": t.id, "target": t.name, "status": s.status,
                       "file_match": s.file_match, "live_ddl": s.live_ddl,
                       "live_ddl_hash": s.live_ddl_hash, "expected_ddl_hash": s.expected_ddl_hash,
                       "checked_at": s.checked_at} for s, t in states]
    out["where_used"] = await _where_used(db, o)
    # The assistant catalogue's descriptions (edited with PUT objects/{id}/description; a
    # GET of that path would be taken by this route, whose id matches any path).
    from app.schema import catalogue
    out["catalogue"] = await catalogue.descriptions(db, o.database, o.name)
    return out


@router.post("/registry/sync")
async def sync_registry(db: AsyncSession = Depends(get_db)):
    """Re-read clickhouse/schema/ and the configuration into schema_objects."""
    return await registry.sync(db)


# ------------------------------------------------------------------ targets

class TargetIn(BaseModel):
    connection_id: str
    environment: str
    name: str | None = None
    is_reference: bool | None = None


class TargetPatch(BaseModel):
    environment: str | None = None
    name: str | None = None
    is_reference: bool | None = None


def _target_out(t: SchemaTarget, conn: Connection | None = None, retired: set[str] = frozenset()) -> dict:
    return {"id": t.id, "connection_id": t.connection_id, "name": t.name,
            "connection_name": conn.name if conn else None,
            "host": (conn.params or {}).get("host") if conn else None,
            "environment": t.environment, "is_reference": t.is_reference,
            "ch_version": t.ch_version, "schema_version": t.schema_version,
            "last_check_at": t.last_check_at, "last_check": t.last_check,
            "drift_count": t.drift_count, "bootstrap_status": t.bootstrap_status,
            "has_ledger": t.ledger is not None,
            "pending": changes.pending_versions(t, retired=retired) if t.ledger is not None else []}


async def _target(db: AsyncSession, target_id: str) -> SchemaTarget:
    t = await db.get(SchemaTarget, target_id)
    if t is None:
        raise HTTPException(404, "no such target")
    return t


async def _set_reference(db: AsyncSession, target: SchemaTarget) -> None:
    for other in (await db.execute(select(SchemaTarget).where(
            SchemaTarget.is_reference.is_(True)))).scalars():
        other.is_reference = False
    target.is_reference = True


@router.get("/targets")
async def list_targets(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(SchemaTarget, Connection).join(
        Connection, Connection.id == SchemaTarget.connection_id, isouter=True))).all()
    retired = await changes.rolled_back_versions(db)
    out = [_target_out(t, c, retired) for t, c in rows]
    return sorted(out, key=lambda t: (not t["is_reference"], t["name"]))


@router.post("/targets", status_code=201)
async def add_target(body: TargetIn, db: AsyncSession = Depends(get_db),
                     client_factory=Depends(get_client_factory)):
    """Register a ClickHouse connection as a target. Reads `SELECT version()`. The first
    target is the reference unless told otherwise; the designated event connection is
    the one to choose (spec, "Targets and bootstrap")."""
    if body.environment not in ENVIRONMENTS:
        raise HTTPException(422, f"environment must be one of {', '.join(ENVIRONMENTS)}")
    conn = await db.get(Connection, body.connection_id)
    if conn is None or conn.conn_type != "clickhouse":
        raise HTTPException(422, "connection_id must name a ClickHouse connection")
    if (await db.execute(select(SchemaTarget).where(
            SchemaTarget.connection_id == body.connection_id))).scalars().first():
        raise HTTPException(409, f"connection {conn.name!r} is already a target")
    t = SchemaTarget(connection_id=conn.id, name=body.name or conn.name,
                     environment=body.environment, is_reference=False)
    db.add(t)
    has_reference = (await db.execute(select(SchemaTarget).where(
        SchemaTarget.is_reference.is_(True)))).scalars().first() is not None
    if body.is_reference or (body.is_reference is None and not has_reference):
        await _set_reference(db, t)
    try:
        ch = await client_factory(db, t)
        t.ch_version = (await asyncio.to_thread(ch.query, "SELECT version()"))[0][0]
    except TargetError as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # noqa: BLE001 -- registered anyway; the check will report it
        t.last_check = {"ok_overall": False, "error": f"could not connect: {str(e)[:300]}"}
    await db.commit()
    return _target_out(t, conn)


@router.put("/targets/{target_id}")
async def update_target(target_id: str, body: TargetPatch, db: AsyncSession = Depends(get_db)):
    t = await _target(db, target_id)
    if body.environment is not None:
        if body.environment not in ENVIRONMENTS:
            raise HTTPException(422, f"environment must be one of {', '.join(ENVIRONMENTS)}")
        t.environment = body.environment
    if body.name:
        t.name = body.name
    if body.is_reference:
        await _set_reference(db, t)
    elif body.is_reference is False:
        t.is_reference = False
    await db.commit()
    return _target_out(t, await db.get(Connection, t.connection_id), await changes.rolled_back_versions(db))


@router.delete("/targets/{target_id}", status_code=204)
async def delete_target(target_id: str, db: AsyncSession = Depends(get_db)):
    """Forget a target and what was checked on it. Nothing on the server changes."""
    t = await _target(db, target_id)
    await db.delete(t)
    await db.commit()


@router.get("/target-suggestions")
async def target_suggestions(db: AsyncSession = Depends(get_db)):
    """ClickHouse connections not yet targets, the designated event connection first."""
    taken = set((await db.execute(select(SchemaTarget.connection_id))).scalars())
    designated = await db.get(AppSetting, EVENT_CH_KEY)
    rows = (await db.execute(select(Connection).where(Connection.conn_type == "clickhouse"))).scalars()
    out = [{"connection_id": c.id, "name": c.name, "host": (c.params or {}).get("host"),
            "user": (c.params or {}).get("user"), "enabled": c.enabled,
            "designated_event_connection": bool(designated and designated.value == c.id)}
           for c in rows if c.id not in taken]
    return sorted(out, key=lambda c: (not c["designated_event_connection"], c["name"]))


# ------------------------------------------------------------------ check

@dataclass
class _Event:
    type: str
    data: dict


async def _run_check(session_factory, client_factory, target_id: str, say) -> dict:
    started = datetime.now(timezone.utc)
    lines: list[str] = []

    def log(line: str) -> None:
        lines.append(f"{datetime.now(timezone.utc):%H:%M:%S} {line}")
        say(line)

    async with session_factory() as db:
        target = await db.get(SchemaTarget, target_id)
        log("syncing the registry")
        counts = await registry.sync(db)
        log(f"registry: {counts['objects']} objects ({counts['added']} new, {counts['retired']} retired)")
        try:
            ch = await client_factory(db, target)
            summary = await schema_check.run_check(db, target, ch, log)
        except TargetError as e:
            summary = {"ok_overall": False, "error": str(e)}
            log(f"check failed: {e}")
        db.add(SchemaApplyRun(target_id=target_id, kind="check", started_at=started,
                              finished_at=datetime.now(timezone.utc),
                              ok=bool(summary.get("ok_overall")), output="\n".join(lines),
                              error=summary.get("error")))
        await db.commit()
    return summary


@router.post("/targets/{target_id}/check")
async def check_target(target_id: str, stream: bool = False, db: AsyncSession = Depends(get_db),
                       client_factory=Depends(get_client_factory),
                       session_factory=Depends(get_session_factory)):
    """Check one target now. `stream=true` answers with server-sent events (`log` lines,
    then `done` with the summary); otherwise the summary when it finishes."""
    await _target(db, target_id)
    if not stream:
        return await _run_check(session_factory, client_factory, target_id, lambda _: None)

    async def events():
        queue: asyncio.Queue = asyncio.Queue()
        task = asyncio.create_task(_run_check(session_factory, client_factory, target_id,
                                              lambda line: queue.put_nowait(line)))
        while not task.done() or not queue.empty():
            try:
                line = await asyncio.wait_for(queue.get(), timeout=0.5)
                yield _Event("log", {"line": line})
            except asyncio.TimeoutError:
                continue
        yield _Event("done", {"summary": task.result()})
    return sse_response(events)


@router.get("/targets/{target_id}/runs")
async def list_runs(target_id: str, limit: int = Query(30, le=200), db: AsyncSession = Depends(get_db)):
    await _target(db, target_id)
    rows = (await db.execute(select(SchemaApplyRun).where(SchemaApplyRun.target_id == target_id)
                             .order_by(SchemaApplyRun.started_at.desc()).limit(limit))).scalars()
    return [{"id": r.id, "kind": r.kind, "change_id": r.change_id, "direction": r.direction,
             "started_at": r.started_at, "finished_at": r.finished_at, "ok": r.ok,
             "output": r.output, "error": r.error} for r in rows]


@router.get("/targets/{target_id}/show-create/{object_id:path}")
async def live_ddl(target_id: str, object_id: str, db: AsyncSession = Depends(get_db),
                   client_factory=Depends(get_client_factory)):
    """`SHOW CREATE` for one table, view or dictionary on a target, formatted as
    ClickHouse prints it (the check stores the one-line form)."""
    t = await _target(db, target_id)
    kind, _, qualified = object_id.partition(":")
    if kind not in schema_check.FILE_COMPARABLE:
        raise HTTPException(422, "SHOW CREATE is offered for tables, views and dictionaries")
    database, _, name = qualified.partition(".")
    ch = await client_factory(db, t)
    keyword = "DICTIONARY" if kind == "dictionary" else "TABLE"
    try:
        rows = await asyncio.to_thread(ch.query, f"SHOW CREATE {keyword} `{database}`.`{name}`")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(404, str(e).splitlines()[0][:300])
    return {"ddl": rows[0][0] if rows else None}


# ------------------------------------------------------------------ streaming helper

def _maybe_stream(stream: bool, work):
    """`work(say)` is a coroutine function returning a dict. Without `stream` this returns
    None and the caller awaits `work` itself; with it, `log` events then `done` with the
    dict (or `error`)."""
    if not stream:
        return None

    async def events():
        queue: asyncio.Queue = asyncio.Queue()
        task = asyncio.create_task(work(lambda line: queue.put_nowait(line)))
        while not task.done() or not queue.empty():
            try:
                yield _Event("log", {"line": await asyncio.wait_for(queue.get(), timeout=0.5)})
            except asyncio.TimeoutError:
                continue
        try:
            yield _Event("done", {"result": task.result()})
        except changes.ChangeError as e:
            yield _Event("error", {"message": str(e), "problems": e.problems})
    return sse_response(events)


def _raise(e: changes.ChangeError):
    detail = {"message": str(e), "problems": e.problems} if e.problems else str(e)
    raise HTTPException(e.status, detail)


async def _reference(db: AsyncSession, client_factory):
    """The reference target and its client, or (target, None) when it is unreachable and
    (None, None) when there is none; validation then skips the server checks and says so."""
    ref = (await db.execute(select(SchemaTarget).where(SchemaTarget.is_reference.is_(True)))).scalars().first()
    if ref is None:
        return None, None
    try:
        return ref, await client_factory(db, ref)
    except Exception:  # noqa: BLE001
        return ref, None


# ------------------------------------------------------------------ targets: ledger

@router.post("/targets/{target_id}/init")
async def init_target(target_id: str, db: AsyncSession = Depends(get_db),
                      client_factory=Depends(get_client_factory), params_factory=Depends(get_params_factory)):
    """Create ct_admin and Houseplant's ledger on the target, and mark the baseline: what
    is there now counts as version 0. Safe to repeat."""
    t = await _target(db, target_id)
    ch = await client_factory(db, t)
    result = await changes.init_target(db, t, ch, await params_factory(db, t))
    if not result["ok"]:
        raise HTTPException(502, result["error"])
    return result


@router.get("/migrations")
async def list_migrations(db: AsyncSession = Depends(get_db)):
    """Every migration file, with its change and the targets it is applied on."""
    from app.schema import migration_file
    from app.schema.houseplant import active_versions
    rows = {c.migration_version: c for c in (await db.execute(select(SchemaChange))).scalars() if c.migration_version}
    targets = (await db.execute(select(SchemaTarget))).scalars().all()
    out = []
    for version, fname in migration_file.list_files().items():
        c = rows.get(version)
        out.append({"version": version, "file": fname, "change_id": c.id if c else None,
                    "title": c.title if c else None, "status": c.status if c else None,
                    "applied_on": [t.name for t in targets if version in active_versions(t.ledger or [])]})
    return out


# ------------------------------------------------------------------ changes

class ChangeIn(BaseModel):
    title: str
    description: str | None = None


class EntryIn(BaseModel):
    object_id: str | None = None
    kind: str | None = None
    database: str | None = None
    name: str | None = None
    action: str | None = None
    after_sql: str | None = None
    up: dict[str, str] | None = None
    down: dict[str, str] | None = None


class ChangePatch(BaseModel):
    title: str | None = None
    description: str | None = None
    objects: list[EntryIn] | None = None


def _change_out(c: SchemaChange, targets: list[SchemaTarget] | None = None, detail: bool = False) -> dict:
    out = {"id": c.id, "title": c.title, "description": c.description, "status": c.status,
           "migration_version": c.migration_version, "migration_file": c.migration_file,
           "created_by": c.created_by, "approved_by": c.approved_by, "approved_at": c.approved_at,
           "created_at": c.created_at, "updated_at": c.updated_at,
           "objects": [{k: e.get(k) for k in ("object_id", "kind", "database", "name", "origin", "action")}
                       for e in c.objects]}
    if targets is not None:
        out["targets"] = changes.applied_on(c, targets)
    if detail:
        out["objects"] = c.objects
        out["diff"] = changes.diff(c)
        out["migration"] = changes.render(c) if c.objects else None
    return out


async def _change(db: AsyncSession, change_id: str) -> SchemaChange:
    c = await db.get(SchemaChange, change_id)
    if c is None:
        raise HTTPException(404, "no such change")
    return c


async def _change_with_targets(db: AsyncSession, change_id: str) -> dict:
    c = await _change(db, change_id)
    targets = (await db.execute(select(SchemaTarget))).scalars().all()
    return _change_out(c, list(targets), detail=True)


@router.get("/changes")
async def list_changes(db: AsyncSession = Depends(get_db)):
    targets = (await db.execute(select(SchemaTarget))).scalars().all()
    rows = (await db.execute(select(SchemaChange).order_by(SchemaChange.created_at.desc()))).scalars().all()
    return [_change_out(c, list(targets)) for c in rows]


@router.post("/changes", status_code=201)
async def create_change(body: ChangeIn, db: AsyncSession = Depends(get_db), who: str = Depends(actor)):
    if not body.title.strip():
        raise HTTPException(422, "a change needs a title")
    c = SchemaChange(title=body.title.strip()[:200], description=body.description, status="draft",
                     created_by=who, objects=[])
    db.add(c)
    await db.commit()
    return _change_out(c, [], detail=True)


@router.get("/changes/{change_id}")
async def get_change(change_id: str, db: AsyncSession = Depends(get_db)):
    return await _change_with_targets(db, change_id)


@router.put("/changes/{change_id}")
async def update_change(change_id: str, body: ChangePatch, db: AsyncSession = Depends(get_db),
                        client_factory=Depends(get_client_factory)):
    """Edit a draft: title, description, and the object list. An entry not yet in the
    change gets its before text from its file or, for a generated object, the reference
    server; one already there keeps it and takes the new after_sql / up / down."""
    c = await _change(db, change_id)
    if c.status not in changes.EDITABLE:
        raise HTTPException(409, f"the change is {c.status}; only a draft can be edited")
    if body.title is not None:
        c.title = body.title.strip()[:200] or c.title
    if body.description is not None:
        c.description = body.description
    if body.objects is not None:
        current = {e["object_id"]: e for e in c.objects}
        ref_live: dict[str, str] = {}
        if any(o.object_id and o.object_id not in current for o in body.objects):
            _ref, ch = await _reference(db, client_factory)
            if ch is not None:
                from app.models.schema import object_id as oid_of
                from app.schema.introspect import TABLES_SQL, kind_of_engine
                rows = await asyncio.to_thread(ch.query, TABLES_SQL)
                ref_live = {oid_of(kind_of_engine(e), d, n): ddl for d, n, e, ddl in rows}
        entries = []
        try:
            for spec in body.objects:
                if spec.object_id and spec.object_id in current:
                    e = dict(current[spec.object_id])
                    if spec.action:
                        e["action"] = spec.action
                else:
                    e = await changes.new_entry(db, spec.model_dump(), ref_live)
                if spec.after_sql is not None:
                    e["after_sql"] = spec.after_sql
                if spec.up is not None:
                    e["up"] = {**e["up"], **spec.up}
                if spec.down is not None:
                    e["down"] = {**e["down"], **spec.down}
                entries.append(e)
        except changes.ChangeError as e:
            _raise(e)
        c.objects = entries
    await db.commit()
    return await _change_with_targets(db, change_id)


@router.delete("/changes/{change_id}", status_code=204)
async def delete_change(change_id: str, db: AsyncSession = Depends(get_db)):
    c = await _change(db, change_id)
    if c.status != "draft":
        raise HTTPException(409, "only a draft can be deleted; a submitted change's migration file is history")
    await db.delete(c)
    await db.commit()


@router.post("/changes/{change_id}/propose")
async def propose_change(change_id: str, db: AsyncSession = Depends(get_db),
                         client_factory=Depends(get_client_factory)):
    """Fill up/down for every object from the spec's rules; blanks come with a note."""
    c = await _change(db, change_id)
    if c.status not in changes.EDITABLE:
        raise HTTPException(409, f"the change is {c.status}; only a draft can be changed")
    _ref, ch = await _reference(db, client_factory)
    c.objects = await asyncio.to_thread(changes.propose_all, c, ch)
    await db.commit()
    return await _change_with_targets(db, change_id)


@router.post("/changes/{change_id}/validate")
async def validate_change(change_id: str, db: AsyncSession = Depends(get_db),
                          client_factory=Depends(get_client_factory)):
    c = await _change(db, change_id)
    ref, ch = await _reference(db, client_factory)
    problems = await changes.validate(db, c, ch)
    if ch is None:
        problems.append({"level": "info", "where": "file",
                         "message": "statements not parsed on a server: "
                                    + ("there is no reference target" if ref is None else f"{ref.name} is unreachable")})
    return {"ok": not any(p["level"] == "error" for p in problems), "problems": problems}


@router.post("/changes/{change_id}/submit")
async def submit_change(change_id: str, db: AsyncSession = Depends(get_db),
                        client_factory=Depends(get_client_factory)):
    """Validate, then write the Houseplant file and the hand object files into the
    clickhouse/ folder. The developer commits them (spec D4)."""
    c = await _change(db, change_id)
    _ref, ch = await _reference(db, client_factory)
    try:
        await changes.submit(db, c, ch)
    except changes.ChangeError as e:
        _raise(e)
    return await _change_with_targets(db, change_id)


@router.post("/changes/{change_id}/approve")
async def approve_change(change_id: str, db: AsyncSession = Depends(get_db), who: str = Depends(actor)):
    c = await _change(db, change_id)
    try:
        await changes.approve(db, c, who)
    except changes.ChangeError as e:
        _raise(e)
    return await _change_with_targets(db, change_id)


async def _apply_like(fn, change_id, target_id, stream, db, client_factory, params_factory, session_factory):
    await _change(db, change_id)
    await _target(db, target_id)

    async def work(say):
        async with session_factory() as s:
            c, t = await s.get(SchemaChange, change_id), await s.get(SchemaTarget, target_id)
            ch = await client_factory(s, t)
            return await fn(s, c, t, ch, await params_factory(s, t), say)
    streamed = _maybe_stream(stream, work)
    if streamed is not None:
        return streamed
    try:
        return await work(lambda _: None)
    except changes.ChangeError as e:
        _raise(e)


@router.post("/changes/{change_id}/apply")
async def apply_change(change_id: str, target: str, stream: bool = False, db: AsyncSession = Depends(get_db),
                       client_factory=Depends(get_client_factory), params_factory=Depends(get_params_factory),
                       session_factory=Depends(get_session_factory)):
    """Run the change's migration on one target (`houseplant migrate:up <version>`)."""
    return await _apply_like(changes.apply, change_id, target, stream, db, client_factory,
                             params_factory, session_factory)


@router.post("/changes/{change_id}/rollback")
async def rollback_change(change_id: str, target: str, stream: bool = False, db: AsyncSession = Depends(get_db),
                          client_factory=Depends(get_client_factory), params_factory=Depends(get_params_factory),
                          session_factory=Depends(get_session_factory)):
    """`houseplant migrate:down` on one target; only when this change is the latest there."""
    return await _apply_like(changes.rollback, change_id, target, stream, db, client_factory,
                             params_factory, session_factory)


@router.post("/targets/{target_id}/apply-pending")
async def apply_pending(target_id: str, db: AsyncSession = Depends(get_db),
                        client_factory=Depends(get_client_factory), params_factory=Depends(get_params_factory)):
    """Apply every pending migration whose change is approved, in version order, stopping
    at the first failure. A pending file without an approved change stops the run."""
    t = await _target(db, target_id)
    by_version = {c.migration_version: c for c in (await db.execute(select(SchemaChange))).scalars()
                  if c.migration_version}
    ch = await client_factory(db, t)
    params = await params_factory(db, t)
    results = []
    for version in changes.pending_versions(t, retired=await changes.rolled_back_versions(db)):
        c = by_version.get(version)
        if c is None or c.status not in changes.APPLICABLE:
            results.append({"version": version, "ok": False,
                            "error": "no change in the tool for this file" if c is None else f"its change is {c.status}"})
            break
        try:
            r = await changes.apply(db, c, t, ch, params)
        except changes.ChangeError as e:
            r = {"ok": False, "error": str(e)}
        results.append({"version": version, "ok": r["ok"], "error": r.get("error")})
        if not r["ok"]:
            break
    return {"results": results, "schema_version": t.schema_version}


# ------------------------------------------------------------------ releases

class ReleaseIn(BaseModel):
    tag: str
    notes: str | None = None
    migration_version: str | None = None


def _release_out(r: SchemaRelease) -> dict:
    return {"tag": r.tag, "migration_version": r.migration_version, "notes": r.notes,
            "created_by": r.created_by, "created_at": r.created_at, "snapshot_file": r.snapshot_file}


@router.get("/releases")
async def list_releases(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(SchemaRelease).order_by(SchemaRelease.migration_version.desc()))).scalars()
    return [_release_out(r) for r in rows]


@router.post("/releases", status_code=201)
async def create_release(body: ReleaseIn, db: AsyncSession = Depends(get_db), who: str = Depends(actor),
                         client_factory=Depends(get_client_factory)):
    """Pin a migration version under a tag and write clickhouse/schema/snapshots/schema_<tag>.sql.
    Tag git with the same name."""
    import os
    import re as _re

    from app.schema import migration_file, snapshot
    tag = body.tag.strip()
    if not _re.fullmatch(r"v\d+(\.\d+){0,2}", tag):
        raise HTTPException(422, "a tag looks like v1.2")
    if await db.get(SchemaRelease, tag):
        raise HTTPException(409, f"release {tag} exists")
    files = migration_file.list_files()
    version = body.migration_version or (max(files) if files else None)
    if not version or version not in files:
        raise HTTPException(422, "no such migration version" if version else "there are no migrations yet")
    ref, ch = await _reference(db, client_factory)
    if ch is None:
        raise HTTPException(503, "the reference target is needed for the generated objects' DDL")
    try:
        text = await snapshot.build(db, ch, tag, version, ref.name)
    except ValueError as e:
        raise HTTPException(422, str(e))
    rel_path = f"schema/snapshots/schema_{tag}.sql"
    path = os.path.join(registry.schema_root(), rel_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    r = SchemaRelease(tag=tag, migration_version=version, notes=body.notes, created_by=who,
                      created_at=datetime.now(timezone.utc), snapshot_file=f"clickhouse/{rel_path}")
    db.add(r)
    await db.commit()
    return _release_out(r)


@router.get("/releases/{tag}/snapshot")
async def release_snapshot(tag: str, db: AsyncSession = Depends(get_db)):
    """The release's snapshot file as written."""
    from fastapi.responses import PlainTextResponse
    r = await db.get(SchemaRelease, tag)
    if r is None or not r.snapshot_file:
        raise HTTPException(404, "no such release")
    from app.schema.snapshot import with_passwords
    text = registry.read_hand_file(r.snapshot_file)
    if text is None:
        raise HTTPException(404, f"{r.snapshot_file} is not in the clickhouse/ folder")
    return PlainTextResponse(with_passwords(text), headers={"Content-Disposition": f'attachment; filename="schema_{tag}.sql"'})


@router.get("/snapshot")
async def preview_snapshot(db: AsyncSession = Depends(get_db), client_factory=Depends(get_client_factory)):
    """The snapshot a release made now would hold, without saving anything."""
    from fastapi.responses import PlainTextResponse

    from app.schema import migration_file, snapshot
    files = migration_file.list_files()
    ref, ch = await _reference(db, client_factory)
    if ch is None:
        raise HTTPException(503, "the reference target is needed for the generated objects' DDL")
    try:
        text = await snapshot.build(db, ch, "preview", max(files) if files else "0" * 14, ref.name)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return PlainTextResponse(snapshot.with_passwords(text))


# ------------------------------------------------------------------ generated objects (Phase 3)

def get_build_client_factory():
    """FastAPI dependency: `async (db, connection_id) -> client` for builds; tests override it."""
    from app.schema.build import client_for_connection
    return client_for_connection


@router.post("/objects/{object_id:path}/rebuild")
async def rebuild_object(object_id: str, db: AsyncSession = Depends(get_db)):
    """Build a generated object again, with everything its origin owns (a feed's six
    objects, an event type's tables, a measure), and record the result."""
    from app.schema import build
    o = await db.get(SchemaObject, object_id)
    if o is None:
        raise HTTPException(404, f"no object {object_id!r} in the registry")
    if o.origin == "hand":
        raise HTTPException(422, "a hand object changes through a schema change, not a rebuild")
    try:
        return await build.rebuild(db, o)
    except build.BuildError as e:
        raise HTTPException(422, str(e))


@router.post("/feeds/{feed_id}/build")
async def build_feed(feed_id: str, db: AsyncSession = Depends(get_db),
                     client_factory=Depends(get_build_client_factory)):
    """Build a cdc feed's ClickHouse objects now (what saving the feed does in the background)."""
    from app.schema import build
    feed = await build._feed(db, feed_id)
    if feed is None:
        raise HTTPException(404, "no such feed")
    if not build.feed_is_built_here(feed):
        raise HTTPException(422, "only an enabled cdc feed with columns and a primary key has ClickHouse objects")
    try:
        ch = await client_factory(db, feed.target_connection_id or await build.event_connection_id(db))
        return await build.build_feed(db, feed, ch=ch)
    except build.BuildError as e:
        raise HTTPException(422, str(e))


async def _event_client(db: AsyncSession, client_factory):
    from app.schema import build
    try:
        return await client_factory(db, await build.event_connection_id(db))
    except build.BuildError as e:
        raise HTTPException(422, str(e))


@router.get("/generated/reporting-views.sql")
async def reporting_views_file(db: AsyncSession = Depends(get_db),
                               client_factory=Depends(get_build_client_factory)):
    """generated/ct_reporting_views.sql as reporting step 10 writes it: every enabled cdc
    feed's rv_/rh_ view from the live source columns. `X-Missing-Sources` counts the feeds
    whose ct_master view does not exist yet; the body lists none of them."""
    from fastapi.responses import PlainTextResponse

    from app.schema import build
    from app.schema.generators import reporting_views
    ch = await _event_client(db, client_factory)
    stmts, missing, n_feeds = await build.reporting_views_all(db, ch)
    return PlainTextResponse(reporting_views.render_file(stmts, n_feeds),
                             headers={"X-Missing-Sources": ",".join(missing)[:8000],
                                      "X-Views": str(len(stmts))})


@router.post("/generated/reporting-views/apply")
async def apply_reporting_views(db: AsyncSession = Depends(get_db),
                                client_factory=Depends(get_build_client_factory)):
    """Run every rv_/rh_ statement on the event connection's server and record them."""
    from app.schema import build, record
    from app.schema.generators import reporting_views
    ch = await _event_client(db, client_factory)
    stmts, missing, n_feeds = await build.reporting_views_all(db, ch)

    def run():
        ch.command(f"CREATE DATABASE IF NOT EXISTS {reporting_views.q(reporting_views.REPORTING_DB)}")
        for s in stmts:
            ch.command(s.sql.rstrip(";"))
    await asyncio.to_thread(run)
    await record.record_quietly(db, await build.event_connection_id(db), [s.id for s in stmts])
    return {"views": len(stmts), "feeds": n_feeds, "missing_sources": missing}


@router.post("/generated/tenant-policies/apply")
async def apply_tenant_policies(db: AsyncSession = Depends(get_db),
                                client_factory=Depends(get_build_client_factory)):
    """A tenant_scope policy on every table with tenant_id in the scoped databases (what
    reporting step 70 `policies --apply` did), recorded for the check."""
    from app.schema import build, record
    from app.schema.generators import tenant_scope
    ch = await _event_client(db, client_factory)
    built = await asyncio.to_thread(tenant_scope.build, ch)
    await record.record_quietly(db, await build.event_connection_id(db), [s.id for s in built])
    return {"policies": len(built), "tables": [f"{s.database}.{s.name.split('@', 1)[1]}" for s in built]}


# ------------------------------------------------------------------ bootstrap (Phase 4)

@router.post("/targets/{target_id}/bootstrap")
async def bootstrap_target(target_id: str, stream: bool = False, force: bool = False,
                           db: AsyncSession = Depends(get_db), client_factory=Depends(get_client_factory),
                           params_factory=Depends(get_params_factory),
                           session_factory=Depends(get_session_factory)):
    """Build the whole design on a target (app/schema/bootstrap.py). For a new, empty
    server; the reference is refused unless `force` (it is the design's source)."""
    from app.schema import bootstrap as bs
    t = await _target(db, target_id)
    if t.is_reference and not force:
        raise HTTPException(409, "this is the reference target; bootstrap is for a new server (force=true to run it anyway)")
    objects = (await db.execute(select(SchemaObject).where(SchemaObject.retired_at.is_(None)))).scalars().all()
    if t.ch_version:
        need = [(o.id, o.min_ch_version) for o in objects if o.min_ch_version
                and changes.version_tuple(o.min_ch_version) > changes.version_tuple(t.ch_version)]
        if need:
            raise HTTPException(422, f"{t.name} runs ClickHouse {t.ch_version}; "
                                     + ", ".join(f"{i} needs {v}" for i, v in need[:5]))

    async def work(say):
        async with session_factory() as s:
            tt = await s.get(SchemaTarget, target_id)
            ch = await client_factory(s, tt)
            # Not _reference(): it swallows why the reference cannot be reached, and
            # bootstrap refuses to run without it, so it says why.
            ref = (await s.execute(select(SchemaTarget).where(SchemaTarget.is_reference.is_(True)))).scalars().first()
            ref_ch, ref_error = None, None
            if ref is None:
                ref_error = "no target is marked as the reference"
            elif ref.id == tt.id:
                ref_ch = ch
            else:
                try:
                    ref_ch = await client_factory(s, ref)
                except Exception as e:  # noqa: BLE001
                    ref_error = f"{ref.name}: {str(e).splitlines()[0][:300]}"
            return await bs.bootstrap(s, tt, ch, await params_factory(s, tt), ref_ch, say, ref_error)
    streamed = _maybe_stream(stream, work)
    if streamed is not None:
        return streamed
    return await work(lambda _: None)


# ------------------------------------------------------------------ catalogue (Phase 4)

class DomainsIn(BaseModel):
    domains: list[dict]
    patterns: list[dict]
    hidden: list[str] = []


class TermIn(BaseModel):
    expansion: str | None = None
    definition: str = ""
    see_also: list[str] = []
    aliases: list[str] = []
    verified: bool = False


class DescriptionsIn(BaseModel):
    description: str | None = None
    grain: str | None = None
    domain: str | None = None
    columns: list[dict] = []


@router.get("/catalog/domains")
async def get_domains(db: AsyncSession = Depends(get_db)):
    """Business domains, the ordered table-name patterns that assign them (first match
    wins) and the hidden patterns. scripts/ai_catalog_bootstrap.py reads this."""
    from app.schema import catalogue
    return await catalogue.domains(db)


@router.put("/catalog/domains")
async def put_domains(body: DomainsIn, db: AsyncSession = Depends(get_db), who: str = Depends(actor)):
    from app.schema import catalogue
    try:
        return await catalogue.replace_domains(db, body.model_dump(), who)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/catalog/glossary")
async def get_glossary(db: AsyncSession = Depends(get_db)):
    from app.schema import catalogue
    return await catalogue.glossary(db)


@router.put("/catalog/glossary/{term}")
async def put_glossary_term(term: str, body: TermIn, db: AsyncSession = Depends(get_db),
                            who: str = Depends(actor)):
    from app.schema import catalogue
    if not term.strip() or len(term) > 60:
        raise HTTPException(422, "a term is 1 to 60 characters")
    return await catalogue.put_term(db, term.strip(), body.model_dump(), who)


@router.delete("/catalog/glossary/{term}", status_code=204)
async def delete_glossary_term(term: str, db: AsyncSession = Depends(get_db)):
    from app.schema import catalogue
    if not await catalogue.delete_term(db, term):
        raise HTTPException(404, "no such term")


@router.get("/catalog/export")
async def export_catalogue(format: str = "json", db: AsyncSession = Depends(get_db)):
    """Objects, columns, descriptions, glossary and domains: JSON for the Beacon planner's
    catalogue step, Markdown for people."""
    from fastapi.responses import PlainTextResponse

    from app.schema import catalogue
    data = await catalogue.export(db, "markdown" if format == "markdown" else "json")
    return PlainTextResponse(data, media_type="text/markdown") if format == "markdown" else data


@router.get("/pipeline")
async def pipeline_overview(db: AsyncSession = Depends(get_db)):
    """The Pipeline page: CSnx source tables and the ct_master, ct_reporting and ct_metric
    objects, each with the best description we have."""
    from app.schema import pipeline
    return await pipeline.overview(db)


@router.put("/objects/{object_id:path}/description")
async def put_description(object_id: str, body: DescriptionsIn, db: AsyncSession = Depends(get_db),
                          client_factory=Depends(get_client_factory)):
    """Write the descriptions to the assistant catalogue (verified), then put them on the
    object as ClickHouse COMMENTs on the reference server, best effort."""
    from app.schema import catalogue, record
    o = await db.get(SchemaObject, object_id)
    if o is None:
        raise HTTPException(404, f"no object {object_id!r} in the registry")
    try:
        desc = await catalogue.put_descriptions(db, o.database, o.name, body.model_dump(exclude_unset=True))
    except LookupError as e:
        raise HTTPException(422, str(e))
    comment = {"applied": 0, "error": None}
    ref, ch = await _reference(db, client_factory)
    if ch is not None:
        try:
            stmts = catalogue.comment_statements(o.database, o.name, o.kind, desc)
            for s in stmts:
                await asyncio.to_thread(ch.command, s)
            comment["applied"] = len(stmts)
            await record.record(db, ref, ch, [o.id])
        except Exception as e:  # noqa: BLE001 -- the catalogue row stands; the COMMENT can follow
            comment["error"] = str(e).splitlines()[0][:300]
    return {**desc, "comment": comment}
