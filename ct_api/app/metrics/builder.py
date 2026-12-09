"""Build a measure's ClickHouse objects: validate, probe, create, record the result.

Two ClickHouse connections are used, on purpose:
  * `ch_query` (app.clickhouse, user `ct`) reads the catalogue (system.columns).
  * `builder` (app.metrics.ch_builder, user `ct_metric_builder`) runs every probe and DDL
    statement, so it is the definer of the objects and a probe proves the definer can
    read the source.

Failure rules (plan Task 4):
  * A definition that cannot be valid (unknown column, text summed, bad filter) is a
    DefinitionError. On save that is a 422 and nothing is stored.
  * Anything ClickHouse rejects at build time, including being unreachable, is stored on
    the row as build_status = 'error' with the message. What is already deployed is left
    alone, so a broken edit never takes a working measure off the air.

Shared source tables (spec 2026-12-09). Where several pre-aggregated measures read one
ct_reporting view, that view is materialised once into ct_metric.src_<view> and the
measures read the table, ordered behind its refresh by DEPENDS ON. `ensure_sources` builds
and drops those tables; which views they are is `source_plan`, derived from the measures
and gated by the `measure_source_views` setting (app/metrics/sources.py). Sources are
always built before the measures that name them.

Pre-aggregation switch (plan Task 4, step 4). When a pre-aggregated measure has to be
(re)built, kv_<id> is first pointed at the plain SELECT, which is always correct, then the
table and refreshable view are recreated and refreshed, and only on success is kv_<id>
pointed at the table. Consumers never see an error or an empty measure mid-rebuild. Each
refreshable view carries a hash of its SQL in its COMMENT, so an unchanged measure is not
rebuilt and does not lose its data.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import ddl, sources
from app.metrics.ddl import MeasureDdlError, MeasureSpec
from app.metrics.definition import normalise_breakdowns
from app.models.app_setting import AppSetting
from app.metrics.formula import FormulaError, referenced_accumulator_ids
from app.metrics.predicate import PredicateError, validate as validate_predicate
from app.metrics.tz import ZoneError, tenant_tz
from app.tenancy import enabled_tenant_zones
from app.models.accumulator import Accumulator
from app.models.event_type import EventType
from app.models.metric import Metric

log = logging.getLogger("ct_api.metrics.builder")

SOURCES_TTL_S = 60.0


class DefinitionError(ValueError):
    """The measure definition cannot be valid. A 422 on save."""


# ------------------------------------------------------------------ catalogue

async def _rows(ch_query, sql: str, params: dict) -> list[tuple]:
    return await asyncio.to_thread(ch_query, sql, params)


async def source_columns(ch_query, acc) -> dict[str, dict[str, str]]:
    """{source table or view: {column: type}} for the sources the measure reads.
    A source that does not exist is simply absent; ddl.build_select reports it."""
    if acc.source_kind == "view":
        db, tables = ddl.REPORTING_DB, [acc.source_view or ""]
    else:
        db = ddl.EVENTS_DB
        tables = [f"{ddl.slug(s['event_type'])}_raw" for s in (acc.event_sources or [])]
    rows = await _rows(
        ch_query,
        "SELECT table, name, type FROM system.columns "
        "WHERE database = {db:String} AND has({t:Array(String)}, table) ORDER BY table, position",
        {"db": db, "t": tables})
    out: dict[str, dict[str, str]] = {}
    for table, name, ch_type in rows:
        out.setdefault(table, {})[name] = ch_type
    return out


@dataclass
class _SourceCache:
    at: float = 0.0
    value: list = field(default_factory=list)


_sources_cache = _SourceCache()


async def list_sources(db: AsyncSession, ch_query, *, fresh: bool = False) -> list[dict]:
    """Everything a measure can read: dv_ then rv_ views, then event types. Never kv_."""
    if not fresh and _sources_cache.value and time.monotonic() - _sources_cache.at < SOURCES_TTL_S:
        return _sources_cache.value
    rows = await _rows(
        ch_query,
        "SELECT database, table, name, type FROM system.columns "
        "WHERE (database = {rdb:String} AND (startsWith(table, 'dv_') OR startsWith(table, 'rv_'))) "
        "   OR (database = {edb:String} AND endsWith(table, '_raw')) "
        "ORDER BY database, table, position",
        {"rdb": ddl.REPORTING_DB, "edb": ddl.EVENTS_DB})
    tables: dict[tuple[str, str], list[dict]] = {}
    for database, table, name, ch_type in rows:
        tables.setdefault((database, table), []).append({
            "name": name, "type": ch_type,
            "numeric": ddl.is_numeric(ch_type), "temporal": ddl.is_temporal(ch_type)})

    event_names = {f"{ddl.slug(et.name)}_raw": et.name
                   for et in (await db.execute(select(EventType))).scalars()}
    views, events = [], []
    for (database, table), cols in tables.items():
        if database == ddl.REPORTING_DB:
            views.append({"kind": "view", "name": table, "label": table, "columns": cols})
        elif table in event_names:
            events.append({"kind": "event", "name": event_names[table], "label": event_names[table],
                           "table": table, "columns": cols})
    views.sort(key=lambda s: (not s["name"].startswith("dv_"), s["name"]))
    events.sort(key=lambda s: s["name"])
    _sources_cache.value, _sources_cache.at = views + events, time.monotonic()
    return _sources_cache.value


# ------------------------------------------------------------------ rules

async def referenced_measure_ids(db: AsyncSession) -> set[str]:
    """Every measure id some metric's formula uses. Cards and the DAX export only ever
    read measures through metrics, so this is the set to pre-aggregate (D4)."""
    ids: set[str] = set()
    for formula in (await db.execute(select(Metric.formula))).scalars():
        try:
            ids |= referenced_accumulator_ids(formula)
        except FormulaError:
            continue
    return ids


async def metrics_using(db: AsyncSession, acc_id: str) -> list[str]:
    out = []
    for mid, formula in (await db.execute(select(Metric.id, Metric.formula))).all():
        try:
            if acc_id in referenced_accumulator_ids(formula):
                out.append(mid)
        except FormulaError:
            continue
    return sorted(out)


def effective_preaggregate(acc, referenced: set[str]) -> bool:
    return acc.preaggregate if acc.preaggregate is not None else acc.id in referenced


def effective_refresh_minutes(acc, time_type: str | None = None) -> int:
    """The measure's own setting, else 60 for a daily measure and 2 for anything finer.
    A Date time column always makes the measure daily (ddl.effective_detail_level)."""
    if acc.refresh_minutes:
        return int(acc.refresh_minutes)
    daily = acc.detail_level == "1d" or bool(time_type and ddl.is_date(time_type))
    return 60 if daily else 2


async def source_plan(db: AsyncSession, ch_query) -> dict[str, sources.SourcePlan]:
    """Which ct_reporting views are materialised into ct_metric.src_<view> right now.

    Derived from the measures — a view's consumers and its cadence are never keyed in —
    and then held back by the `measure_source_views` setting, which is empty until a view
    has been timed on the server (app/metrics/sources.py).
    """
    setting = await db.get(AppSetting, sources.SOURCE_VIEWS_KEY)
    allowed = sources.parse_enabled(setting.value if setting else None)
    if allowed is not None and not allowed:
        return {}                                   # the default: nothing is materialised
    referenced = await referenced_measure_ids(db)
    types = {s["name"]: {c["name"]: c["type"] for c in s["columns"]}
             for s in await list_sources(db, ch_query) if s["kind"] == "view"}
    consumers = [
        sources.Consumer(
            view=acc.source_view, measure_id=acc.id, time_column=acc.time_column,
            refresh_minutes=effective_refresh_minutes(
                acc, types.get(acc.source_view, {}).get(acc.time_column)))
        for acc in (await db.execute(select(Accumulator))).scalars().all()
        if acc.source_kind == "view" and acc.source_view
        and effective_preaggregate(acc, referenced)
    ]
    return sources.plan(consumers, setting.value if setting else None)


def _deployed_source_views(builder) -> set[str]:
    """Views already materialised on the server, by view name."""
    rows = builder.query(
        "SELECT name FROM system.tables WHERE database = {db:String} "
        "AND startsWith(name, 'src_') AND endsWith(name, '_mv')", {"db": ddl.METRIC_DB})
    return {r[0][len("src_"):-len("_mv")] for r in rows}


def _deploy_source(builder, plan: sources.SourcePlan) -> None:
    """Build one shared source table, or leave it alone when its DDL has not changed."""
    probe = builder.query(f"DESCRIBE (SELECT * FROM {ddl.REPORTING_DB}.{plan.view})")
    table_ddl, mv_ddl = ddl.build_source_ddl(
        plan.view, [(r[0], r[1]) for r in probe],
        refresh_minutes=plan.cadence_minutes, time_column=plan.time_column)
    digest = _ddl_hash([table_ddl, mv_ddl])
    if _deployed_mv_comment(builder, f"src_{plan.view}_mv") == digest:
        return
    for stmt in ddl.build_drop_source_ddl(plan.view):
        builder.command(stmt)
    builder.command(table_ddl)
    # The table carries tenant_id, so it needs the policy every other tenant-scoped table
    # has. A failure here is a build failure: the table is never left readable unscoped.
    builder.command(ddl.build_tenant_policy_ddl(ddl.source_table_name(plan.view)))
    builder.command(_with_comment(mv_ddl, digest))
    problem = builder.refresh_and_wait(ddl.source_mv_name(plan.view))
    if problem:
        for stmt in ddl.build_drop_source_ddl(plan.view):
            builder.command(stmt)
        raise _PreaggFailed(problem)


async def ensure_sources(db: AsyncSession, builder, ch_query) -> dict:
    """Build the shared source tables the plan wants and drop the ones it no longer does.

    Always run before the measures themselves: a measure's refreshable view DEPENDS ON its
    source's, and a dependency that is missing leaves the measure in MissingDependencies,
    never refreshing. A source that fails to build is reported and its measures simply go
    on reading the view, because `plan` is re-read per measure from what is deployed.
    """
    plans = await source_plan(db, ch_query)
    built, errors = [], {}
    for view, plan in sorted(plans.items()):
        try:
            await asyncio.to_thread(_deploy_source, builder, plan)
            built.append(view)
        except Exception as e:  # noqa: BLE001 -- one bad source must not stop the rest
            log.warning("shared source %s failed to build: %s", view, e)
            errors[view] = str(e)
    deployed = await asyncio.to_thread(_deployed_source_views, builder)
    dropped = []
    for view in sorted(deployed - set(plans)):
        for stmt in ddl.build_drop_source_ddl(view):
            await asyncio.to_thread(builder.command, stmt)
        dropped.append(view)
    # `built` is every source now known to be right, whether it was rebuilt or left alone
    # because its DDL had not changed; both are what the schema check should expect.
    await _record_sources_for_schema_check(db, built)
    return {"built": built, "dropped": dropped, "errors": errors}


def time_type_of(acc, columns: dict[str, dict[str, str]]) -> str | None:
    if acc.source_kind == "event":
        return "DateTime64(3)"
    return columns.get(acc.source_view or "", {}).get(acc.time_column)


def _filter_fields(acc, columns: dict[str, dict[str, str]]) -> set[str]:
    """Names a filter may use: the view's columns, or the columns every event table shares."""
    sets = [set(cols) for cols in columns.values()]
    return set.intersection(*sets) if sets else set()


async def make_spec(db: AsyncSession, acc, columns, referenced: set[str],
                    plans: dict[str, sources.SourcePlan] | None = None) -> MeasureSpec:
    try:
        tz = await tenant_tz(db)
        zones = await enabled_tenant_zones(db)
    except ZoneError as e:
        raise DefinitionError(str(e)) from e
    preaggregate = effective_preaggregate(acc, referenced)
    try:
        return ddl.spec_from_accumulator(
            acc, tz=tz, tenant_zones=zones,
            preaggregate=preaggregate,
            refresh_minutes=effective_refresh_minutes(acc, time_type_of(acc, columns)),
            # Only a pre-aggregated measure refreshes on a schedule, so only it can be
            # ordered behind a shared source.
            read_from_source_table=preaggregate and acc.source_view in (plans or {}))
    except (MeasureDdlError, PredicateError) as e:
        raise DefinitionError(str(e)) from e


async def validate_definition(db: AsyncSession, ch_query, acc, referenced: set[str] | None = None,
                              plans: dict[str, sources.SourcePlan] | None = None):
    """Raise DefinitionError if the measure can never build. Returns (spec, columns).
    ClickHouse being unreachable is not a definition error and propagates as is."""
    columns = await source_columns(ch_query, acc)
    if acc.filter and acc.filter.strip():
        try:
            validate_predicate(acc.filter, _filter_fields(acc, columns))
        except PredicateError as e:
            raise DefinitionError(f"Invalid filter: {e}") from e
    spec = await make_spec(db, acc, columns, referenced if referenced is not None else set(), plans)
    try:
        ddl.build_select(spec, columns)
    except MeasureDdlError as e:
        raise DefinitionError(str(e)) from e
    return spec, columns


# ------------------------------------------------------------------ build

def _ddl_hash(statements: list[str]) -> str:
    return hashlib.sha256("\n;\n".join(statements).encode()).hexdigest()[:16]


def _with_comment(mv_ddl: str, digest: str) -> str:
    return f"{mv_ddl}\nCOMMENT 'ddl:{digest}'"


def _deployed_mv_comment(builder, name: str, metric_db: str = ddl.METRIC_DB) -> str | None:
    """The ddl: hash in a refreshable view's COMMENT, '' if it has none, None if it is
    not there at all."""
    rows = builder.query(
        "SELECT comment FROM system.tables WHERE database = {db:String} AND name = {n:String}",
        {"db": metric_db, "n": name})
    if not rows:
        return None
    comment = rows[0][0] or ""
    return comment[4:] if comment.startswith("ddl:") else ""


def _deployed_mv_hash(builder, spec: MeasureSpec) -> str | None:
    return _deployed_mv_comment(builder, f"agg_{spec.id}_mv", spec.metric_db)


def _set_error(acc: Accumulator, message: str) -> None:
    acc.build_status = "error"
    acc.build_error = message[:2000]


def _deploy(builder, spec: MeasureSpec, columns, acc: Accumulator) -> None:
    """Run the build. Raises on any ClickHouse error; the caller records it."""
    out_cols = [(r[0], r[1]) for r in builder.query(ddl.build_probe_sql(spec, columns))]

    if not spec.preaggregate:
        builder.command(ddl.build_view_ddl(spec, columns))
        if acc.built_mode == "preagg" or _deployed_mv_hash(builder, spec) is not None:
            for stmt in ddl.build_drop_preagg_ddl(spec):
                builder.command(stmt)
        acc.built_mode = "view"
        return

    table_ddl, mv_ddl, kv_ddl = ddl.build_preagg_ddl(spec, columns, out_cols)
    digest = _ddl_hash([table_ddl, mv_ddl])
    if _deployed_mv_hash(builder, spec) == digest:
        builder.command(kv_ddl)               # already built and filling: just make sure kv_ reads it
        acc.built_mode = "preagg"
        return

    # Serve the plain SELECT while the table is rebuilt.
    builder.command(ddl.build_view_ddl(spec, columns))
    for stmt in ddl.build_drop_preagg_ddl(spec):
        builder.command(stmt)
    builder.command(table_ddl)
    # Readers of the kv_ view see only their tenant (tenancy phase 4). A failure here is
    # a build error, so a pre-aggregated measure is never served without its policy.
    builder.command(ddl.build_tenant_policy_ddl(ddl.agg_table(spec)))
    builder.command(_with_comment(mv_ddl, digest))
    problem = builder.refresh_and_wait(ddl.agg_mv(spec))
    if problem:
        for stmt in ddl.build_drop_preagg_ddl(spec):
            builder.command(stmt)
        acc.built_mode = "view"
        raise _PreaggFailed(problem)
    builder.command(kv_ddl)
    acc.built_mode = "preagg"


class _PreaggFailed(Exception):
    pass


async def build_measure(db: AsyncSession, acc: Accumulator, builder, ch_query,
                        referenced: set[str] | None = None, *, regenerate: bool = True,
                        plans: dict[str, sources.SourcePlan] | None = None) -> Accumulator:
    """Build or rebuild one measure and record the outcome on the row (committed).
    Then refresh the kv__ support views, unless the caller will do it once for a batch."""
    await _build_measure(db, acc, builder, ch_query, referenced, plans)
    if acc.build_status == "live":
        await _record_for_schema_check(db, acc)
    if regenerate:
        from app.metrics.catalog import regenerate as regenerate_catalog
        await regenerate_catalog(db, builder)
    return acc


async def _record_for_schema_check(db: AsyncSession, acc: Accumulator) -> None:
    """The schema manager expects what was just built (app/schema/record.py); best effort."""
    from app.schema import record
    from app.schema.build import event_connection_id
    from app.schema.registry import measure_objects
    await record.record_quietly(db, await event_connection_id(db), [w.id for w in measure_objects(acc)])


async def _record_sources_for_schema_check(db: AsyncSession, views: list[str]) -> None:
    """Same for the shared source tables. Without this a source is only ever compared with
    whatever the first check happened to find, so the first time one is rebuilt — a changed
    cadence, a changed view — it reads as drift for ever. Best effort, like the measures."""
    from app.schema import record
    from app.schema.build import event_connection_id
    from app.schema.registry import source_objects
    ids = [w.id for w in source_objects(views)]
    if ids:
        await record.record_quietly(db, await event_connection_id(db), ids)


async def _build_measure(db: AsyncSession, acc: Accumulator, builder, ch_query,
                         referenced: set[str] | None,
                         plans: dict[str, sources.SourcePlan] | None = None) -> Accumulator:
    if referenced is None:
        referenced = await referenced_measure_ids(db)
    if plans is None:
        # A single measure saved on its own must still be pointed at the shared source its
        # neighbours read, or it would quietly drop back to the view.
        plans = await source_plan(db, ch_query)
    try:
        spec, columns = await validate_definition(db, ch_query, acc, referenced, plans)
    except DefinitionError as e:
        _set_error(acc, str(e))
        await db.commit()
        return acc
    except Exception as e:  # noqa: BLE001 -- catalogue unreachable
        _set_error(acc, f"ClickHouse unreachable: {e}")
        await db.commit()
        return acc

    acc.detail_level = ddl.effective_detail_level(spec, time_type_of(acc, columns) or "")
    try:
        await asyncio.to_thread(_deploy, builder, spec, columns, acc)
    except _PreaggFailed as e:
        _set_error(acc, f"Pre-aggregation failed, so the measure is served from the plain view: {e}")
        acc.built_at = datetime.now(timezone.utc)
        await db.commit()
        return acc
    except Exception as e:  # noqa: BLE001 -- ClickHouse refused the build; what is deployed stays
        _set_error(acc, str(e))
        await db.commit()
        return acc

    acc.build_status, acc.build_error = "live", None
    acc.built_at = datetime.now(timezone.utc)
    await db.commit()
    return acc


async def build_many(db: AsyncSession, builder, ch_query, ids: list[str] | None = None) -> dict:
    stmt = select(Accumulator).order_by(Accumulator.id)
    if ids:
        stmt = stmt.where(Accumulator.id.in_(ids))
    referenced = await referenced_measure_ids(db)
    # Sources first: a measure's refreshable view DEPENDS ON its source's, which has to
    # exist before the measure that names it.
    source_result = await ensure_sources(db, builder, ch_query)
    plans = await source_plan(db, ch_query)
    built, errors = [], {}
    for acc in (await db.execute(stmt)).scalars().all():
        await build_measure(db, acc, builder, ch_query, referenced, regenerate=False, plans=plans)
        if acc.build_status == "live":
            built.append(acc.id)
        else:
            errors[acc.id] = acc.build_error
    from app.metrics.catalog import regenerate as regenerate_catalog
    await regenerate_catalog(db, builder)
    return {"built": built, "errors": errors, "sources": source_result}


async def rebuild_changed_modes(db: AsyncSession, builder, ch_query, before: set[str]) -> list[str]:
    """After a metric save: rebuild automatic-mode measures whose pre-aggregation flipped,
    then refresh the support views (the metric's thresholds may have changed too)."""
    after = await referenced_measure_ids(db)
    flipped = (before ^ after)
    accs = []
    if flipped:
        accs = (await db.execute(select(Accumulator).where(
            Accumulator.id.in_(flipped), Accumulator.preaggregate.is_(None)))).scalars().all()
        for acc in accs:
            await build_measure(db, acc, builder, ch_query, after, regenerate=False)
    from app.metrics.catalog import regenerate as regenerate_catalog
    await regenerate_catalog(db, builder)
    return sorted(a.id for a in accs)


async def drop_measure(db: AsyncSession, acc: Accumulator, builder) -> None:
    spec = MeasureSpec(id=acc.id, type=acc.type, source_kind=acc.source_kind, event_sources=(),
                       source_view=None, value_column=None, time_column=acc.time_column,
                       detail_level=acc.detail_level, is_snapshot=False, filter_sql="",
                       breakdowns=(), tz="UTC")
    for stmt in ddl.build_drop_ddl(spec):
        await asyncio.to_thread(builder.command, stmt)


async def ddl_statements(db: AsyncSession, acc, ch_query) -> list[str]:
    """Every statement a build would run for this measure, for review."""
    referenced = await referenced_measure_ids(db)
    plans = await source_plan(db, ch_query)
    spec, columns = await validate_definition(db, ch_query, acc, referenced, plans)
    if not spec.preaggregate:
        return [ddl.build_view_ddl(spec, columns)]
    probe = await _rows(ch_query, ddl.build_probe_sql(spec, columns), {})
    table_ddl, mv_ddl, kv_ddl = ddl.build_preagg_ddl(spec, columns, [(r[0], r[1]) for r in probe])
    return [table_ddl, _with_comment(mv_ddl, _ddl_hash([table_ddl, mv_ddl])),
            f"SYSTEM REFRESH VIEW {ddl.agg_mv(spec)}", kv_ddl]


# ------------------------------------------------------------------ preview and reconcile

async def preview(db: AsyncSession, acc, builder, ch_query) -> dict:
    referenced = await referenced_measure_ids(db)
    spec, columns = await validate_definition(db, ch_query, acc, referenced,
                                              await source_plan(db, ch_query))
    select_sql = ddl.build_select(spec, columns)
    out_cols = await asyncio.to_thread(builder.query, ddl.build_probe_sql(spec, columns))
    rows = await asyncio.to_thread(builder.query, ddl.build_preview_sql(spec, columns))
    value = {"COUNT": "sum(n)", "SUM": "sum(total)", "AVG": "sum(total) / nullIf(sum(n), 0)",
             "MIN": "min(lo)", "MAX": "max(hi)", "DISTINCT": "uniqExact(distinct_key)",
             "LAST": "argMax(last_value, last_at)"}[spec.type]
    total = await asyncio.to_thread(
        builder.query,
        f"SELECT {value} FROM ({select_sql}) "
        f"WHERE bucket >= {ddl.local_wallclock('now()', spec.tz)} - INTERVAL 7 DAY")
    warnings = []
    if not rows:
        warnings.append("The view returns no rows. Check the date column and the filter.")
    return {
        "sql": select_sql,
        "columns": [{"name": r[0], "type": r[1]} for r in out_cols],
        "rows": [list(r) for r in rows],
        "total_7d": total[0][0] if total else None,
        "detail_level": ddl.effective_detail_level(spec, time_type_of(acc, columns) or ""),
        "would_preaggregate": spec.preaggregate,
        "refresh_minutes": spec.refresh_minutes if spec.preaggregate else None,
        "warnings": warnings,
    }


async def reconcile(db: AsyncSession, acc: Accumulator, builder, ch_query, days: int = 30) -> dict:
    """SUM / COUNT only: the kv_ view's total for the last `days` whole local days against
    the same aggregate straight from the source, with the same guard and filter."""
    if acc.type not in ("SUM", "COUNT"):
        raise DefinitionError("reconcile covers SUM and COUNT measures")
    referenced = await referenced_measure_ids(db)
    spec, columns = await validate_definition(db, ch_query, acc, referenced,
                                              await source_plan(db, ch_query))
    if acc.built_mode == "preagg":
        problem = await asyncio.to_thread(builder.refresh_and_wait, ddl.agg_mv(spec))
        if problem:
            raise DefinitionError(f"refresh failed: {problem}")
    today = f"toStartOfDay({ddl.local_wallclock('now()', spec.tz)})"
    lo, hi = f"{today} - INTERVAL {int(days)} DAY", today
    part = "n" if acc.type == "COUNT" else "total"
    view_sql = f"SELECT sum({part}) FROM {ddl.view_name(spec)} WHERE bucket >= {lo} AND bucket < {hi}"
    # Straight from the source: no grouping, no renaming, only the same guard and filter.
    branches = []
    for table, final, value_col, cols in ddl._sources(spec, columns):
        time_type = cols[spec.time_column]
        b = ddl.bucket_expr(spec, time_type)
        agg = "count()" if acc.type == "COUNT" else f"sum({value_col})"
        branches.append(f"SELECT toFloat64({agg}) AS x FROM {table}{final} "
                        f"WHERE {ddl.time_where(spec, time_type)} AND {b} >= {lo} AND {b} < {hi}")
    source_sql = "SELECT sum(x) FROM (" + " UNION ALL ".join(branches) + ")"
    a = (await asyncio.to_thread(builder.query, view_sql))[0][0]
    b = (await asyncio.to_thread(builder.query, source_sql))[0][0]
    fa, fb = float(a or 0), float(b or 0)
    equal = abs(fa - fb) <= 1e-9 * max(1.0, abs(fa), abs(fb))      # C5: Float64 totals
    return {"measure": acc.id, "days": days, "view": fa, "source": fb, "equal": equal,
            "sql_view": view_sql, "sql_source": source_sql}
