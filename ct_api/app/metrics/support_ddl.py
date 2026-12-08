"""The ClickHouse tables behind ct_reporting.kv__catalog, kv__thresholds and kv__metrics.

Until 7 Dec 2026 all three carried their rows as VALUES literals, rewritten in full on
every metric save (app/metrics/catalog.py). They now read four tables in ct_plan, beside
budget_values and parameter_values:

    ct_plan.measure_catalog     the rows kv__catalog shows, one full set per update
    ct_plan.metric_thresholds   the rows kv__thresholds shows, one full set per update
    ct_plan.metric_definitions  the rows kv__metrics shows, one full set per update
    ct_plan.metric_sync_log     one row per update; its newest sync_version is the live set

One log for all three, so the whole measure and metric configuration switches over
together and a reader can never see a measure's catalogue row without its metric row.
kv__status is the exception: it reads kv__catalog, so it stays a view over a view.

The view definitions are therefore constant, so the schema manager compares a fixed hash,
the values can be found in a table, and every past set stays as history. The master copy
is still Postgres ct_config.metrics; app/metrics/support_sync.py does the writing.

The data columns are generated from THRESHOLD_COLUMNS and METRIC_COLUMNS, the same lists
the views' SELECT is built from, so a table and its view cannot drift apart. The table
files under clickhouse/schema/ct_plan/table/ are copies of what this module writes.

Design: docs/superpowers/specs/2026-12-07-table-backed-kv-threshold-views-design.md.
"""
from __future__ import annotations

from app.budgets.ddl import PLAN_DB
from app.metrics.ddl import REPORTING_DB, build_tenant_policy_ddl

CATALOG_TABLE = f"{PLAN_DB}.measure_catalog"
THRESHOLDS_TABLE = f"{PLAN_DB}.metric_thresholds"
DEFINITIONS_TABLE = f"{PLAN_DB}.metric_definitions"
LOG_TABLE = f"{PLAN_DB}.metric_sync_log"

CATALOG_VIEW = "kv__catalog"
THRESHOLDS_VIEW = "kv__thresholds"
METRICS_VIEW = "kv__metrics"

# The version a whole set is written under: the first column of every table, and the only
# column the views filter on. Never selected by the views -- their columns are unchanged.
VERSION_COLUMN = "sync_version"

# Exactly the columns the three views have today (app/metrics/catalog.py before this
# change). Lists are comma-separated text, not Array: ct-odata and Power BI cannot read one.
CATALOG_COLUMNS: tuple[tuple[str, str], ...] = (
    ("measure_id", "String"), ("display_name", "String"), ("aggregate", "String"),
    ("source", "String"), ("time_column", "String"), ("detail_level", "String"),
    ("filter", "String"), ("definition", "String"), ("owner", "String"),
    ("standard_ref", "String"), ("definition_version", "Int64"), ("mode", "String"),
    ("refresh_minutes", "Nullable(Int64)"), ("build_status", "String"),
    ("built_at", "Nullable(DateTime)"),
)
THRESHOLD_COLUMNS: tuple[tuple[str, str], ...] = (
    ("metric_id", "String"), ("tenant_id", "UInt16"), ("company_code", "String"),
    ("warehouse_key", "String"), ("effective_from", "Date"),
    ("red_op", "String"), ("red_value", "Nullable(Float64)"),
    ("amber_op", "String"), ("amber_value", "Nullable(Float64)"),
    ("green_op", "String"), ("green_value", "Nullable(Float64)"),
    ("definition_version", "Int64"),
)
METRIC_COLUMNS: tuple[tuple[str, str], ...] = (
    ("metric_id", "String"), ("display_name", "String"), ("description", "String"),
    ("formula", "String"), ("measures", "String"), ("breakdowns", "String"), ("unit", "String"),
    ("red", "String"), ("amber", "String"), ("green", "String"),
    ("company_overrides", "String"), ("compare_last_year", "UInt8"), ("owner", "String"),
    ("standard_ref", "String"), ("definition_version", "Int64"),
    ("created_at", "Nullable(DateTime)"), ("updated_at", "Nullable(DateTime)"),
    ("changed_at", "Nullable(DateTime)"),
)
LOG_COLUMNS: tuple[tuple[str, str], ...] = (
    (VERSION_COLUMN, "UInt64"), ("pushed_at", "DateTime64(3, 'UTC')"),
    ("content_hash", "String"), ("threshold_rows", "UInt32"), ("metric_rows", "UInt32"),
    ("catalog_rows", "UInt32"),
)

# What support_sync.push() passes to builder.insert(), in this order.
CATALOG_INSERT_COLUMNS = (VERSION_COLUMN,) + tuple(c for c, _ in CATALOG_COLUMNS)
THRESHOLD_INSERT_COLUMNS = (VERSION_COLUMN,) + tuple(c for c, _ in THRESHOLD_COLUMNS)
METRIC_INSERT_COLUMNS = (VERSION_COLUMN,) + tuple(c for c, _ in METRIC_COLUMNS)
LOG_INSERT_COLUMNS = tuple(c for c, _ in LOG_COLUMNS)

_CATALOG_ORDER = (VERSION_COLUMN, "measure_id")
_THRESHOLDS_ORDER = (VERSION_COLUMN, "metric_id", "tenant_id", "company_code",
                     "warehouse_key", "effective_from")
_DEFINITIONS_ORDER = (VERSION_COLUMN, "metric_id")


def _table_ddl(table: str, columns: tuple[tuple[str, str], ...], order_by: tuple[str, ...],
               comment: str) -> str:
    width = max(len(c) for c, _ in columns)
    body = ",\n".join(f"    {c.ljust(width)}  {t}" for c, t in columns)
    order = order_by[0] if len(order_by) == 1 else "(" + ", ".join(order_by) + ")"
    return (f"CREATE TABLE IF NOT EXISTS {table}\n(\n{body}\n)\n"
            f"ENGINE = MergeTree\nORDER BY {order}\nCOMMENT '{comment}'")


LOG_DDL = _table_ddl(
    LOG_TABLE, LOG_COLUMNS, (VERSION_COLUMN,),
    "One row per update of measure_catalog, metric_thresholds and metric_definitions. "
    "The newest sync_version is the set the kv__ views show. Written only by ct-api.")

CATALOG_DDL = _table_ddl(
    CATALOG_TABLE, ((VERSION_COLUMN, "UInt64"),) + CATALOG_COLUMNS, _CATALOG_ORDER,
    "The measure catalogue, a copy of ct_config.accumulators. Written only by ct-api.")

THRESHOLDS_DDL = _table_ddl(
    THRESHOLDS_TABLE, ((VERSION_COLUMN, "UInt64"),) + THRESHOLD_COLUMNS, _THRESHOLDS_ORDER,
    # No `;` in a COMMENT: Houseplant splits a migration on every semicolon
    # (clickhouse/ch/README.md), and these statements go into one.
    "Metric thresholds, parsed. Master copy is ct_config.metrics. Written only by ct-api.")

DEFINITIONS_DDL = _table_ddl(
    DEFINITIONS_TABLE, ((VERSION_COLUMN, "UInt64"),) + METRIC_COLUMNS, _DEFINITIONS_ORDER,
    "Metric definitions, a copy of ct_config.metrics. Written only by ct-api.")


def _view_ddl(view: str, table: str, columns: tuple[tuple[str, str], ...],
              db: str = REPORTING_DB) -> str:
    """A view over the newest set. An empty log makes max() 0, which matches no row, so
    before the first push the view is empty rather than wrong."""
    names, line = [c for c, _ in columns], ""
    lines: list[str] = []
    for name in names:                                  # wrap at 90 columns, as the old text did
        piece = (line + ", " + name) if line else name
        if len(piece) > 90:
            lines.append(line + ",")
            line = name
        else:
            line = piece
    lines.append(line)
    select = "\n       ".join(lines)
    return (f"CREATE OR REPLACE VIEW {db}.{view}\n"
            f"DEFINER = CURRENT_USER SQL SECURITY DEFINER AS\n"
            f"SELECT {select}\n"
            f"FROM {table}\n"
            f"WHERE {VERSION_COLUMN} = (SELECT max({VERSION_COLUMN}) FROM {LOG_TABLE})")


def build_catalog_view_sql(db: str = REPORTING_DB) -> str:
    return _view_ddl(CATALOG_VIEW, CATALOG_TABLE, CATALOG_COLUMNS, db)


def build_thresholds_view_sql(db: str = REPORTING_DB) -> str:
    return _view_ddl(THRESHOLDS_VIEW, THRESHOLDS_TABLE, THRESHOLD_COLUMNS, db)


def build_metrics_view_sql(db: str = REPORTING_DB) -> str:
    return _view_ddl(METRICS_VIEW, DEFINITIONS_TABLE, METRIC_COLUMNS, db)


def ensure_statements() -> list[str]:
    """The four tables and the one row policy, run at startup and by bootstrap.

    Creates only. ct_metric_builder has CREATE TABLE, INSERT and SELECT on ct_plan and
    nothing else (clickhouse/access/ct_metric_builder.sql), so a table already there in an
    older shape cannot be brought forward from here: metric_sync_log gained catalog_rows
    on 7 Dec 2026 through the migration, which runs as the target's own admin user.

    Only metric_thresholds carries tenant_id. Its policy is the `OR tenant_id = 0`
    variant (app/metrics/ddl.TENANT_POLICY_PUBLIC_ROW_TABLES), so a reader keeps the
    metric's default thresholds and sees only its own tenant's company overrides.
    """
    return [LOG_DDL, CATALOG_DDL, THRESHOLDS_DDL, DEFINITIONS_DDL,
            build_tenant_policy_ddl(THRESHOLDS_TABLE)]
