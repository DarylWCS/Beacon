"""Limit direct readers of ct_reporting (Power BI, analysts) to their own tenant.

WHAT THIS BUILDS (tenancy phase 4)

    ct_admin.tenant_users       ClickHouse user -> tenant_id, written by ct-api from its
                                tenant reader registry (/api/v1/tenants/readers)
    ct_admin.tenant_of_user     dictionary over it, looked up by currentUser()
    tenant_scope row policies   one per table that carries tenant_id in ct_master,
                                ct_metric and ct_events
    ct_tenant_reader profile    pins query_cache_share_between_users = 0 for the reader
                                roles: a shared cache entry is served to another user
                                whatever their row policy (phase 0 spike, H2/H6). ct-api
                                does not share its entries either (app/metrics/sql.py):
                                a reader with sharing off is still served an entry
                                another user shared (rehearsal, 2026-10-11)

HOW THE POLICY WORKS

A row policy is matched against a SQL SECURITY DEFINER view's definer, but currentUser()
inside it is the person reading (phase 0 spike, checks A and D). Background work
(refreshable views filling agg_ tables, dictionary loads) runs with currentUser() = '',
which is on the service list; without it every agg_ table and label dictionary would
load empty (rehearsal, 2026-10-11). So each policy applies
TO the definers of the ct_reporting views (default, ct_metric_builder) and its condition
looks the reader up: service users and the SQL console read every tenant, a mapped user
reads their tenant, anyone else reads nothing. Users reading tables directly (backups,
Cloud operators, the assistant's own grants) are not subject to it. The policy text
comes from ct_api/app/metrics/ddl.py, which the measure builder also uses for every
ct_metric.agg_ table it creates.

USAGE (each prints the SQL; add --apply to run it)

    python reporting_70_tenant_scope.py admin      # ct_admin, dictionary, grants, profile
    python reporting_70_tenant_scope.py policies   # a policy on every tenant table
    python reporting_70_tenant_scope.py rollback   # drop every tenant_scope policy
    python reporting_70_tenant_scope.py check      # tables without a policy, unmapped readers

Run `admin`, register the reader accounts in ct-api, then `policies`. A table created
later (a new replica feed) has no policy until `policies` runs again; `check` lists it.

Design: docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md
"""

import argparse
import os
import sys

import clickhouse_connect

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "ct_api"))
from app.metrics.ddl import TENANT_POLICY_NAME, TENANT_SERVICE_USERS, build_tenant_policy_ddl  # noqa: E402

CH = dict(
    # The Cloud service every cdc feed targets, as in step 10. The password has no default.
    host=os.getenv("CLICKHOUSE_HOST", "eel0w2zdr2.eu-west-2.aws.clickhouse.cloud"),
    port=int(os.getenv("CLICKHOUSE_PORT", "8443")),
    username=os.getenv("CLICKHOUSE_USER", "default"),
    password=os.environ["CLICKHOUSE_PASSWORD"] if "CLICKHOUSE_PASSWORD" in os.environ
        else sys.exit("CLICKHOUSE_PASSWORD is not set. Set it to the Clickhouse-Cloud password before running."),
    secure=os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true",
)

SCOPED_DATABASES = ("ct_master", "ct_metric", "ct_events")
READER_ROLES = ("ct_powerbi_reader", "ct_app_reader")

ADMIN_SQL = [
    "CREATE DATABASE IF NOT EXISTS ct_admin "
    "COMMENT 'Tenant registry copies for row policies; written by ct-api'",

    # ReplacingMergeTree with is_deleted: ct-api writes a new version per change, so the
    # mapping is never empty mid-update.
    "CREATE TABLE IF NOT EXISTS ct_admin.tenant_users\n"
    "(user String, tenant_id UInt16, version DateTime64(3), is_deleted UInt8)\n"
    "ENGINE = ReplacingMergeTree(version, is_deleted) ORDER BY user",

    "CREATE OR REPLACE DICTIONARY ct_admin.tenant_of_user\n"
    "(user String, tenant_id UInt16)\n"
    "PRIMARY KEY user\n"
    "SOURCE(CLICKHOUSE(QUERY 'SELECT user, tenant_id FROM ct_admin.tenant_users FINAL WHERE is_deleted = 0'))\n"
    "LAYOUT(COMPLEX_KEY_HASHED())\n"
    "LIFETIME(MIN 30 MAX 60)",

    # The policy condition runs dictGet as the definer it applies to.
    "GRANT dictGet ON ct_admin.tenant_of_user TO ct_metric_builder",
    # The measure builder creates the policy for every agg_ table it builds.
    "GRANT CREATE ROW POLICY, ALTER ROW POLICY ON ct_metric.* TO ct_metric_builder",

    "CREATE SETTINGS PROFILE OR REPLACE ct_tenant_reader\n"
    "SETTINGS query_cache_share_between_users = 0 CONST\n"
    f"TO {', '.join(READER_ROLES)}",
]


def client():
    return clickhouse_connect.get_client(**CH)


def tenant_tables(ch) -> list[str]:
    """Every table (not view) in the scoped databases that has a tenant_id column."""
    rows = ch.query(
        "SELECT t.database, t.name FROM system.tables AS t "
        "INNER JOIN system.columns AS c ON c.database = t.database AND c.table = t.name "
        "WHERE t.database IN %(dbs)s AND c.name = 'tenant_id' "
        "AND t.engine NOT IN ('View', 'MaterializedView', 'Dictionary') "
        "ORDER BY t.database, t.name",
        parameters={"dbs": SCOPED_DATABASES}).result_rows
    return [f"{d}.{t}" for d, t in rows]


def policy_sql(ch) -> list[str]:
    return [build_tenant_policy_ddl(t) for t in tenant_tables(ch)]


def rollback_sql(ch) -> list[str]:
    rows = ch.query("SELECT database, table FROM system.row_policies WHERE short_name = %(n)s ORDER BY 1, 2",
                    parameters={"n": TENANT_POLICY_NAME}).result_rows
    return [f"DROP ROW POLICY IF EXISTS {TENANT_POLICY_NAME} ON {d}.{t}" for d, t in rows]


def check(ch) -> int:
    have = {(d, t) for d, t in ch.query(
        "SELECT database, table FROM system.row_policies WHERE short_name = %(n)s",
        parameters={"n": TENANT_POLICY_NAME}).result_rows}
    missing = [t for t in tenant_tables(ch) if tuple(t.split(".", 1)) not in have]
    readers = [r[0] for r in ch.query(
        "SELECT DISTINCT user_name FROM system.role_grants WHERE granted_role_name IN %(r)s AND user_name != ''",
        parameters={"r": READER_ROLES}).result_rows]
    mapped = {r[0] for r in ch.query(
        "SELECT user FROM ct_admin.tenant_users FINAL WHERE is_deleted = 0").result_rows}
    unmapped = sorted(set(readers) - mapped - set(TENANT_SERVICE_USERS))   # service users read all
    print(f"tables without a {TENANT_POLICY_NAME} policy: {len(missing)}")
    for t in missing:
        print("   ", t)
    print(f"reader accounts with no tenant (they read nothing): {unmapped or 'none'}")
    return 1 if missing or unmapped else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=("admin", "policies", "rollback", "check"))
    ap.add_argument("--apply", action="store_true", help="run the SQL instead of printing it")
    args = ap.parse_args()
    ch = client()
    if args.what == "check":
        return check(ch)
    statements = {"admin": lambda: ADMIN_SQL, "policies": lambda: policy_sql(ch),
                  "rollback": lambda: rollback_sql(ch)}[args.what]()
    if not args.apply:
        for s in statements:
            print(s + ";\n")
        print(f"-- {len(statements)} statements; nothing applied (add --apply)")
        return 0
    failed = 0
    for s in statements:
        try:
            ch.command(s)
        except Exception as e:  # noqa: BLE001 -- report every failure, keep going
            failed += 1
            print(f"FAILED: {s.splitlines()[0][:120]}\n    {str(e).splitlines()[0][:300]}")
    print(f"applied {len(statements) - failed} of {len(statements)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
