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
    ENVIRONMENTS, SchemaApplyRun, SchemaObject, SchemaObjectState, SchemaTarget,
)
from app.schema import check as schema_check
from app.schema import registry
from app.schema.targets import TargetError, client_for

router = APIRouter(prefix="/schema", tags=["schema"])


def get_client_factory():
    """FastAPI dependency: `async (db, target) -> client`; tests override it with fakes."""
    return client_for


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
                       retired: bool = False, db: AsyncSession = Depends(get_db)):
    """Registered objects, with their status on `target` when given. `status=extra` lists
    the live objects on that target the registry does not know."""
    stmt = select(SchemaObject)
    if not retired:
        stmt = stmt.where(SchemaObject.retired_at.is_(None))
    for col, value in ((SchemaObject.database, database), (SchemaObject.kind, kind),
                       (SchemaObject.layer, layer), (SchemaObject.origin, origin)):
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


def _target_out(t: SchemaTarget, conn: Connection | None = None) -> dict:
    return {"id": t.id, "connection_id": t.connection_id, "name": t.name,
            "connection_name": conn.name if conn else None,
            "host": (conn.params or {}).get("host") if conn else None,
            "environment": t.environment, "is_reference": t.is_reference,
            "ch_version": t.ch_version, "schema_version": t.schema_version,
            "last_check_at": t.last_check_at, "last_check": t.last_check,
            "drift_count": t.drift_count, "bootstrap_status": t.bootstrap_status}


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
    out = [_target_out(t, c) for t, c in rows]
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
    return _target_out(t, await db.get(Connection, t.connection_id))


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
