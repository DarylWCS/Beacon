"""A small in-memory stand-in for ClickHouse, for the measure builder and its routes.

`FakeClickHouse.ch_query` answers the catalogue queries the `ct` client makes
(system.columns). `FakeClickHouse.builder` records every statement the builder runs,
answers DESCRIBE probes, keeps the COMMENT of refreshable views so a second build can
see what is deployed, and can be told to fail a refresh or any statement.

It also keeps inserted rows (`rows`, keyed by table), so the metric support tables behind
kv__catalog, kv__thresholds and kv__metrics can be tested end to end: `live_rows()` is what those views
would return, and `fail_on` makes one insert fail the way a real one would.
"""
from __future__ import annotations

import re

from app.metrics.support_ddl import (  # noqa: F401
    CATALOG_TABLE, DEFINITIONS_TABLE, LOG_TABLE, THRESHOLDS_TABLE,
)

SHIP_COLUMNS = {
    "tenant_id": "UInt16", "company_code": "String", "facility_code": "String", "warehouse_code": "String",
    "customer_code": "String", "order_number": "Int32", "order_qty": "Int32",
    "shipped_qty": "Int32", "header_ship_date": "Date",
}
TASK_COLUMNS = {"tenant_id": "UInt16", "warehouse_code": "String", "is_complete": "UInt8",
                "completed_ts": "Nullable(DateTime)"}
PICK_COLUMNS = {"tenant_id": "UInt16", "company_code": "LowCardinality(String)",
                "timestamp": "DateTime64(3)", "warehouse": "Nullable(String)",
                "section": "Nullable(String)", "pick_qty": "Nullable(Float64)"}


class FakeClickHouse:
    def __init__(self):
        self.catalog: dict[tuple[str, str], dict[str, str]] = {
            ("ct_reporting", "dv_shipment_line"): dict(SHIP_COLUMNS),
            ("ct_reporting", "dv_task"): dict(TASK_COLUMNS),
            ("ct_events", "perform_a_pick_raw"): dict(PICK_COLUMNS),
        }
        self.commands: list[str] = []
        self.support: list[str] = []          # kv__ support views, kept apart
        self.queries: list[str] = []
        self.rows: dict[str, list[tuple]] = {}    # table -> every row ever inserted
        self.mv_comments: dict[str, str] = {}     # mv name -> comment
        self.refresh_error = ""
        self.fail_on: str | None = None           # substring: any statement containing it raises
        self.catalog_down = False
        self.scalar = 0.0                          # answer to SELECT sum(...) queries
        self.builder = _Builder(self)

    # --- the `ct` client (app.clickhouse.ch_query) -----------------------------------
    def ch_query(self, sql: str, params: dict | None = None) -> list[tuple]:
        if self.catalog_down:
            raise ConnectionError("Connection refused")
        params = params or {}
        if "FROM system.columns" in sql and "has(" in sql:
            db, tables = params["db"], params["t"]
            return [(t, c, ty) for (d, t), cols in self.catalog.items()
                    if d == db and t in tables for c, ty in cols.items()]
        if "FROM system.columns" in sql:                         # list_sources
            return [(d, t, c, ty) for (d, t), cols in sorted(self.catalog.items())
                    for c, ty in cols.items()]
        if sql.startswith("DESCRIBE"):
            return self.builder.query(sql)
        return []

    # --- the metric support tables (app/metrics/support_ddl.py) ----------------------
    def last_update(self) -> tuple | None:
        """The newest ct_plan.metric_sync_log row, or None."""
        rows = self.rows.get(LOG_TABLE, [])
        return max(rows, key=lambda r: r[0]) if rows else None

    def live_rows(self, table: str) -> list[tuple]:
        """What a kv__ view over `table` would return: the newest set, without its
        sync_version. Empty when no update has been logged."""
        last = self.last_update()
        return [] if last is None else [r[1:] for r in self.rows.get(table, []) if r[0] == last[0]]


class _Builder:
    def __init__(self, fake: FakeClickHouse):
        self.fake = fake

    def _check(self, sql: str):
        if self.fake.fail_on and self.fake.fail_on in sql:
            raise RuntimeError(f"Code: 47. DB::Exception: refused ({self.fake.fail_on})")

    def command(self, sql: str) -> None:
        self._check(sql)
        if sql.startswith("CREATE OR REPLACE VIEW ct_reporting.kv__"):
            self.fake.support.append(sql)
            return
        self.fake.commands.append(sql)
        m = re.search(r"CREATE MATERIALIZED VIEW IF NOT EXISTS \w+\.(\w+).*COMMENT '([^']*)'", sql, re.S)
        if m:
            self.fake.mv_comments[m.group(1)] = m.group(2)
        m = re.match(r"DROP VIEW IF EXISTS \w+\.(agg_\w+_mv)$", sql)
        if m:
            self.fake.mv_comments.pop(m.group(1), None)

    def query(self, sql: str, params: dict | None = None) -> list[tuple]:
        self._check(sql)
        self.fake.queries.append(sql)
        if sql.startswith("DESCRIBE"):
            cols = [("tenant_id", "UInt16"), ("company_code", "String"),
                    ("bucket", "DateTime"), ("bucket_date", "Date")]
            for m in re.finditer(r"_k\d+ AS (\w+)", sql):
                cols.append((m.group(1), "String"))
            if "AS warehouse_key" in sql:
                cols.append(("warehouse_key", "String"))
            for name, ty in (("total", "Float64"), ("n", "Int64"), ("lo", "Float64"), ("hi", "Float64"),
                             ("distinct_key", "Int32"), ("last_value", "Float64"), ("last_at", "DateTime")):
                if f" AS {name}" in sql.split("FROM (")[0]:
                    cols.append((name, ty))
            return cols
        if "FROM system.tables" in sql:
            name = (params or {}).get("n")
            return [(self.fake.mv_comments[name],)] if name in self.fake.mv_comments else []
        if sql.startswith("SELECT * FROM ("):
            return []
        flat = " ".join(sql.split())
        if LOG_TABLE in flat and "ORDER BY sync_version DESC" in flat:
            last = self.fake.last_update()
            # sync_version, content_hash, threshold_rows, metric_rows, catalog_rows
            return [(last[0], last[2], last[3], last[4], last[5])] if last else []
        m = re.match(r"SELECT count\(\) FROM (\S+) WHERE sync_version = (\d+)$", flat)
        if m:
            table, version = m.group(1), int(m.group(2))
            return [(sum(1 for r in self.fake.rows.get(table, []) if r[0] == version),)]
        return [(self.fake.scalar,)]

    def insert(self, table: str, rows: list[tuple], columns: list[str]) -> None:
        self._check(f"INSERT INTO {table}")
        self.fake.rows.setdefault(table, []).extend(rows)

    def refresh_and_wait(self, mv: str) -> str:
        self.fake.commands.append(f"REFRESH {mv}")
        return self.fake.refresh_error
