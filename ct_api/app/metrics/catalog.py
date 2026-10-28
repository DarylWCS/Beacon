"""The four support views every consumer can read beside the kv_ measure views.

    ct_reporting.kv__catalog     one row per measure: what it is, who owns it, how it is built
    ct_reporting.kv__status      one row per measure: last refresh, age, stale flag, last error
    ct_reporting.kv__thresholds  one row per metric with thresholds, parsed (`<`, 95, ...)
    ct_reporting.kv__metrics     one row per metric: its formula, measures, breakdowns, unit

Power BI and ct-query read these instead of reaching into ct_config; Beacon reads the
same through the API. The catalogue, thresholds and metrics are VALUES-backed views
replaced in one statement, so a reader never sees a half-written list. They are regenerated after
every build, delete and metric save (plan Task 5). A failure is logged, never raised:
a measure that built must not be reported as failed because its catalogue row lagged.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import ddl
from app.metrics.definition import breakdown_names
from app.metrics.formula import FormulaError, referenced_accumulator_ids
from app.metrics.thresholds import BANDS, ThresholdError, parse_thresholds
from app.models.accumulator import Accumulator
from app.models.metric import Metric

log = logging.getLogger("ct_api.metrics.catalog")

CATALOG = "kv__catalog"
STATUS = "kv__status"
THRESHOLDS = "kv__thresholds"
METRICS = "kv__metrics"

_CATALOG_COLUMNS = [
    ("measure_id", "String"), ("display_name", "String"), ("aggregate", "String"),
    ("source", "String"), ("time_column", "String"), ("detail_level", "String"),
    ("filter", "String"), ("definition", "String"), ("owner", "String"),
    ("standard_ref", "String"), ("definition_version", "Int64"), ("mode", "String"),
    ("refresh_minutes", "Nullable(Int64)"), ("build_status", "String"),
    ("built_at", "Nullable(DateTime)"),
]
_THRESHOLD_COLUMNS = [
    ("metric_id", "String"), ("tenant_id", "UInt16"), ("company_code", "String"),
    ("warehouse_key", "String"), ("effective_from", "Date"),
    ("red_op", "String"), ("red_value", "Nullable(Float64)"),
    ("amber_op", "String"), ("amber_value", "Nullable(Float64)"),
    ("green_op", "String"), ("green_value", "Nullable(Float64)"),
    ("definition_version", "Int64"),
]
# Lists are comma-separated text, not Array: ct-odata and Power BI cannot read an Array.
_METRIC_COLUMNS = [
    ("metric_id", "String"), ("display_name", "String"), ("description", "String"),
    ("formula", "String"), ("measures", "String"), ("breakdowns", "String"), ("unit", "String"),
    ("red", "String"), ("amber", "String"), ("green", "String"),
    ("company_overrides", "String"), ("compare_last_year", "UInt8"), ("owner", "String"),
    ("standard_ref", "String"), ("definition_version", "Int64"),
    ("created_at", "Nullable(DateTime)"), ("updated_at", "Nullable(DateTime)"),
    ("changed_at", "Nullable(DateTime)"),
]


def lit(value) -> str:
    """A ClickHouse literal. Strings are single-quoted with \\ and ' escaped."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, datetime):
        value = value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{text}'"


def _values_view(name: str, columns: list[tuple[str, str]], rows: list[tuple], db: str) -> str:
    structure = ", ".join(f"{c} {t}" for c, t in columns)
    if rows:
        body = ",\n    ".join("(" + ", ".join(lit(v) for v in r) + ")" for r in rows)
        select_sql = f"SELECT * FROM VALUES('{structure}',\n    {body})"
    else:
        # VALUES needs a row: give it typed placeholders and keep none of them.
        blank = tuple(None if t.startswith("Nullable") else 0 if "Int" in t
                      else "1970-01-01" if t == "Date" else "" for _, t in columns)
        select_sql = f"SELECT * FROM VALUES('{structure}', ({', '.join(lit(v) for v in blank)})) WHERE 0"
    return (f"CREATE OR REPLACE VIEW {db}.{name}\n"
            f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n{select_sql}")


def catalog_rows(measures: list[Accumulator]) -> list[tuple]:
    from app.metrics.builder import effective_refresh_minutes
    rows = []
    for a in sorted(measures, key=lambda m: m.id):
        source = a.source_view if a.source_kind == "view" else ", ".join(
            s["event_type"] for s in a.event_sources or [])
        mode = a.built_mode or ""
        rows.append((
            a.id, a.display_name, a.type, source or "", a.time_column, a.detail_level,
            a.filter or "", a.definition or "", a.owner or "", a.standard_ref or "",
            int(a.definition_version or 1), mode,
            effective_refresh_minutes(a) if mode == "preagg" else None,
            a.build_status, a.built_at,
        ))
    return rows


def threshold_rows(metrics: list[Metric]) -> list[tuple]:
    """One row per metric with thresholds (tenant_id 0, company_code '': every company),
    plus one per company override. A reader takes its company's row if there is one,
    else the metric's (app/metrics/thresholds.py thresholds_for, and the DAX status)."""
    rows = []
    for m in sorted(metrics, key=lambda x: x.id):
        sets = [(0, "", m.thresholds)]
        sets += sorted(((int(c.get("tenant_id") or 0), str(c.get("company_code") or ""), c)
                        for c in (m.company_thresholds or [])), key=lambda x: (x[0], x[1]))
        for tenant_id, company, thresholds in sets:
            try:
                rules = parse_thresholds(thresholds)
            except ThresholdError:
                log.warning("metric %s has a threshold that does not parse (tenant %s, company %r); "
                            "left out of %s", m.id, tenant_id, company, THRESHOLDS)
                continue
            if not rules:
                continue
            row: list = [m.id, tenant_id, company, "", "1970-01-01"]
            for band in BANDS:
                op, value = rules.get(band, ("", None))
                row += [op, value]
            row.append(int(m.definition_version or 1))
            rows.append(tuple(row))
    return rows


def metric_rows(metrics: list[Metric], measures: list[Accumulator]) -> list[tuple]:
    """One row per metric, a copy of ct_config.metrics. `breakdowns` are the names every
    measure in the formula shares (as GET /metrics reports them, company_code included);
    a formula that does not parse, or names a missing measure, gets none."""
    by_id = {a.id: a for a in measures}
    rows = []
    for m in sorted(metrics, key=lambda x: x.id):
        try:
            ids = sorted(referenced_accumulator_ids(m.formula))
        except FormulaError:
            ids = []
        shared: set[str] | None = None
        for i in ids:
            a = by_id.get(i)
            names = breakdown_names(a.group_by, slug_fields=a.source_kind == "event") if a else set()
            shared = names if shared is None else shared & names
        th = m.thresholds or {}
        companies = sorted({str(c.get("company_code") or "") for c in m.company_thresholds or []})
        rows.append((
            m.id, m.display_name, m.description or "", m.formula, ", ".join(ids),
            ", ".join(sorted(shared or ())), m.unit or "",
            th.get("red") or "", th.get("amber") or "", th.get("green") or "",
            ", ".join(companies), bool(m.compare_last_year), m.owner or "", m.standard_ref or "",
            int(m.definition_version or 1), m.created_at, m.updated_at, m.changed_at,
        ))
    return rows


def build_catalog_sql(measures: list[Accumulator], db: str = ddl.REPORTING_DB) -> str:
    return _values_view(CATALOG, _CATALOG_COLUMNS, catalog_rows(measures), db)


def build_thresholds_sql(metrics: list[Metric], db: str = ddl.REPORTING_DB) -> str:
    return _values_view(THRESHOLDS, _THRESHOLD_COLUMNS, threshold_rows(metrics), db)


def build_metrics_sql(metrics: list[Metric], measures: list[Accumulator],
                      db: str = ddl.REPORTING_DB) -> str:
    return _values_view(METRICS, _METRIC_COLUMNS, metric_rows(metrics, measures), db)


def build_status_sql(db: str = ddl.REPORTING_DB, metric_db: str = ddl.METRIC_DB) -> str:
    """One row per measure in the catalogue. Plain-view measures have no refresh, so their
    refresh columns are NULL and they are never stale (D10). For a measure split into hot
    and cold tables (Phase 7) freshness comes from the hot one; an error from either shows."""
    return f"""CREATE OR REPLACE VIEW {db}.{STATUS}
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT
    c.measure_id AS measure_id,
    c.mode AS mode,
    c.refresh_minutes AS refresh_minutes,
    r.status AS status,
    r.last_success_time AS last_success_time,
    r.next_refresh_time AS next_refresh_time,
    r.last_exception AS last_exception,
    if(r.last_success_time IS NULL, NULL,
       toInt64(dateDiff('second', r.last_success_time, now()))) AS age_seconds,
    toUInt8(c.refresh_minutes IS NOT NULL AND age_seconds IS NOT NULL
            AND age_seconds > 2 * c.refresh_minutes * 60) AS is_stale
FROM {db}.{CATALOG} AS c
LEFT JOIN
(
    SELECT
        replaceRegexpOne(view, '^agg_(.+?)(_hot|_cold)?_mv$', '\\\\1') AS measure_id,
        anyIf(status, NOT endsWith(view, '_cold_mv')) AS status,
        minIf(last_success_time, NOT endsWith(view, '_cold_mv')) AS last_success_time,
        minIf(next_refresh_time, NOT endsWith(view, '_cold_mv')) AS next_refresh_time,
        arrayStringConcat(arrayFilter(x -> x != '', groupArray(exception)), '; ') AS last_exception
    FROM system.view_refreshes
    WHERE database = '{metric_db}'
    GROUP BY measure_id
) AS r ON r.measure_id = c.measure_id"""


async def regenerate(db: AsyncSession, builder) -> bool:
    """Rewrite the four views from ct_config. Returns False (and logs) on failure."""
    try:
        measures = (await db.execute(select(Accumulator))).scalars().all()
        metrics = (await db.execute(select(Metric))).scalars().all()
        statements = [build_catalog_sql(list(measures)), build_status_sql(),
                      build_thresholds_sql(list(metrics)),
                      build_metrics_sql(list(metrics), list(measures))]
        for stmt in statements:
            await asyncio.to_thread(builder.command, stmt)
    except Exception:  # noqa: BLE001
        log.exception("could not regenerate the kv__ support views")
        return False
    # The schema manager expects what was just written (app/schema/record.py); best effort.
    from app.schema import record
    from app.schema.build import event_connection_id
    await record.record_quietly(db, await event_connection_id(db),
                                [f"view:{ddl.REPORTING_DB}.{v}" for v in (CATALOG, STATUS, THRESHOLDS, METRICS)])
    return True
