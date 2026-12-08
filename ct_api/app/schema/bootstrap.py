"""Bootstrap: build an empty ClickHouse server into the design (spec, "Targets and
bootstrap"; plan Task 4.1). Every step can run again; the button can be pressed twice.

    1  databases                 hand files
    2  server objects            roles, settings profiles, users (password from the env var
                                 the file names, else a random one, reported), quotas, grants
    3  objects                   every other registered object in dependency order, hand
                                 and generated together (a dv_ view reads a generated v_,
                                 a dictionary reads a v_, a policy calls a hand dictionary):
                                   hand          its file
                                   feed          the replica generator; rv_/rh_ from the
                                                 columns the new server's v_/vh_ now have
                                   event         the events generator
                                   tenant        build_tenant_policy_ddl
                                   kv__*         the catalogue builders, from ct_config
                                   kv_, agg_, service tables
                                                 the reference server's DDL, made portable
                                                 (the measure builder only reaches the
                                                 designated server)
    4  tenant readers            ct_admin.tenant_users from the reader registry
    5  migrations                Houseplant init, the baseline, then every migration whose
                                 change is applied somewhere (a rolled-back one is not)
    6  record                    every object's hash as expected on this target
    7  smoke tests               app/schema/smoke.py

Data is not part of it: seeding stays Seed Now per feed, or rebuild_replica_tables.py.
The catalogue is not either (D6: per estate, kept on the reference).
"""
from __future__ import annotations

import asyncio
import os
import secrets
import string
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.metrics import catalog
from app.metrics.ddl import build_tenant_policy_ddl
from app.models.accumulator import Accumulator
from app.models.batch_feed import BatchFeed
from app.models.event_type import EventType
from app.models.metric import Metric
from app.models.schema import SchemaApplyRun, SchemaChange, SchemaObject, SchemaTarget
from app.schema import houseplant, migration_file, record, registry, smoke
from app.schema.generators import events as ev_gen
from app.schema.generators import replica, reporting_views
from app.schema.introspect import TABLES_SQL
from app.schema.registry import SERVER, SERVER_KINDS, parse_header
from app.schema.snapshot import idempotent, ordered_objects, portable
from app.schema.sqltext import scan, strip_comments

BUILDER_USER = "ct_metric_builder"     # definer of every kv_ / kv__ view (app/metrics)
STEPS = ("reference", "databases", "server", "objects", "tenant_readers", "migrations", "record", "smoke")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _file_statements(text: str) -> list[str]:
    return scan(strip_comments(registry.statements_of(text))).statements


def random_password() -> str:
    """A password ClickHouse Cloud accepts: its policy wants an upper- and a lower-case
    letter, a digit and a special character, and token_urlsafe only sometimes has a `-`
    or `_` (a bootstrap of Cloud Dev was refused for test_analyst, 6 Nov 2026)."""
    return (secrets.token_urlsafe(24) + secrets.choice(string.ascii_uppercase)
            + secrets.choice(string.ascii_lowercase) + secrets.choice(string.digits)
            + secrets.choice("!#%*+-_"))


def user_statements(text: str) -> tuple[list[str], str | None]:
    """A user file's statements with its password put in, and a note when the env var it
    names is not set (a random password is used; set the real one with ALTER USER).

    With the env var set, the user is also brought to the design if it already exists:
    users outlive a DROP DATABASE, so a server rebuilt in place kept a ct_ai created with
    plaintext_password by an old script (20 Oct 2026). Without it, an existing user's
    password is left alone -- a random one would lock out whoever uses it."""
    env = parse_header(text).get("password_env", "")
    value = os.getenv(env, "") if env else ""
    note = None
    known = bool(value)
    if not value:
        value = random_password()
        note = f"{env or 'no password_env'} is not set: created with a random password"
    password = value.replace("'", "\\'")
    stmts = [s.replace("{password}", password) for s in _file_statements(text)]
    if known:
        name = parse_header(text).get("object", "")
        if name:
            stmts.append(f"ALTER USER `{name}` IDENTIFIED WITH sha256_password BY '{password}'")
    return stmts, note


class Bootstrap:
    def __init__(self, db: AsyncSession, target: SchemaTarget, ch, params: dict, ref,
                 say: Callable[[str], None] = lambda _: None, ref_error: str | None = None):
        self.db, self.target, self.ch, self.params, self.ref, self.say = db, target, ch, params, ref, say
        self.ref_error = ref_error
        self.status: dict[str, dict] = {}
        self.errors: list[str] = []
        self.notes: list[str] = []
        self.built: list[str] = []

    # ------------------------------------------------------------------ helpers

    def _run(self, oid: str, statements: list[str]) -> bool:
        for sql in statements:
            try:
                self.ch.command(sql)
            except Exception as e:  # noqa: BLE001 -- report it and carry on
                self.errors.append(f"{oid}: {str(e).splitlines()[0][:300]}")
                return False
        self.built.append(oid)
        return True

    def _step(self, name: str, ok: bool, detail: str) -> None:
        self.status[name] = {"ok": ok, "detail": detail, "at": _now().isoformat()}
        self.say(f"{'ok ' if ok else 'ERR'} {name}: {detail}")

    async def _sources(self):
        feeds = (await self.db.execute(select(BatchFeed).options(selectinload(BatchFeed.columns)))).scalars().all()
        events = (await self.db.execute(select(EventType).options(selectinload(EventType.fields)))).scalars().all()
        measures = (await self.db.execute(select(Accumulator))).scalars().all()
        metrics = (await self.db.execute(select(Metric))).scalars().all()
        return ({f.id: f for f in feeds}, {e.id: e for e in events}, list(measures), list(metrics))

    async def _reference_tables(self) -> dict[str, str] | None:
        """The reference server's table DDL, which the kv_, agg_ and service tables are
        copied from, or None (the step says why). Without it those objects would be
        skipped as 'without DDL' and the rest built anyway -- a bootstrap of Cloud Dev
        did that on 6 Nov 2026 when the reference connection's password had changed --
        so nothing is built until the reference can be read."""
        if self.ref is None:
            self._step("reference", False, "cannot reach the reference server"
                       + (f" ({self.ref_error})" if self.ref_error else "")
                       + ": the kv_, agg_ and service tables are copied from it; nothing was built")
            return None
        try:
            rows = await asyncio.to_thread(self.ref.query, TABLES_SQL)
        except Exception as e:  # noqa: BLE001
            self._step("reference", False, f"cannot read the reference server ({str(e).splitlines()[0][:300]}): "
                                           "the kv_, agg_ and service tables are copied from it; nothing was built")
            return None
        live = {f"{d}.{n}": ddl for d, n, _e, ddl in rows}
        self._step("reference", True, f"{len(live)} tables and views read")
        return live

    def _generated_sql(self, o: SchemaObject, feeds, events, measures, metrics, ref_live) -> list[str] | None:
        q = f"{o.database}.{o.name}"
        if o.origin == "feed":
            feed = feeds.get(o.origin_ref or "")
            if feed is None:
                return None
            f = replica.feed_from_row(feed)
            if o.database == reporting_views.REPORTING_DB:
                stmts, _ = reporting_views.statements(self.ch, f)
            else:
                stmts = replica.statements(f)
            return [s.sql.rstrip(";") for s in stmts if s.id == o.id] or None
        if o.origin == "event":
            et = events.get(o.origin_ref or "")
            return [s.sql for s in ev_gen.statements(et) if s.id == o.id] or None if et else None
        if o.origin == "tenant":
            return [build_tenant_policy_ddl(o.origin_ref)] if o.origin_ref else None
        if o.origin == "measure" and o.origin_ref is None:            # kv__ support views
            build = {"kv__catalog": lambda: catalog.build_catalog_sql(measures),
                     "kv__status": catalog.build_status_sql,
                     "kv__thresholds": lambda: catalog.build_thresholds_sql(metrics),
                     "kv__metrics": lambda: catalog.build_metrics_sql(metrics, measures)}.get(o.name)
            # The measure builder writes these as ct_metric_builder, so CURRENT_USER is that
            # user on every other server; bootstrap runs as the target's own user, so it names
            # the definer outright (a bootstrapped container had `ct`, 20 Oct 2026).
            return [build().replace("DEFINER = CURRENT_USER", f"DEFINER = {BUILDER_USER}", 1)] if build else None
        if q in ref_live:                                             # kv_, agg_, agg_mv, service
            return [idempotent(portable(ref_live[q]))]
        return None

    # ------------------------------------------------------------------ steps

    async def run(self) -> dict:
        await registry.sync(self.db)
        objects = (await self.db.execute(select(SchemaObject).where(SchemaObject.retired_at.is_(None)))).scalars().all()
        ordered = ordered_objects(list(objects))
        ref_live = await self._reference_tables()
        if ref_live is None:
            return {"ok": False, "steps": self.status, "errors": [self.status["reference"]["detail"]],
                    "notes": [], "smoke": []}
        feeds, events, measures, metrics = await self._sources()

        # 1 and 2: databases and server objects (ordered_objects puts them first).
        db_ok = True
        server_ok = True
        rest = []
        for o in ordered:
            if o.kind == "database":
                text = registry.read_hand_file(o.ddl_file) if o.ddl_file else None
                db_ok &= await asyncio.to_thread(self._run, o.id, _file_statements(text) if text
                                                 else [f"CREATE DATABASE IF NOT EXISTS {o.name}"])
            elif o.kind in SERVER_KINDS:
                text = registry.read_hand_file(o.ddl_file) if o.ddl_file else None
                if not text:
                    continue
                if o.kind == "user":
                    stmts, note = user_statements(text)
                    if note:
                        self.notes.append(f"{o.name}: {note}")
                else:
                    stmts = _file_statements(text)
                server_ok &= await asyncio.to_thread(self._run, o.id, stmts)
            else:
                rest.append(o)
        self._step("databases", db_ok, f"{sum(1 for o in ordered if o.kind == 'database')} databases")
        self._step("server", server_ok, f"roles, profiles, users, quotas, grants"
                   + (f"; {'; '.join(self.notes)}" if self.notes else ""))

        # 3: everything else, in dependency order.
        failed_before = len(self.errors)
        skipped = []
        for o in rest:
            if o.origin == "hand":
                text = registry.read_hand_file(o.ddl_file) if o.ddl_file else None
                stmts = _file_statements(text) if text else None
            else:
                stmts = await asyncio.to_thread(self._generated_sql, o, feeds, events, measures, metrics, ref_live)
            if not stmts:
                skipped.append(o.id)
                continue
            await asyncio.to_thread(self._run, o.id, stmts)
        # Dictionaries load lazily; load them now so the smoke test sees them work. One at a
        # time: SYSTEM RELOAD DICTIONARIES only reloads those that have loaded once before.
        def load_dictionaries():
            for database, name in self.ch.query(
                    "SELECT database, name FROM system.dictionaries WHERE status != 'LOADED'"):
                try:
                    self.ch.command(f"SYSTEM RELOAD DICTIONARY `{database}`.`{name}`")
                except Exception as e:  # noqa: BLE001
                    self.errors.append(f"dictionary:{database}.{name} did not load: {str(e).splitlines()[0][:300]}")
        await asyncio.to_thread(load_dictionaries)
        n_failed = len(self.errors) - failed_before
        self._step("objects", n_failed == 0,
                   f"{len(rest) - len(skipped) - n_failed} built, {n_failed} failed, {len(skipped)} without DDL"
                   + (f" ({', '.join(skipped[:8])})" if skipped else ""))

        # 3b: one metric-support update, so kv__catalog, kv__thresholds and kv__metrics
        # have rows. The ct_plan tables were just built from their files; an empty
        # metric_sync_log makes all three return nothing, which the smoke test would
        # report as a failure.
        try:
            from app.metrics.catalog import catalog_rows, metric_rows, threshold_rows
            from app.metrics.support_sync import push as push_support
            result = await asyncio.to_thread(
                push_support, self.ch, threshold_rows(metrics), metric_rows(metrics, measures),
                catalog_rows(measures), ensure_tables=False)
            self._step("metric_sync", not result["error"],
                       result["error"] or f"{result['catalog_rows']} measure, "
                                          f"{result['threshold_rows']} threshold and "
                                          f"{result['metric_rows']} metric row(s) written")
        except Exception as e:  # noqa: BLE001
            self._step("metric_sync", False, str(e).splitlines()[0][:300])

        # 4: the tenant reader mapping the policies read.
        try:
            from app.tenant_sync import _write, wanted_mapping
            wanted = await wanted_mapping(self.db)
            await asyncio.to_thread(_write, self.ch.raw, wanted)
            self._step("tenant_readers", True, f"{len(wanted)} reader(s) mapped")
        except Exception as e:  # noqa: BLE001
            self._step("tenant_readers", False, str(e).splitlines()[0][:300])

        # 5: the ledger, the baseline, and the migrations applied elsewhere.
        await self._migrations()

        # 6: what is there now is what this target is expected to have.
        try:
            n = await record.record(self.db, self.target, self.ch, self.built)
            self._step("record", True, f"{n} object hashes recorded")
        except Exception as e:  # noqa: BLE001
            self._step("record", False, str(e).splitlines()[0][:300])

        # 7: the checks.
        results = await asyncio.to_thread(smoke.run_all, self.ch, measures)
        failing = [r for r in results if not r["ok"]]
        self._step("smoke", not failing, f"{len(results) - len(failing)} of {len(results)} passed"
                   + (f"; failing: {', '.join(r['name'] for r in failing[:6])}" if failing else ""))
        return {"ok": all(s["ok"] for s in self.status.values()), "steps": self.status,
                "errors": self.errors[:200], "notes": self.notes, "smoke": results}

    async def _migrations(self) -> None:
        try:
            out = await houseplant.init(self.ch, self.params, self.target.environment, self.say)
            if not out.ok:
                self._step("migrations", False, out.error or "houseplant init failed")
                return
            applied_somewhere = {c.migration_version for c in (await self.db.execute(select(SchemaChange))).scalars()
                                 if c.migration_version and c.status == "applied"}
            done, failed = [], []
            for version in migration_file.list_files():
                if version == houseplant.BASELINE_VERSION or version not in applied_somewhere:
                    continue
                if version in houseplant.active_versions(out.ledger):
                    continue
                r = await houseplant.apply_up(self.ch, self.params, self.target.environment, version, self.say)
                (done if r.ok else failed).append(version)
                out = r if r.ledger is not None else out
            rows = houseplant.ledger(self.ch)
            self.target.ledger = [[v, a] for v, a in rows or []]
            active = houseplant.active_versions(rows)
            self.target.schema_version = active[-1] if active else None
            self._step("migrations", not failed, f"ledger ready, {len(done)} applied"
                       + (f", failed: {', '.join(failed)}" if failed else ""))
        except Exception as e:  # noqa: BLE001
            self._step("migrations", False, str(e).splitlines()[0][:300])


async def bootstrap(db: AsyncSession, target: SchemaTarget, ch, params: dict, ref,
                    say: Callable[[str], None] = lambda _: None, ref_error: str | None = None) -> dict:
    started = _now()
    b = Bootstrap(db, target, ch, params, ref, say, ref_error)
    result = await b.run()
    target.bootstrap_status = {"ok": result["ok"], "steps": result["steps"], "at": _now().isoformat(),
                               "notes": result["notes"], "errors": result["errors"][:50],
                               "smoke": result["smoke"]}
    db.add(SchemaApplyRun(target_id=target.id, kind="bootstrap", started_at=started, finished_at=_now(),
                          ok=result["ok"], output="\n".join(f"{k}: {v['detail']}" for k, v in result["steps"].items()),
                          error="\n".join(result["errors"][:50]) or None))
    await db.commit()
    return result
