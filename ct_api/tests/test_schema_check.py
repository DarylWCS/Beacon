"""Schema manager Phase 1: registry, check and the read-only API, against a fake ClickHouse
(docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md, Tasks 1.4-1.6)."""
import os
import re

import pytest
from sqlalchemy import select

from app.api.routes.schema import get_client_factory
from app.main import app
from app.models.accumulator import Accumulator
from app.models.atlas import Alert
from app.models.batch_feed import BatchFeed
from app.models.connection import Connection
from app.models.schema import SchemaObject, SchemaObjectState, SchemaTarget
from app.schema import check, introspect, registry

VIEW_FILE = """-- object: ct_reporting.dv_x
-- kind: view
-- min_ch_version: 24.4
-- source: test

-- dv_x: one row per thing.
CREATE OR REPLACE VIEW ct_reporting.dv_x
DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
SELECT tenant_id, a FROM ct_master.v_things;
"""
DB_FILE = "-- object: ct_reporting\n-- kind: database\n\nCREATE DATABASE IF NOT EXISTS ct_reporting;\n"
GRANT_FILE = "-- object: ct_ai\n-- kind: grant\n\nGRANT SELECT ON ct_master.* TO ct_ai;\n"
INVARIANTS = """-- name: always_ok
-- says: nothing
SELECT 'x', 'y' WHERE 0
;

-- name: raw_without_ttl
-- says: no TTL
SELECT 'ct_master.things_raw', 'no TTL on _commit_ts'
;
"""


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path / "clickhouse"
    for rel, text in (("schema/ct_reporting/view/dv_x.sql", VIEW_FILE),
                      ("schema/ct_reporting/database/ct_reporting.sql", DB_FILE),
                      ("schema/ct_master/database/ct_master.sql", DB_FILE.replace("ct_reporting", "ct_master")),
                      ("schema/ct_events/database/ct_events.sql", DB_FILE.replace("ct_reporting", "ct_events")),
                      ("schema/_server/grant/ct_ai.sql", GRANT_FILE),
                      ("schema/invariants.sql", INVARIANTS)):
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("CT_SCHEMA_ROOT", str(base))
    return str(base)


LIVE_VIEW = ("CREATE VIEW ct_reporting.dv_x (`tenant_id` UInt16, `a` String) "
             "DEFINER = default SQL SECURITY DEFINER AS SELECT tenant_id, a FROM ct_master.v_things")


class FakeCH:
    """Answers the queries introspect and check send, from a dict of live objects."""
    user = "default"

    def __init__(self, tables=None, policies=(), grants=(), invariant_rows=None, fail=False):
        self.tables = dict(tables or {})          # (db, name) -> (engine, ddl)
        self.policies = list(policies)
        self.grants = list(grants)
        self.invariant_rows = invariant_rows or {}
        self.fail = fail

    def query(self, sql, params=None):
        if self.fail:
            raise ConnectionError("Read timed out")
        if sql == "SELECT version()":
            return [("26.8.1.521",)]
        if sql == introspect.DATABASES_SQL:
            return sorted({(db, "Replicated", "") for db, _ in self.tables})
        if sql == introspect.TABLES_SQL:
            return [(db, n, e, d) for (db, n), (e, d) in sorted(self.tables.items())]
        if sql == introspect.POLICIES_SQL:
            return self.policies
        if sql == introspect.GRANTS_SQL:
            return self.grants
        if sql == introspect.ROLE_GRANTS_SQL:
            return []
        if sql.startswith("SELECT formatQuery"):
            # ClickHouse prints a view's column list on lines of its own; check.py drops it.
            live = re.sub(r"^(CREATE VIEW \S+) \((.*?)\) ", r"\1\n(\n\2\n)\n", params["b"])
            return [(params["a"], live)]
        if "schema_migrations" in sql:
            raise RuntimeError("UNKNOWN_TABLE")
        if "'ct_master.things_raw'" in sql:
            return self.invariant_rows.get("raw_without_ttl", [])
        if "WHERE 0" in sql:
            return []
        if sql in introspect.SERVER_LISTS.values():
            return []
        raise AssertionError(sql)


def cloud_tables(view_ddl=LIVE_VIEW, extra=False):
    t = {("ct_reporting", "dv_x"): ("View", view_ddl),
         ("ct_master", "things_current"): ("SharedReplacingMergeTree", "CREATE TABLE ct_master.things_current (a String) ENGINE = SharedReplacingMergeTree('/p', '{replica}', v) ORDER BY a"),
         ("ct_master", "v_things"): ("View", "CREATE VIEW ct_master.v_things AS SELECT 1")}
    if extra:
        t[("ct_master", "old_snapshot")] = ("MergeTree", "CREATE TABLE ct_master.old_snapshot (a String) ENGINE = MergeTree ORDER BY a")
    return t


async def _seed(db, *, feed=True):
    db.add(Connection(id="c-cloud", name="Clickhouse-Cloud", conn_type="clickhouse",
                      params={"host": "cloud", "port": "8443", "user": "default"}))
    db.add(Connection(id="c-local", name="clickhouse-local", conn_type="clickhouse",
                      params={"host": "clickhouse", "port": "8123", "user": "ct"}))
    if feed:
        db.add(BatchFeed(id="f1", name="things", source_type="db2", source_config={},
                         target_type="clickhouse", target_schema="ct_master", target_table="things",
                         load_mode="cdc", enabled=True, keep_history=False,
                         primary_key_columns=["a"], target_connection_id="c-cloud"))
    await db.commit()


# ------------------------------------------------------------------ registry

def test_hand_objects_and_header(root):
    objs = {w.id: w for w in registry.hand_objects(root)}
    assert set(objs) == {"view:ct_reporting.dv_x", "database:ct_reporting.ct_reporting",
                         "database:ct_master.ct_master", "database:ct_events.ct_events",
                         "grant:_server.ct_ai"}
    v = objs["view:ct_reporting.dv_x"]
    assert v.min_ch_version == "24.4" and v.ddl_file == "clickhouse/schema/ct_reporting/view/dv_x.sql"


async def test_sync_registers_hand_and_generated_and_retires(root, db_session):
    await _seed(db_session)
    db_session.add(Accumulator(id="picks", display_name="Picks", type="COUNT", build_status="live",
                               built_mode="preagg", source_kind="view", source_view="dv_x",
                               time_column="t"))
    await db_session.commit()
    counts = await registry.sync(db_session)
    ids = set((await db_session.execute(select(SchemaObject.id))).scalars())
    assert {"view:ct_reporting.dv_x", "table:ct_master.things_current", "view:ct_master.v_things",
            "view:ct_reporting.rv_things", "view:ct_reporting.kv_picks", "table:ct_metric.agg_picks",
            "materialized_view:ct_metric.agg_picks_mv", "view:ct_reporting.kv__catalog",
            "row_policy:ct_master.tenant_scope@things_current",
            "row_policy:ct_metric.tenant_scope@agg_picks"} <= ids
    # keep_history is off for this feed: no history objects
    assert "table:ct_master.things_raw" not in ids and "view:ct_reporting.rh_things" not in ids
    dv = await db_session.get(SchemaObject, "view:ct_reporting.dv_x")
    assert "database:ct_reporting.ct_reporting" in dv.depends_on
    assert dv.layer == "reporting" and dv.origin == "hand"
    assert counts["added"] == len(ids)

    feed = await db_session.get(BatchFeed, "f1")
    feed.enabled = False
    await db_session.commit()
    counts = await registry.sync(db_session)
    assert counts["retired"] == 4          # current, v_, rv_, the policy
    assert (await db_session.get(SchemaObject, "view:ct_master.v_things")).retired_at is not None


def test_invariants_file(root):
    invs = check.load_invariants(root)
    assert [i.name for i in invs] == ["always_ok", "raw_without_ttl"]
    assert invs[1].says == "no TTL" and invs[1].sql.startswith("SELECT 'ct_master.things_raw'")


def test_repo_invariants_parse():
    repo_root = os.path.join(os.path.dirname(__file__), "..", "..", "clickhouse")
    names = [i.name for i in check.load_invariants(repo_root)]
    assert "raw_without_ttl" in names and "tenant_table_without_policy" in names


# ------------------------------------------------------------------ check

async def _target(db, *, reference=True, conn="c-cloud", name="Cloud"):
    t = SchemaTarget(connection_id=conn, name=name, environment="test", is_reference=reference)
    db.add(t)
    await db.commit()
    return t


async def test_first_check_on_reference_is_the_baseline(root, db_session):
    await _seed(db_session)
    await registry.sync(db_session)
    t = await _target(db_session)
    ch = FakeCH(cloud_tables(extra=True), invariant_rows={"raw_without_ttl": [("ct_master.things_raw", "no TTL")]})
    summary = await check.run_check(db_session, t, ch)

    assert summary["drifted_hand"] == [] and summary["drifted_generated"] == []
    assert "table:ct_master.old_snapshot" in summary["extra"]
    assert "view:ct_reporting.rv_things" in summary["missing"]
    failing = [i["name"] for i in summary["invariants"] if not i["ok"]]
    assert failing == ["raw_without_ttl"]
    state = await db_session.get(SchemaObjectState, (t.id, "view:ct_reporting.dv_x"))
    assert state.status == "ok" and state.file_match is True
    assert t.ch_version == "26.8.1.521" and summary["ledger"] is None
    alert = await db_session.get(Alert, check.alert_id(t))
    assert alert is not None and "Cloud" in alert.title


async def test_hand_edit_is_drift_the_next_time(root, db_session):
    await _seed(db_session, feed=False)
    await registry.sync(db_session)
    t = await _target(db_session)
    await check.run_check(db_session, t, FakeCH(cloud_tables()))
    edited = LIVE_VIEW + " WHERE a != ''"
    summary = await check.run_check(db_session, t, FakeCH(cloud_tables(view_ddl=edited)))
    assert summary["drifted_hand"] == ["view:ct_reporting.dv_x"]
    state = await db_session.get(SchemaObjectState, (t.id, "view:ct_reporting.dv_x"))
    assert state.status == "drifted" and state.file_match is False
    assert state.live_ddl_hash != state.expected_ddl_hash


async def test_other_target_compares_with_reference(root, db_session):
    await _seed(db_session, feed=False)
    await registry.sync(db_session)
    cloud = await _target(db_session)
    local = await _target(db_session, reference=False, conn="c-local", name="Local")
    await check.run_check(db_session, cloud, FakeCH(cloud_tables()))
    different = LIVE_VIEW.replace("SELECT tenant_id, a", "SELECT tenant_id, a, 1 AS b")
    ch = FakeCH(cloud_tables(view_ddl=different))
    ch.user = "ct"
    summary = await check.run_check(db_session, local, ch)
    assert summary["drifted_hand"] == ["view:ct_reporting.dv_x"]


async def test_passing_check_clears_alert(root, db_session):
    await _seed(db_session, feed=False)
    await registry.sync(db_session)
    t = await _target(db_session)
    await check.run_check(db_session, t, FakeCH(cloud_tables(extra=True)))
    assert await db_session.get(Alert, check.alert_id(t)) is not None
    grants = [("ct_ai", "SELECT", "ct_master", None, None, 0, 0)]
    # No feed in this test, so only the hand view and the support views belong there.
    tables = {("ct_reporting", "dv_x"): ("View", LIVE_VIEW)}
    for v in registry.SUPPORT_VIEWS:
        tables[("ct_reporting", v)] = ("View", f"CREATE VIEW ct_reporting.{v} AS SELECT 1")
    for db, name, _, _ in registry.SERVICE_TABLES:
        tables[(db, name)] = ("MergeTree", f"CREATE TABLE {db}.{name} (a UInt8) ENGINE = MergeTree ORDER BY a")
    policies = [("tenant_scope", "ct_events", "events", "tenant_id = 1", 0, 0, ["default"], [])]
    summary = await check.run_check(db_session, t, FakeCH(tables, policies=policies, grants=grants))
    assert summary["ok_overall"], summary
    assert await db_session.get(Alert, check.alert_id(t)) is None


async def test_unreachable_server_is_reported(root, db_session):
    await _seed(db_session, feed=False)
    await registry.sync(db_session)
    t = await _target(db_session)
    summary = await check.run_check(db_session, t, FakeCH(fail=True))
    assert summary == {"ok_overall": False, "error": "Read timed out"}
    alert = await db_session.get(Alert, check.alert_id(t))
    assert alert.sev == "high" and "could not run" in alert.title


# ------------------------------------------------------------------ API

@pytest.fixture
def fake_factory():
    holder = {"ch": FakeCH(cloud_tables())}

    async def factory(db, target):
        return holder["ch"]
    app.dependency_overrides[get_client_factory] = lambda: factory
    return holder


async def test_api_targets_check_objects(root, client, db_session, fake_factory):
    from app.api.routes.schema import get_session_factory

    class _Ctx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *a):
            return False
    app.dependency_overrides[get_session_factory] = lambda: (lambda: _Ctx())

    await _seed(db_session)
    sugg = (await client.get("/api/v1/schema/target-suggestions")).json()
    assert {s["name"] for s in sugg} == {"Clickhouse-Cloud", "clickhouse-local"}

    r = await client.post("/api/v1/schema/targets", json={"connection_id": "c-cloud", "environment": "test"})
    assert r.status_code == 201, r.text
    cloud = r.json()
    assert cloud["is_reference"] and cloud["ch_version"] == "26.8.1.521"
    r = await client.post("/api/v1/schema/targets", json={"connection_id": "c-local", "environment": "development"})
    assert r.status_code == 201 and not r.json()["is_reference"]
    assert (await client.post("/api/v1/schema/targets",
                              json={"connection_id": "c-cloud", "environment": "test"})).status_code == 409
    assert (await client.post("/api/v1/schema/targets",
                              json={"connection_id": "c-x", "environment": "test"})).status_code == 422

    r = await client.post(f"/api/v1/schema/targets/{cloud['id']}/check")
    assert r.status_code == 200, r.text
    assert "view:ct_reporting.rv_things" in r.json()["missing"]

    objs = (await client.get("/api/v1/schema/objects", params={"target": cloud["id"], "status": "missing"})).json()
    assert "view:ct_reporting.rv_things" in {o["id"] for o in objs}
    one = (await client.get("/api/v1/schema/objects/view:ct_reporting.dv_x")).json()
    assert one["ddl"].startswith("-- object: ct_reporting.dv_x")
    assert one["targets"][0]["status"] == "ok"
    runs = (await client.get(f"/api/v1/schema/targets/{cloud['id']}/runs")).json()
    assert runs[0]["kind"] == "check" and "registry:" in runs[0]["output"]

    r = await client.put(f"/api/v1/schema/targets/{cloud['id']}", json={"environment": "nope"})
    assert r.status_code == 422
    assert (await client.delete(f"/api/v1/schema/targets/{cloud['id']}")).status_code == 204


# ------------------------------------------------------------------ the repo's own files

REPO_CLICKHOUSE = os.path.join(os.path.dirname(__file__), "..", "..", "clickhouse")


def test_refresh_tmp_tables_are_not_read():
    """A refreshable view's `.tmp.inner_id.<uuid>` table exists only during a run; a check
    that caught one reported it as extra (Cloud, 21 Oct 2026)."""
    assert "NOT startsWith(name, '.tmp')" in introspect.TABLES_SQL
    assert "NOT startsWith(name, '.inner')" in introspect.TABLES_SQL
    # ...nor asked for a tenant policy: the invariant flagged two on Cloud, 6 Nov 2026.
    inv = {i.name: i for i in check.load_invariants(REPO_CLICKHOUSE)}
    assert "NOT startsWith(t.name, '.tmp')" in inv["tenant_table_without_policy"].sql


@pytest.mark.parametrize("live,want", [
    # formatQuery's layout of a refreshable MV: REFRESH on its own line, TO at its end
    ("CREATE MATERIALIZED VIEW m.v\nREFRESH EVERY 1 HOUR SETTINGS refresh_retries = 3 TO m.t\n"
     "(\n    `a` UInt8,\n    `b` String\n)\nDEFINER = default SQL SECURITY DEFINER\nAS SELECT 1",
     "CREATE MATERIALIZED VIEW m.v\nREFRESH EVERY 1 HOUR SETTINGS refresh_retries = 3 TO m.t\n"
     "DEFINER = default SQL SECURITY DEFINER\nAS SELECT 1"),
    ("CREATE MATERIALIZED VIEW m.v TO m.t\n(\n    `a` UInt8\n)\nAS SELECT 1",
     "CREATE MATERIALIZED VIEW m.v TO m.t\nAS SELECT 1"),
    ("CREATE VIEW m.v\n(\n    `a` UInt8\n)\nAS SELECT 1", "CREATE VIEW m.v\nAS SELECT 1"),
])
def test_view_column_list_is_taken_off(live, want):
    """pallet_eod_mv and agg_putaway_by_receipt_mv never matched their files: the pattern
    wanted REFRESH on the CREATE line (6 Nov 2026)."""
    assert check._VIEW_COLUMNS.sub(r"\1\n", live) == want


def test_repo_hand_files_name_themselves():
    objs = registry.hand_objects(REPO_CLICKHOUSE)
    assert len(objs) >= 70
    for w in objs:
        head = registry.parse_header(w.text)
        qualified = w.name if w.database == registry.SERVER else f"{w.database}.{w.name}"
        assert head.get("object") == qualified and head.get("kind") == w.kind, w.ddl_file
        assert registry.statements_of(w.text).endswith(";"), w.ddl_file


def test_plan_table_files_match_ct_api_ddl():
    """ct-api still ensures the ct_plan tables at startup; its DDL and the files must agree."""
    from app.budgets import ddl as budget_ddl
    from app.metrics import support_ddl
    from app.parameters import ddl as parameter_ddl
    wanted = {"budget_values": budget_ddl.TABLE_DDL, "parameter_values": parameter_ddl.TABLE_DDL,
              "measure_catalog": support_ddl.CATALOG_DDL,
              "metric_thresholds": support_ddl.THRESHOLDS_DDL,
              "metric_definitions": support_ddl.DEFINITIONS_DDL,
              "metric_sync_log": support_ddl.LOG_DDL}
    for name, ddl_text in wanted.items():
        text = registry.read_hand_file(f"clickhouse/schema/ct_plan/table/{name}.sql", REPO_CLICKHOUSE)
        assert registry.statements_of(text).rstrip(";") == ddl_text.strip().rstrip(";"), name


def test_metric_support_tables_carry_no_semicolon_in_a_comment():
    """Houseplant splits a migration on every `;`, one inside a string included
    (clickhouse/ch/README.md), and these statements all go into one migration."""
    from app.metrics import support_ddl
    for sql in support_ddl.ensure_statements():
        assert ";" not in sql, sql[:80]


def test_only_the_thresholds_table_is_policed_in_ct_plan():
    """measure_catalog, metric_definitions and metric_sync_log hold no tenant's data, so
    no policy is wanted on them; metric_thresholds does, and keeps tenant_id 0 visible to
    everyone."""
    from app.metrics.ddl import build_tenant_policy_ddl
    assert ("ct_plan", "measure_catalog") in registry.UNTENANTED_TABLES
    assert ("ct_plan", "metric_definitions") in registry.UNTENANTED_TABLES
    assert ("ct_plan", "metric_sync_log") in registry.UNTENANTED_TABLES
    assert ("ct_plan", "metric_thresholds") not in registry.UNTENANTED_TABLES
    assert "OR tenant_id = 0 OR" in build_tenant_policy_ddl("ct_plan.metric_thresholds")
    assert "OR tenant_id = 0 OR" not in build_tenant_policy_ddl("ct_plan.budget_values")


async def test_hash_of_an_older_format_is_a_new_baseline(root, db_session):
    await _seed(db_session, feed=False)
    await registry.sync(db_session)
    t = await _target(db_session)
    await check.run_check(db_session, t, FakeCH(cloud_tables()))
    state = await db_session.get(SchemaObjectState, (t.id, "view:ct_reporting.dv_x"))
    state.expected_ddl_hash = "0123456789abcdef"          # written before HASH_FORMAT existed
    await db_session.commit()
    summary = await check.run_check(db_session, t, FakeCH(cloud_tables()))
    assert summary["drifted_hand"] == []
    state = await db_session.get(SchemaObjectState, (t.id, "view:ct_reporting.dv_x"))
    assert state.expected_ddl_hash.startswith("2:")
