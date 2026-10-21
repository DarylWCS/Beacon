"""Is every tenant table covered by its row policy, and does every reader account have a
tenant? Shared by reporting step 70 `check` and ct-api's nightly check (app/tenant_check.py),
so the two cannot disagree. Pure SQL text and evaluation; the caller runs the queries.
"""
from __future__ import annotations

from app.metrics.ddl import TENANT_POLICY_NAME, TENANT_SERVICE_USERS

SCOPED_DATABASES = ("ct_master", "ct_metric", "ct_events", "ct_plan")
READER_ROLES = ("ct_powerbi_reader", "ct_app_reader")


def _list(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


# Tables (not views) in the scoped databases that carry tenant_id. Not the `.tmp*` table a
# refreshable view fills during a run: it is swapped in under the target's name, whose
# policy then applies, so a check or step 70 mid-refresh must not ask for a policy on it.
TENANT_TABLES_SQL = (
    "SELECT t.database, t.name FROM system.tables AS t "
    "INNER JOIN system.columns AS c ON c.database = t.database AND c.table = t.name "
    f"WHERE t.database IN ({_list(SCOPED_DATABASES)}) AND c.name = 'tenant_id' "
    "AND t.engine NOT IN ('View', 'MaterializedView', 'Dictionary') "
    "AND NOT startsWith(t.name, '.tmp') "
    "ORDER BY t.database, t.name")

POLICIES_SQL = (f"SELECT database, table FROM system.row_policies "
                f"WHERE short_name = '{TENANT_POLICY_NAME}'")

READERS_SQL = (f"SELECT DISTINCT user_name FROM system.role_grants "
               f"WHERE granted_role_name IN ({_list(READER_ROLES)}) AND user_name != ''")

MAPPED_SQL = "SELECT user FROM ct_admin.tenant_users FINAL WHERE is_deleted = 0"


def evaluate(tables, policies, readers, mapped) -> dict:
    """Each argument is the rows of the query above. Service users read every tenant
    by design, so they are never reported as unmapped."""
    have = {(d, t) for d, t in policies}
    missing = [f"{d}.{t}" for d, t in tables if (d, t) not in have]
    unmapped = sorted({r[0] for r in readers} - {r[0] for r in mapped} - set(TENANT_SERVICE_USERS))
    return {"ok": not missing and not unmapped, "tables_checked": len(tables),
            "missing_policies": missing, "unmapped_readers": unmapped}
