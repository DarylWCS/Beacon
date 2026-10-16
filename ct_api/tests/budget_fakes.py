"""A stand-in for the measure builder's ClickHouse client, for the budget sync.

Records every statement and insert; keeps the ClickHouse copy as a dict keyed on the
natural key, applying ReplacingMergeTree(sync_version, is_deleted) the way FINAL would,
so reconcile can be tested against what was pushed. `fail` makes every call raise.
"""
from __future__ import annotations

from decimal import Decimal

from app.budgets import ddl


class FakeBudgetBuilder:
    def __init__(self):
        self.commands: list[str] = []
        self.inserts: list[tuple[str, list[tuple], list[str]]] = []
        self.refreshed: list[str] = []
        self.copy: dict[tuple, dict] = {}          # natural key -> newest row
        self.fail = False

    def _check(self):
        if self.fail:
            raise ConnectionError("Connection refused")

    def command(self, sql: str) -> None:
        self._check()
        self.commands.append(sql)

    def insert(self, table: str, rows: list[tuple], columns: list[str]) -> None:
        self._check()
        self.inserts.append((table, rows, columns))
        for r in rows:
            row = dict(zip(columns, r))
            key = tuple(row[c] for c in ddl.COLUMNS[:8])
            have = self.copy.get(key)
            if have is None or row["sync_version"] >= have["sync_version"]:
                self.copy[key] = row

    def query(self, sql: str, params: dict | None = None) -> list[tuple]:
        self._check()
        if "FROM ct_plan.budget_values FINAL" in sql:
            sums: dict[tuple, Decimal] = {}
            for row in self.copy.values():
                if row["is_deleted"] or row["tenant_id"] != (params or {}).get("t"):
                    continue
                k = (row["activity_code"], row["period_type"], row["period_start"])
                sums[k] = sums.get(k, Decimal(0)) + Decimal(row["budget_value"])
            return [(*k, v) for k, v in sums.items()]
        return []

    def refresh_and_wait(self, mv: str) -> str:
        self._check()
        self.refreshed.append(mv)
        return ""

    def live_rows(self) -> list[dict]:
        return [r for r in self.copy.values() if not r["is_deleted"]]
