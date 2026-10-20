"""tenant_scope row policies: one per table carrying tenant_id in a tenant-scoped database
(tenancy phase 4). The policy DDL is app/metrics/ddl.build_tenant_policy_ddl, which the
measure builder already uses for agg_ tables; reporting step 70 `policies` now asks the
API to apply these instead of building them itself (plan Task 3.4)."""
from __future__ import annotations

from app.metrics import tenant_scope
from app.metrics.ddl import TENANT_POLICY_NAME, build_tenant_policy_ddl
from app.schema.generators import Statement


def statement(qualified_table: str) -> Statement:
    db, _, table = qualified_table.partition(".")
    return Statement("row_policy", db, f"{TENANT_POLICY_NAME}@{table}", build_tenant_policy_ddl(qualified_table),
                     [f"table:{db}.{table}", "dictionary:ct_admin.tenant_of_user"])


def tenant_tables(ch) -> list[str]:
    """Every table (not view) in the scoped databases that has a tenant_id column, as live."""
    return [f"{d}.{t}" for d, t in ch.query(tenant_scope.TENANT_TABLES_SQL)]


def statements(ch, only: list[str] | None = None) -> list[Statement]:
    tables = tenant_tables(ch)
    if only is not None:
        tables = [t for t in tables if t in set(only)]
    return [statement(t) for t in tables]


def build(ch, only: list[str] | None = None, say=lambda _: None) -> list[Statement]:
    stmts = statements(ch, only)
    for s in stmts:
        ch.command(s.sql)
    say(f"applied {len(stmts)} tenant_scope polic{'y' if len(stmts) == 1 else 'ies'}")
    return stmts
