"""The design of record: which ClickHouse objects should exist, written to schema_objects.

Hand objects come from the files under clickhouse/schema/<database>/<kind>/<name>.sql
(`_server` as the database of server objects), each with a header:

    -- object: ct_reporting.dv_item
    -- kind: view
    -- min_ch_version: 24.4        (optional)

Generated objects come from configuration. Until the generators move into ct-api
(plan Phase 3) they are registered by the naming rules the writers and builders use:
an enabled cdc feed makes `<t>_raw`, `<t>_current`, `v_<t>`, `vh_<t>`, `rv_<t>`, `rh_<t>`
(the history four only with keep_history); a live measure `kv_<id>`, plus `agg_<id>` and
`agg_<id>_mv` when pre-aggregated; an event type `<slug>_raw`, plus `_current` and
`_current_mv` when it keeps a current table; and every table in a tenant-scoped database
a `tenant_scope` row policy. An object whose origin has gone is retired, not deleted.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.ddl import TENANT_POLICY_NAME
from app.metrics.tenant_scope import SCOPED_DATABASES
from app.models.accumulator import Accumulator
from app.models.batch_feed import BatchFeed
from app.models.event_type import EventType
from app.models.schema import KINDS, SchemaObject, object_id
from app.schema import shared_tables

# Every database the schema manager owns. Confirmed on Cloud 19 Oct 2026; `ct` (the old
# pallet snapshot, CLAUDE.md) is on neither server, so it is not here (plan P2).
SCHEMA_DATABASES = ("ct_admin", "ct_master", "ct_reporting", "ct_metric", "ct_events", "ct_plan")
SERVER = "_server"
SERVER_KINDS = {"role", "user", "settings_profile", "quota", "grant"}

LAYER_OF_DATABASE = {"ct_master": "master", "ct_reporting": "reporting", "ct_metric": "metric",
                     "ct_events": "events", "ct_plan": "plan", "ct_admin": "admin", SERVER: "admin"}

# Where the Phase 3 generators will live; recorded now so the column is right from day one.
GENERATORS = {
    "feed": "app.schema.generators.replica",
    "feed_reporting": "app.schema.generators.reporting_views",
    "measure": "app.schema.generators.measure",
    "measure_source": "app.schema.generators.measure_source",
    "measure_support": "app.schema.generators.measure_support",
    "event": "app.schema.generators.events",
    "tenant": "app.schema.generators.tenant_scope",
}
SUPPORT_VIEWS = ("kv__catalog", "kv__status", "kv__thresholds", "kv__metrics")
TENANT_DICTIONARY = "dictionary:ct_admin.tenant_of_user"    # every tenant_scope policy calls it

# Tables a service creates for itself on start (`origin = service`): (database, name,
# where the DDL lives, carries tenant_id). The audit table goes in the query connection's
# database, ct_master today.
SERVICE_TABLES = (
    ("ct_events", "events", "ct_event_store/sinks/clickhouse.py", True),
    ("ct_master", "api_audit_log", "ct_query/audit.py, ct_odata/audit.py", False),
)

# Tables in a tenant-scoped database that carry no tenant_id, so no tenant_scope policy is
# wanted on them. Every other table in those databases has one. The service tables say so
# themselves; the rest are listed here. ct_plan.metric_definitions and metric_sync_log hold
# the metric definitions and the update log behind kv__metrics, neither of which is a
# tenant's data (app/metrics/support_ddl.py); the thresholds table beside them does carry
# tenant_id and is policed, with tenant_id 0 left visible to every reader.
UNTENANTED_TABLES = tuple(
    [(db, name) for db, name, _, tenant in SERVICE_TABLES if not tenant]
    + [("ct_plan", "measure_catalog"), ("ct_plan", "metric_definitions"),
       ("ct_plan", "metric_sync_log")]
)


def schema_root() -> str:
    """The repo's clickhouse/ folder: mounted at /app/clickhouse in the container,
    ../clickhouse from ct_api/ on the host."""
    default = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), "clickhouse")
    return os.getenv("CT_SCHEMA_ROOT", default)


@dataclass
class Wanted:
    """One object the registry says should exist."""
    kind: str
    database: str
    name: str
    origin: str
    origin_ref: str | None = None
    ddl_file: str | None = None
    generator: str | None = None
    min_ch_version: str | None = None
    depends_on: list[str] = field(default_factory=list)
    text: str | None = None              # hand objects: the file

    @property
    def id(self) -> str:
        return object_id(self.kind, self.database, self.name)


# ------------------------------------------------------------------ hand objects

_HEADER = re.compile(r"^--\s*([a-z_]+):\s*(.+?)\s*$")
_QUALIFIED = re.compile(r"\b(" + "|".join(SCHEMA_DATABASES) + r")\.([A-Za-z_]\w*)\b")


def parse_header(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if not line.startswith("--"):
            break
        if m := _HEADER.match(line):
            out[m.group(1)] = m.group(2)
    return out


def statements_of(text: str) -> str:
    """The file without its comment lines (what is sent to ClickHouse)."""
    return "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("--")).strip()


def hand_objects(root: str | None = None) -> list[Wanted]:
    root = root or schema_root()
    base = os.path.join(root, "schema")
    out = []
    if not os.path.isdir(base):
        return out
    for database in sorted(os.listdir(base)):
        dpath = os.path.join(base, database)
        if not os.path.isdir(dpath) or database == "snapshots":
            continue
        for kind in sorted(os.listdir(dpath)):
            if kind not in KINDS:
                continue
            for fname in sorted(os.listdir(os.path.join(dpath, kind))):
                if not fname.endswith(".sql"):
                    continue
                path = os.path.join(dpath, kind, fname)
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                head = parse_header(text)
                out.append(Wanted(
                    kind=kind, database=database, name=fname[:-4], origin="hand",
                    ddl_file=os.path.relpath(path, os.path.dirname(root)).replace(os.sep, "/"),
                    min_ch_version=head.get("min_ch_version"), text=text))
    return out


def _resolve_depends(wanted: list[Wanted]) -> None:
    """depends_on from the qualified names each hand file mentions (dictGet strings too)."""
    by_name: dict[tuple[str, str], str] = {}
    for w in wanted:
        if w.kind != "row_policy":
            by_name.setdefault((w.database, w.name), w.id)
    for w in wanted:
        if not w.text:
            continue
        deps = {by_name[(db, n)] for db, n in _QUALIFIED.findall(statements_of(w.text))
                if (db, n) in by_name and by_name[(db, n)] != w.id}
        deps |= {object_id("database", db, db) for db, _ in _QUALIFIED.findall(statements_of(w.text))}
        if w.kind != "database" and w.database != SERVER:
            deps.add(object_id("database", w.database, w.database))
        deps.discard(w.id)
        w.depends_on = sorted(deps)


# ------------------------------------------------------------------ generated objects

def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def feed_objects(feed: BatchFeed) -> list[Wanted]:
    t, db, ref = feed.target_table, feed.target_schema, feed.id
    gen, rgen = GENERATORS["feed"], GENERATORS["feed_reporting"]
    out = [Wanted("table", db, f"{t}_current", "feed", ref, generator=gen),
           Wanted("view", db, f"v_{t}", "feed", ref, generator=gen,
                  depends_on=[object_id("table", db, f"{t}_current")]),
           Wanted("view", "ct_reporting", f"rv_{t}", "feed", ref, generator=rgen,
                  depends_on=[object_id("view", db, f"v_{t}")])]
    if feed.keep_history:
        out += [Wanted("table", db, f"{t}_raw", "feed", ref, generator=gen),
                Wanted("view", db, f"vh_{t}", "feed", ref, generator=gen,
                       depends_on=[object_id("table", db, f"{t}_raw")]),
                Wanted("view", "ct_reporting", f"rh_{t}", "feed", ref, generator=rgen,
                       depends_on=[object_id("view", db, f"vh_{t}")])]
    return out


def measure_sources(acc: Accumulator) -> list[str]:
    """What a measure reads: its dv_/rv_ view, or its event types' _raw tables."""
    if acc.source_kind == "view" and acc.source_view:
        return [object_id("view", "ct_reporting", acc.source_view)]
    return [object_id("table", "ct_events", f"{_slug(s['event_type'])}_raw")
            for s in (acc.event_sources or []) if s.get("event_type")]


async def _source_plan_views(db: AsyncSession) -> frozenset[str]:
    """Which views the shared source tables cover. Only the *set* is needed here, and that
    depends on the consumer count and the rollout gate, never on the cadence — so this
    works without ClickHouse, unlike builder.source_plan, which also needs the column
    types to settle each measure's refresh interval."""
    from app.metrics import sources                       # local: builder imports schema
    from app.metrics.builder import effective_preaggregate, referenced_measure_ids
    from app.models.app_setting import AppSetting

    setting = await db.get(AppSetting, sources.SOURCE_VIEWS_KEY)
    allowed = sources.parse_enabled(setting.value if setting else None)
    if allowed is not None and not allowed:
        return frozenset()
    referenced = await referenced_measure_ids(db)
    consumers = [
        sources.Consumer(view=a.source_view, measure_id=a.id, refresh_minutes=60,
                         time_column=a.time_column)
        for a in (await db.execute(select(Accumulator))).scalars().all()
        if a.source_kind == "view" and a.source_view and effective_preaggregate(a, referenced)
    ]
    return frozenset(sources.plan(consumers, setting.value if setting else None))


def source_objects(plans) -> list[Wanted]:
    """The shared source tables (app/metrics/sources.py): ct_metric.src_<view> and the
    refreshable view that fills it. Their origin is `measure` because they exist only for
    the measures that read them; origin_ref is the view they materialise."""
    gen, out = GENERATORS["measure_source"], []
    for view in sorted(plans):
        table = object_id("table", "ct_metric", f"src_{view}")
        src = object_id("view", "ct_reporting", view)
        out += [Wanted("table", "ct_metric", f"src_{view}", "measure", view,
                       generator=gen, depends_on=[src]),
                Wanted("materialized_view", "ct_metric", f"src_{view}_mv", "measure", view,
                       generator=gen, min_ch_version="24.8", depends_on=[table, src])]
    return out


def measure_objects(acc: Accumulator, plans=()) -> list[Wanted]:
    gen, sources = GENERATORS["measure"], measure_sources(acc)
    if acc.source_kind == "view" and acc.source_view in plans:
        # It reads the shared table, not the view, and waits for the view that fills it.
        sources = [object_id("table", "ct_metric", f"src_{acc.source_view}"),
                   object_id("materialized_view", "ct_metric", f"src_{acc.source_view}_mv")]
    out = [Wanted("view", "ct_reporting", f"kv_{acc.id}", "measure", acc.id, generator=gen,
                  min_ch_version="24.4", depends_on=list(sources))]
    if acc.built_mode == "preagg":
        agg = object_id("table", "ct_metric", f"agg_{acc.id}")
        out += [Wanted("table", "ct_metric", f"agg_{acc.id}", "measure", acc.id, generator=gen),
                Wanted("materialized_view", "ct_metric", f"agg_{acc.id}_mv", "measure", acc.id,
                       generator=gen, min_ch_version="24.8", depends_on=[agg, *sources])]
        out[0].depends_on = [agg, *sources]
    return out


def event_objects(et: EventType) -> list[Wanted]:
    s, gen = _slug(et.name), GENERATORS["event"]
    out = [Wanted("table", "ct_events", f"{s}_raw", "event", et.id, generator=gen)]
    if et.enable_current_table and et.current_entity_key:      # ct_writer skips an empty key
        cur = object_id("table", "ct_events", f"{s}_current")
        out += [Wanted("table", "ct_events", f"{s}_current", "event", et.id, generator=gen),
                Wanted("materialized_view", "ct_events", f"{s}_current_mv", "event", et.id,
                       generator=gen, depends_on=[cur, object_id("table", "ct_events", f"{s}_raw")])]
    return out


# kv__status reads kv__catalog; kv__thresholds and kv__metrics read the ct_plan tables
# ct-api fills (app/metrics/support_ddl.py), so a bootstrap must create those tables first
# or CREATE VIEW fails on a missing table.
_SUPPORT_VIEW_DEPENDS = {
    "kv__catalog": [object_id("table", "ct_plan", "measure_catalog"),
                    object_id("table", "ct_plan", "metric_sync_log")],
    "kv__status": [object_id("view", "ct_reporting", "kv__catalog")],
    "kv__thresholds": [object_id("table", "ct_plan", "metric_thresholds"),
                       object_id("table", "ct_plan", "metric_sync_log")],
    "kv__metrics": [object_id("table", "ct_plan", "metric_definitions"),
                    object_id("table", "ct_plan", "metric_sync_log")],
}


def service_objects() -> list[Wanted]:
    return [Wanted("table", db, name, "service", where) for db, name, where, _ in SERVICE_TABLES]


_UNTENANTED = set(UNTENANTED_TABLES)


def tenant_policies(wanted: list[Wanted]) -> list[Wanted]:
    """A tenant_scope policy on every table in a tenant-scoped database (all of them carry
    tenant_id, except the service tables that say otherwise)."""
    return [Wanted("row_policy", w.database, f"{TENANT_POLICY_NAME}@{w.name}", "tenant",
                   f"{w.database}.{w.name}", generator=GENERATORS["tenant"],
                   depends_on=[w.id, TENANT_DICTIONARY])
            for w in wanted if w.kind == "table" and w.database in SCOPED_DATABASES
            and (w.database, w.name) not in _UNTENANTED]


async def generated_objects(db: AsyncSession) -> list[Wanted]:
    out: list[Wanted] = []
    feeds = (await db.execute(select(BatchFeed).where(
        BatchFeed.load_mode == "cdc", BatchFeed.enabled.is_(True)))).scalars().all()
    # Several feeds may write one table (shared_tables.py). wanted_objects keeps the first
    # origin for each object id, so list the oldest feed first: the table's objects then
    # always belong to it, rather than to whichever feed the query returned first.
    for f in sorted(feeds, key=shared_tables.owner_order):
        out += feed_objects(f)
    measures = (await db.execute(select(Accumulator).where(
        Accumulator.build_status == "live"))).scalars().all()
    plans = await _source_plan_views(db)
    out += source_objects(plans)
    for a in measures:
        out += measure_objects(a, plans)
    out += [Wanted("view", "ct_reporting", v, "measure", None, generator=GENERATORS["measure_support"],
                   min_ch_version="24.4", depends_on=_SUPPORT_VIEW_DEPENDS.get(v, []))
            for v in SUPPORT_VIEWS]
    for et in (await db.execute(select(EventType))).scalars().all():
        out += event_objects(et)
    return out + service_objects()


# ------------------------------------------------------------------ sync

def _layer(database: str) -> str:
    return LAYER_OF_DATABASE.get(database, "admin")


async def wanted_objects(db: AsyncSession, root: str | None = None) -> list[Wanted]:
    hand = hand_objects(root)
    generated = await generated_objects(db)
    every = hand + generated
    _resolve_depends(every)
    every += tenant_policies(every)
    # Two origins naming one object is a configuration error worth seeing, not a crash.
    seen: dict[str, Wanted] = {}
    for w in every:
        seen.setdefault(w.id, w)
    return list(seen.values())


async def sync(db: AsyncSession, root: str | None = None) -> dict:
    """Write schema_objects from the files and the configuration. Returns counts."""
    wanted = {w.id: w for w in await wanted_objects(db, root)}
    now = datetime.now(timezone.utc)
    rows = {r.id: r for r in (await db.execute(select(SchemaObject))).scalars().all()}
    added = updated = retired = 0
    for oid, w in wanted.items():
        row = rows.get(oid)
        if row is None:
            row = SchemaObject(id=oid)
            db.add(row)
            added += 1
        elif row.retired_at is not None:
            updated += 1
        row.database, row.name, row.kind = w.database, w.name, w.kind
        row.layer, row.origin, row.origin_ref = _layer(w.database), w.origin, w.origin_ref
        row.ddl_file, row.generator = w.ddl_file, w.generator
        row.min_ch_version, row.depends_on = w.min_ch_version, w.depends_on
        row.retired_at = None
    for oid, row in rows.items():
        if oid not in wanted and row.retired_at is None:
            row.retired_at = now
            retired += 1
    await db.commit()
    return {"objects": len(wanted), "added": added, "retired": retired, "revived": updated}


def read_hand_file(ddl_file: str, root: str | None = None) -> str | None:
    root = root or schema_root()
    path = os.path.join(os.path.dirname(root), ddl_file)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return fh.read()
