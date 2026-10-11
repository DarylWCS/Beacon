"""Phase 0 spike: do currentUser() and row policies see the *reader* through
SQL SECURITY DEFINER views on ClickHouse Cloud? And does the query cache keep tenants apart?

Creates the spike_tenancy database and spike_* users on the Clickhouse-Cloud connection,
runs the checks, prints the results and drops everything (also at the start, in case a
previous run died). Needs ct-api on localhost:8001 and CT_INTERNAL_TOKEN in the repo .env.

    python scripts/clickhouse/spike_tenancy_definer_views.py

Results and the decision they led to: section 6 of
docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md
"""
import json
import pathlib
import secrets
import urllib.request

import clickhouse_connect

ROOT = pathlib.Path(__file__).resolve().parents[2]
env = dict(l.split("=", 1) for l in (ROOT / ".env").read_text().splitlines() if "=" in l and not l.startswith("#"))
req = urllib.request.Request(
    "http://localhost:8001/api/v1/connections/by-name/Clickhouse-Cloud/resolved",
    headers={"X-Internal-Token": env["CT_INTERNAL_TOKEN"].strip()})
conn = json.load(urllib.request.urlopen(req))
p = {**(conn.get("params") or {}), **(conn.get("secrets") or {})}
HOST, PORT = p["host"], int(p.get("port", 8443))
ADMIN_USER, ADMIN_PW = p.get("username") or p.get("user"), p["password"]
DB = "spike_tenancy"
USERS = {u: secrets.token_urlsafe(24) + "aA1!" for u in ("spike_definer", "spike_reader_t1", "spike_reader_t2")}


def client(user, pw):
    return clickhouse_connect.get_client(host=HOST, port=PORT, username=user, password=pw, secure=True)


admin = client(ADMIN_USER, ADMIN_PW)
results = {}


def run(label, user, sql, **settings):
    try:
        rows = client(user, USERS[user]).query(sql, settings=settings or None).result_rows
        results[f"{label} [{user}]"] = rows
    except Exception as e:
        results[f"{label} [{user}]"] = f"ERROR: {str(e).splitlines()[0][:220]}"


def setup():
    a = admin.command
    a(f"CREATE DATABASE {DB}")
    for t in ("facts", "facts_rp", "facts_rp_cu"):
        a(f"CREATE TABLE {DB}.{t} (tenant_id UInt16, company_code String, v Int64) ENGINE = MergeTree ORDER BY tenant_id")
        a(f"INSERT INTO {DB}.{t} VALUES (1,'01',10),(1,'02',20),(2,'A1',100),(2,'A2',200),(2,'A3',300)")
    a(f"CREATE TABLE {DB}.user_tenant (user String, tenant_id UInt16) ENGINE = MergeTree ORDER BY user")
    a(f"INSERT INTO {DB}.user_tenant VALUES ('spike_reader_t1',1),('spike_reader_t2',2)")
    for u, pw in USERS.items():
        a(f"CREATE USER {u} IDENTIFIED WITH sha256_password BY '{pw}'")
    a(f"GRANT SELECT ON {DB}.* TO spike_definer")

    # Definer views
    a(f"CREATE VIEW {DB}.v_whoami DEFINER = spike_definer SQL SECURITY DEFINER AS SELECT currentUser() AS cu")
    a(f"CREATE VIEW {DB}.v_pred DEFINER = spike_definer SQL SECURITY DEFINER AS "
      f"SELECT tenant_id, sum(v) AS s, count() AS n FROM {DB}.facts "
      f"WHERE tenant_id IN (SELECT tenant_id FROM {DB}.user_tenant WHERE user = currentUser()) GROUP BY tenant_id")
    a(f"CREATE VIEW {DB}.v_pred_outer DEFINER = spike_definer SQL SECURITY DEFINER AS SELECT * FROM {DB}.v_pred")
    # Row policy keyed on the role/user the policy is granted TO
    a(f"CREATE VIEW {DB}.v_rp DEFINER = spike_definer SQL SECURITY DEFINER AS "
      f"SELECT tenant_id, sum(v) AS s, count() AS n FROM {DB}.facts_rp GROUP BY tenant_id")
    a(f"CREATE ROW POLICY spike_rp_t1 ON {DB}.facts_rp USING tenant_id = 1 TO spike_reader_t1")
    a(f"CREATE ROW POLICY spike_rp_t2 ON {DB}.facts_rp USING tenant_id = 2 TO spike_reader_t2")
    # Row policy keyed on currentUser(), applied to everyone
    a(f"CREATE VIEW {DB}.v_rp_cu DEFINER = spike_definer SQL SECURITY DEFINER AS "
      f"SELECT tenant_id, sum(v) AS s, count() AS n FROM {DB}.facts_rp_cu GROUP BY tenant_id")
    a(f"CREATE ROW POLICY spike_rp_cu ON {DB}.facts_rp_cu USING "
      f"tenant_id IN (SELECT tenant_id FROM {DB}.user_tenant WHERE user = currentUser()) TO ALL")
    # Invoker control: readers granted the table directly
    a(f"CREATE VIEW {DB}.v_inv SQL SECURITY INVOKER AS "
      f"SELECT tenant_id, sum(v) AS s, count() AS n FROM {DB}.facts_rp GROUP BY tenant_id")

    for r in ("spike_reader_t1", "spike_reader_t2"):
        for v in ("v_whoami", "v_pred", "v_pred_outer", "v_rp", "v_rp_cu", "v_inv"):
            a(f"GRANT SELECT ON {DB}.{v} TO {r}")
        a(f"GRANT SELECT ON {DB}.facts_rp TO {r}")   # for the invoker control only


def checks():
    results["server version"] = admin.query("SELECT version()").result_rows
    for r in ("spike_reader_t1", "spike_reader_t2"):
        run("A currentUser() inside definer view", r, f"SELECT cu FROM {DB}.v_whoami")
        run("B currentUser() predicate in definer view", r, f"SELECT * FROM {DB}.v_pred ORDER BY tenant_id")
        run("C same, definer view over definer view", r, f"SELECT * FROM {DB}.v_pred_outer ORDER BY tenant_id")
        run("D row policy TO reader, via definer view", r, f"SELECT * FROM {DB}.v_rp ORDER BY tenant_id")
        run("E row policy on currentUser() TO ALL, via definer view", r, f"SELECT * FROM {DB}.v_rp_cu ORDER BY tenant_id")
        run("F control: row policy TO reader, invoker view", r, f"SELECT * FROM {DB}.v_inv ORDER BY tenant_id")
        run("G reader cannot read base table without grant", r, f"SELECT count() FROM {DB}.facts")
    # Query cache shared between users (sql.py uses share_between_users = 1)
    qc = dict(use_query_cache=1, query_cache_share_between_users=1, query_cache_ttl=60)
    q = f"SELECT * FROM {DB}.v_pred ORDER BY tenant_id"
    run("H1 shared query cache, t1 first", "spike_reader_t1", q, **qc)
    run("H2 shared query cache, t2 second", "spike_reader_t2", q, **qc)
    q2 = f"SELECT * FROM {DB}.v_rp ORDER BY tenant_id"
    run("H3 shared cache + row policy, t1 first", "spike_reader_t1", q2, **qc)
    run("H4 shared cache + row policy, t2 second", "spike_reader_t2", q2, **qc)
    q3 = f"SELECT * FROM {DB}.v_rp_cu ORDER BY tenant_id"
    run("H5 shared cache + currentUser() row policy, t1 first", "spike_reader_t1", q3, **qc)
    run("H6 shared cache + currentUser() row policy, t2 second", "spike_reader_t2", q3, **qc)
    q4 = f"SELECT * FROM {DB}.v_pred_outer ORDER BY tenant_id"
    pu = dict(use_query_cache=1, query_cache_share_between_users=0, query_cache_ttl=60)
    run("H7 per-user cache + predicate view, t1 first", "spike_reader_t1", q4, **pu)
    run("H8 per-user cache + predicate view, t2 second", "spike_reader_t2", q4, **pu)
    run("H9 per-user cache, t1 again (cache hit)", "spike_reader_t1", q4, **pu)

    def runp(label, t):
        try:
            rows = client("spike_definer", USERS["spike_definer"]).query(
                f"SELECT tenant_id, sum(v) FROM {DB}.facts WHERE tenant_id = {{t:UInt16}} GROUP BY tenant_id",
                parameters={"t": t}, settings=qc).result_rows
            results[label] = rows
        except Exception as e:
            results[label] = f"ERROR: {str(e).splitlines()[0][:220]}"
    runp("P1 one user, cache, bound tenant=1", 1)
    runp("P2 one user, cache, bound tenant=2", 2)


def cleanup():
    for stmt in [f"DROP DATABASE IF EXISTS {DB} SYNC",
                 *(f"DROP ROW POLICY IF EXISTS {n} ON {DB}.{t}" for n, t in
                   (("spike_rp_t1", "facts_rp"), ("spike_rp_t2", "facts_rp"), ("spike_rp_cu", "facts_rp_cu"))),
                 *(f"DROP USER IF EXISTS {u}" for u in USERS)]:
        try:
            admin.command(stmt)
        except Exception as e:
            print("cleanup:", stmt, "->", str(e).splitlines()[0][:150])
    left = admin.query("SELECT name FROM system.users WHERE name LIKE 'spike_%' "
                       "UNION ALL SELECT name FROM system.databases WHERE name = 'spike_tenancy' "
                       "UNION ALL SELECT short_name FROM system.row_policies WHERE short_name LIKE 'spike_%'").result_rows
    print("leftovers after cleanup:", left)


try:
    cleanup()   # in case a previous run died
    setup()
    checks()
finally:
    for k, v in results.items():
        print(f"{k}: {v}")
    cleanup()
