"""Limit direct readers of ct_reporting (Power BI, analysts) to their own tenant.

WHAT THIS BUILDS (tenancy phase 4)

    ct_admin.tenant_users       ClickHouse user -> tenant_id, written by ct-api from its
                                tenant reader registry (/api/v1/tenants/readers)
    ct_admin.tenant_of_user     dictionary over it, looked up by currentUser()
    tenant_scope row policies   one per table that carries tenant_id in ct_master,
                                ct_metric, ct_events and ct_plan (budgets, 2026-10-16)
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
                                                   # (ct-api runs the same check nightly and
                                                   # raises a Beacon alert on a gap)

Run `admin`, register the reader accounts in ct-api, then `policies`. Since the schema
manager's Phase 3 (2026-10-20) `policies --apply` asks ct-api to apply them
(POST /api/v1/schema/generated/tenant-policies/apply) and needs no ClickHouse password,
and saving a cdc feed applies its own tables' policies, so a new replica feed no longer
waits for this step. `check` lists any table still without one.

Design: docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md
"""

import argparse
import os
import sys

import clickhouse_connect

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "ct_api"))
from app.metrics import tenant_scope  # noqa: E402
from app.metrics.ddl import TENANT_POLICY_NAME, build_tenant_policy_ddl  # noqa: E402

CH = dict(
    # The Cloud service every cdc feed targets, as in step 10. The password has no default.
    host=os.getenv("CLICKHOUSE_HOST", "eel0w2zdr2.eu-west-2.aws.clickhouse.cloud"),
    port=int(os.getenv("CLICKHOUSE_PORT", "8443")),
    username=os.getenv("CLICKHOUSE_USER", "default"),
    password=os.getenv("CLICKHOUSE_PASSWORD"),
    secure=os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true",
)

READER_ROLES = tenant_scope.READER_ROLES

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
    # The measure builder creates the policy for every agg_ table it builds. It uses
    # CREATE ROW POLICY OR REPLACE, which needs DROP ROW POLICY too, even when no policy
    # exists yet (ClickHouse 26.6, Cloud, 16 Oct 2026); without it no pre-aggregated
    # measure can be built.
    "GRANT CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_metric.* TO ct_metric_builder",
    # ...and for ct_plan.budget_values, which ct-api creates on startup (app/budgets/ddl.py).
    "GRANT CREATE ROW POLICY, ALTER ROW POLICY, DROP ROW POLICY ON ct_plan.* TO ct_metric_builder",

    "CREATE SETTINGS PROFILE OR REPLACE ct_tenant_reader\n"
    "SETTINGS query_cache_share_between_users = 0 CONST\n"
    f"TO {', '.join(READER_ROLES)}",
]


def client():
    if not CH["password"]:
        sys.exit("CLICKHOUSE_PASSWORD is not set. Set it to the Clickhouse-Cloud password before running.")
    return clickhouse_connect.get_client(**CH)


def policies_through_api() -> int:
    import json
    import urllib.request
    api = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
    req = urllib.request.Request(f"{api}/schema/generated/tenant-policies/apply", method="POST")
    with urllib.request.urlopen(req, timeout=900) as r:
        result = json.load(r)
    print(f"applied {result['policies']} tenant_scope policies through ct-api (recorded for the schema check)")
    return 0


def tenant_tables(ch) -> list[str]:
    """Every table (not view) in the scoped databases that has a tenant_id column."""
    rows = ch.query(tenant_scope.TENANT_TABLES_SQL).result_rows
    return [f"{d}.{t}" for d, t in rows]


def policy_sql(ch) -> list[str]:
    return [build_tenant_policy_ddl(t) for t in tenant_tables(ch)]


def rollback_sql(ch) -> list[str]:
    rows = ch.query("SELECT database, table FROM system.row_policies WHERE short_name = %(n)s ORDER BY 1, 2",
                    parameters={"n": TENANT_POLICY_NAME}).result_rows
    return [f"DROP ROW POLICY IF EXISTS {TENANT_POLICY_NAME} ON {d}.{t}" for d, t in rows]


def check(ch) -> int:
    """Same queries and rules as ct-api's nightly check (app/metrics/tenant_scope.py)."""
    rows = [ch.query(sql).result_rows for sql in (
        tenant_scope.TENANT_TABLES_SQL, tenant_scope.POLICIES_SQL,
        tenant_scope.READERS_SQL, tenant_scope.MAPPED_SQL)]
    result = tenant_scope.evaluate(*rows)
    print(f"tables checked: {result['tables_checked']}")
    print(f"tables without a {TENANT_POLICY_NAME} policy: {len(result['missing_policies'])}")
    for t in result["missing_policies"]:
        print("   ", t)
    print(f"reader accounts with no tenant (they read nothing): {result['unmapped_readers'] or 'none'}")
    return 0 if result["ok"] else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=("admin", "policies", "rollback", "check"))
    ap.add_argument("--apply", action="store_true", help="run the SQL instead of printing it")
    args = ap.parse_args()
    if args.what == "policies" and args.apply:
        return policies_through_api()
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
