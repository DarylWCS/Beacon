"""Schema manager Phase 2: migration files, proposals, the Houseplant runner and the change
workflow (docs/superpowers/plans/2026-10-19-clickhouse-schema-manager.md, Tasks 2.1-2.6).
Houseplant itself is replaced by tests/fake_houseplant.py, which keeps its ledger in
ledger.json beside the migrations, where the fake ClickHouse below reads it."""
import json
import os
import sys

import pytest
import yaml
from sqlalchemy import select

from app.api.routes.schema import get_client_factory, get_params_factory, get_session_factory
from app.main import app
from app.models.connection import Connection
from app.models.schema import SchemaChange, SchemaObjectState, SchemaTarget
from app.schema import columns, houseplant, introspect, migration_file, propose, registry, sqltext

FAKE = os.path.join(os.path.dirname(__file__), "fake_houseplant.py")


# ------------------------------------------------------------------ migration files

def _sections(up, down):
    return migration_file.Sections(up={"development": up}, down={"development": down})


def test_render_escapes_braces_and_round_trips():
    up = "CREATE OR REPLACE VIEW ct_reporting.dv_x AS SELECT map('a', 1) AS m, {d:Date} AS p;"
    text = migration_file.render("20261019120000", "add x", "ct_reporting.dv_x", _sections(up, "DROP VIEW IF EXISTS ct_reporting.dv_x;"))
    assert "{{d:Date}}" in text
    doc = yaml.safe_load(text)
    assert doc["test"] == doc["development"] and doc["production"]["up"].strip() == escape_strip(up)
    assert doc["development"]["up"].format(table=doc["table"]).strip() == up
    assert migration_file.validate_text(text) == []


def escape_strip(s):
    return migration_file.escape(s).strip()


@pytest.mark.parametrize("up,down,needle", [
    ("SELECT 'a;b'", "SELECT 1", "inside a string"),
    ("SELECT 1 -- note", "SELECT 1", "comments are not allowed"),
    ("SELECT 1", "", "empty"),
    ("", "SELECT 1", "empty"),
    ("CREATE TABLE ct_master.t (a UInt8) ENGINE = MergeTree ORDER BY a", "SELECT 1", "without IF NOT EXISTS"),
])
def test_validator_catches_houseplant_traps(up, down, needle):
    text = migration_file.render("20261019120000", "t", "ct_master.t", _sections(up, down))
    messages = " ".join(p.message for p in migration_file.validate_text(text))
    assert needle in messages


def test_validator_catches_a_hand_edited_single_brace():
    text = 'version: "1"\nname: x\ntable: t\n' + "".join(
        f"{env}:\n  up: SELECT map('a', 1) AS m, {{x}}\n  down: SELECT 1\n"
        for env in ("development", "test", "production"))
    problems = migration_file.validate_text(text)
    assert any("str.format fails" in p.message for p in problems)


def test_scan_and_columns():
    s = sqltext.scan("SELECT 1; SELECT ';' ; /* a;b */ SELECT 2")
    assert len(s.statements) == 3 and len(s.hidden_semicolons) == 2 and s.has_comments
    cols = columns.table_columns(
        "CREATE TABLE IF NOT EXISTS ct_plan.t\n(\n  tenant_id UInt16,\n  `x y` Decimal(18, 4) DEFAULT 0,\n"
        "  m Map(String, UInt8),\n  INDEX i x TYPE minmax\n)\nENGINE = MergeTree ORDER BY tenant_id")
    assert cols == [("tenant_id", "UInt16"), ("x y", "Decimal(18, 4) DEFAULT 0"), ("m", "Map(String, UInt8)")]


# ------------------------------------------------------------------ proposals

def _entry(**kw):
    base = {"object_id": "view:ct_reporting.dv_x", "kind": "view", "database": "ct_reporting", "name": "dv_x",
            "origin": "hand", "action": "replace", "before_sql": "", "after_sql": "",
            "up": {"development": ""}, "down": {"development": ""}}
    return {**base, **kw}


def test_propose_new_view_and_changed_view():
    after = "-- object: ct_reporting.dv_x\n-- kind: view\n\n-- a comment\nCREATE OR REPLACE VIEW ct_reporting.dv_x AS SELECT 2;\n"
    p = propose.propose(_entry(action="create", after_sql=after))
    assert p["up"]["development"] == "CREATE OR REPLACE VIEW ct_reporting.dv_x AS SELECT 2;"
    assert p["down"]["development"] == "DROP VIEW IF EXISTS ct_reporting.dv_x;"
    before = after.replace("SELECT 2", "SELECT 1")
    p = propose.propose(_entry(before_sql=before, after_sql=after))
    assert p["down"]["development"].endswith("SELECT 1;") and p["up"]["production"] == p["up"]["development"]


def test_propose_table_added_column_and_rebuild():
    after = ("-- object: ct_plan.t\n-- kind: table\n\nCREATE TABLE IF NOT EXISTS ct_plan.t\n(a UInt8, b String, c Date)\n"
             "ENGINE = MergeTree ORDER BY a;\n")
    e = _entry(object_id="table:ct_plan.t", kind="table", database="ct_plan", name="t", action="alter", after_sql=after)
    p = propose.propose(e, live_columns=[("a", "UInt8"), ("b", "String")])
    assert p["up"]["development"] == "ALTER TABLE ct_plan.t ADD COLUMN IF NOT EXISTS `c` Date AFTER `b`;"
    assert p["down"]["development"] == "ALTER TABLE ct_plan.t DROP COLUMN IF EXISTS `c`;"
    p = propose.propose(e, live_columns=[("a", "UInt8"), ("b", "String"), ("old", "String")])
    assert p["up"]["development"] == "" and "rebuild" in p["note"]


def test_propose_generated_ttl_down_from_live():
    e = _entry(object_id="table:ct_master.x_raw", kind="table", database="ct_master", name="x_raw", origin="feed",
               action="alter", up={"development": "ALTER TABLE ct_master.x_raw MODIFY TTL toDateTime(_commit_ts) + INTERVAL 48 MONTH"})
    live = ("CREATE TABLE ct_master.x_raw (a UInt8) ENGINE = MergeTree ORDER BY a "
            "TTL toDateTime(_commit_ts) + toIntervalMonth(36) SETTINGS index_granularity = 8192")
    p = propose.propose(e, live_ddl=live)
    assert p["down"]["development"] == "ALTER TABLE ct_master.x_raw MODIFY TTL toDateTime(_commit_ts) + toIntervalMonth(36);"
    p = propose.propose(e, live_ddl="CREATE TABLE ct_master.x_raw (a UInt8) ENGINE = MergeTree ORDER BY a")
    assert p["down"]["development"] == "ALTER TABLE ct_master.x_raw REMOVE TTL;"


def test_users_are_never_migrated():
    p = propose.propose(_entry(object_id="user:_server.ct_ai", kind="user", database="_server", name="ct_ai"))
    assert p["up"]["development"] == "" and "password" in p["note"]


# ------------------------------------------------------------------ runner and API

class LedgerCH:
    """Fake ClickHouse whose ledger is the fake Houseplant's ledger.json."""
    user = "ct"

    def __init__(self, root):
        self.root = root
        self.commands = []

    def _ledger_path(self):
        return os.path.join(self.root, "ledger.json")

    def query(self, sql, params=None):
        if sql == houseplant.LEDGER_SQL:
            if not os.path.exists(self._ledger_path()):
                raise RuntimeError("Code: 60. UNKNOWN_TABLE ct_admin.schema_migrations")
            return sorted((v, a) for v, a in json.load(open(self._ledger_path())))
        if sql == "SELECT version()":
            return [("26.9.1",)]
        if sql in (introspect.DATABASES_SQL, introspect.POLICIES_SQL, introspect.GRANTS_SQL, introspect.ROLE_GRANTS_SQL):
            return []
        if sql == introspect.TABLES_SQL:
            return [("ct_reporting", "dv_new", "View", "CREATE VIEW ct_reporting.dv_new AS SELECT 1")]
        if sql.startswith("SELECT formatQuery"):
            return [("ok",)]
        if sql.startswith("SELECT name, type FROM system.columns") or sql.startswith("SELECT create_table_query"):
            return []
        raise AssertionError(sql)

    def command(self, sql):
        self.commands.append(sql)
        if sql.startswith("INSERT INTO ct_admin.schema_migrations"):
            rows = json.load(open(self._ledger_path()))
            rows.append([houseplant.BASELINE_VERSION, 1])
            json.dump(rows, open(self._ledger_path(), "w"))


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path / "clickhouse"
    (base / "schema" / "ct_reporting" / "database").mkdir(parents=True)
    (base / "schema" / "ct_reporting" / "database" / "ct_reporting.sql").write_text(
        "-- object: ct_reporting\n-- kind: database\n\nCREATE DATABASE IF NOT EXISTS ct_reporting;\n")
    monkeypatch.setenv("CT_SCHEMA_ROOT", str(base))
    monkeypatch.setenv("CT_HOUSEPLANT_BIN", json.dumps([sys.executable, FAKE]))
    return str(base)


PARAMS = {"host": "clickhouse", "username": "ct", "password": "s3cret-pw", "secure": False}


async def test_runner_init_apply_rollback_and_scrub(root):
    ch = LedgerCH(root)
    out = await houseplant.init(ch, PARAMS, "development")
    assert out.ok and houseplant.active_versions(out.ledger) == [houseplant.BASELINE_VERSION]
    assert "s3cret-pw" not in out.output and "********" in out.output
    assert houseplant.BASELINE_VERSION in migration_file.list_files(root)

    migration_file.write("20261019120000", "x", "t", _sections("SELECT 1", "SELECT 1"), root)
    up = await houseplant.apply_up(ch, PARAMS, "development", "20261019120000")
    assert up.ok and "20261019120000" in houseplant.active_versions(up.ledger)
    again = await houseplant.apply_up(ch, PARAMS, "development", "20261019120000")
    assert not again.ok and "already applied" in again.error

    missing = await houseplant.apply_up(ch, PARAMS, "development", "20991231000000")
    assert not missing.ok and "not in the ledger" in missing.error         # Houseplant exited 0

    migration_file.write("20261019130000", "bad", "t", _sections("SELECT FAIL", "SELECT 1"), root)
    bad = await houseplant.apply_up(ch, PARAMS, "development", "20261019130000")
    assert not bad.ok and "Syntax error" in bad.output

    text = migration_file.read("20261019120000", root)
    down = await houseplant.apply_down(ch, PARAMS, "development", "20261019120000", text)
    assert down.ok and houseplant.active_versions(down.ledger) == [houseplant.BASELINE_VERSION]
    base = await houseplant.apply_down(ch, PARAMS, "development", houseplant.BASELINE_VERSION, "x")
    assert not base.ok and "baseline" in base.error


@pytest.fixture
def wired(root, client, db_session):
    ch = LedgerCH(root)

    async def factory(db, target):
        return ch

    async def params(db, target):
        return PARAMS

    class _Ctx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *a):
            return False
    app.dependency_overrides[get_client_factory] = lambda: factory
    app.dependency_overrides[get_params_factory] = lambda: params
    app.dependency_overrides[get_session_factory] = lambda: (lambda: _Ctx())
    return ch


H = {"X-CT-User": "Daryl"}


async def test_change_workflow_end_to_end(root, client, db_session, wired, monkeypatch):
    db_session.add(Connection(id="c-local", name="clickhouse-local", conn_type="clickhouse",
                              params={"host": "clickhouse", "port": "8123", "user": "ct"}))
    await db_session.commit()
    t = (await client.post("/api/v1/schema/targets", json={"connection_id": "c-local", "environment": "development"})).json()
    r = await client.post(f"/api/v1/schema/targets/{t['id']}/init")
    assert r.status_code == 200 and r.json()["schema_version"] == houseplant.BASELINE_VERSION

    assert (await client.post("/api/v1/schema/changes", json={"title": "x"})).status_code == 400   # no X-CT-User
    c = (await client.post("/api/v1/schema/changes", json={"title": "Add dv_new"}, headers=H)).json()
    body = {"objects": [{"kind": "view", "database": "ct_reporting", "name": "dv_new",
                         "after_sql": "CREATE OR REPLACE VIEW ct_reporting.dv_new AS SELECT 1;"}]}
    c = (await client.put(f"/api/v1/schema/changes/{c['id']}", json=body)).json()
    assert c["objects"][0]["action"] == "create" and c["objects"][0]["origin"] == "hand"
    c = (await client.post(f"/api/v1/schema/changes/{c['id']}/propose")).json()
    assert c["objects"][0]["down"]["development"] == "DROP VIEW IF EXISTS ct_reporting.dv_new;"
    v = (await client.post(f"/api/v1/schema/changes/{c['id']}/validate")).json()
    assert v["ok"], v

    c = (await client.post(f"/api/v1/schema/changes/{c['id']}/submit")).json()
    assert c["status"] == "review" and c["migration_version"]
    written = open(os.path.join(root, "schema", "ct_reporting", "view", "dv_new.sql")).read()
    assert written.startswith("-- object: ct_reporting.dv_new\n-- kind: view")
    assert c["migration_version"] in migration_file.list_files(root)
    assert "b/view:ct_reporting.dv_new" in c["diff"][0]["diff"]

    monkeypatch.setenv("CT_SCHEMA_ADMINS", "someone_else")
    r = await client.post(f"/api/v1/schema/changes/{c['id']}/approve", headers=H)
    assert r.status_code == 403
    monkeypatch.setenv("CT_SCHEMA_ADMINS", "*")
    c = (await client.post(f"/api/v1/schema/changes/{c['id']}/approve", headers=H)).json()
    assert c["status"] == "approved" and c["approved_by"] == "Daryl"

    r = await client.post(f"/api/v1/schema/changes/{c['id']}/apply", params={"target": t["id"]})
    assert r.status_code == 200 and r.json()["ok"], r.text
    c = (await client.get(f"/api/v1/schema/changes/{c['id']}")).json()
    assert c["status"] == "applied" and c["targets"][0]["applied"] and c["targets"][0]["latest"]
    state = await db_session.get(SchemaObjectState, (t["id"], "view:ct_reporting.dv_new"))
    assert state.status == "ok" and state.expected_ddl_hash == state.live_ddl_hash
    targets = (await client.get("/api/v1/schema/targets")).json()
    assert targets[0]["schema_version"] == c["migration_version"] and targets[0]["pending"] == []
    migs = (await client.get("/api/v1/schema/migrations")).json()
    assert [m["applied_on"] for m in migs] == [["clickhouse-local"], ["clickhouse-local"]]

    r = await client.post(f"/api/v1/schema/changes/{c['id']}/rollback", params={"target": t["id"]})
    assert r.status_code == 200 and r.json()["ok"], r.text
    c = (await client.get(f"/api/v1/schema/changes/{c['id']}")).json()
    assert c["status"] == "rolled_back" and not c["targets"][0]["applied"]
    # rolled back everywhere: the created object's file is gone again, the migration stays
    assert not os.path.exists(os.path.join(root, "schema", "ct_reporting", "view", "dv_new.sql"))
    assert c["migration_version"] in migration_file.list_files(root)
    r = await client.post(f"/api/v1/schema/changes/{c['id']}/rollback", params={"target": t["id"]})
    assert r.status_code == 409 and "not applied" in r.text

    assert (await client.delete(f"/api/v1/schema/changes/{c['id']}")).status_code == 409


async def test_submit_refuses_an_invalid_change(root, client, db_session, wired):
    c = (await client.post("/api/v1/schema/changes", json={"title": "bad"}, headers=H)).json()
    body = {"objects": [{"kind": "view", "database": "ct_reporting", "name": "dv_bad",
                         "after_sql": "CREATE OR REPLACE VIEW ct_reporting.dv_bad AS SELECT ';';"}]}
    await client.put(f"/api/v1/schema/changes/{c['id']}", json=body)
    await client.post(f"/api/v1/schema/changes/{c['id']}/propose")
    r = await client.post(f"/api/v1/schema/changes/{c['id']}/submit")
    assert r.status_code == 422
    assert any("inside a string" in p["message"] for p in r.json()["detail"]["problems"])
    assert migration_file.list_files(root) == {}
    assert (await db_session.get(SchemaChange, c["id"])).status == "draft"


# ------------------------------------------------------------------ snapshot helpers

def test_portable_and_topo():
    from types import SimpleNamespace as O

    from app.schema import snapshot
    cloud = ("CREATE TABLE ct_plan.t UUID '0f2b6c1e-1111-2222-3333-444455556666' (a UInt8) ENGINE = "
             "SharedReplacingMergeTree('/clickhouse/tables/{uuid}/{shard}', '{replica}', v) ORDER BY a")
    assert snapshot.portable(cloud) == "CREATE TABLE ct_plan.t (a UInt8) ENGINE = ReplacingMergeTree(v) ORDER BY a"
    a, b, c = O(id="a", depends_on=["b"]), O(id="b", depends_on=["c"]), O(id="c", depends_on=[])
    assert [o.id for o in snapshot.topo([a, b, c])] == ["c", "b", "a"]
    c.depends_on = ["a"]
    with pytest.raises(ValueError, match="cycle"):
        snapshot.topo([a, b, c])


def test_test_section_only_when_someone_needs_it():
    from types import SimpleNamespace as O

    from app.schema import changes
    e1 = {"up": {"development": "A;", "production": "A;"}, "down": {"development": "a;", "production": "a;"}}
    e2 = {"up": {"development": "B;", "production": "B;"}, "down": {"development": "b;", "production": "b;", "test": "bt;"}}
    s = changes.sections(O(objects=[e1]))
    assert "test" not in s.up
    s = changes.sections(O(objects=[e1, e2]))
    assert s.up["test"] == "A;\nB;" and s.down["test"] == "bt;\na;" and s.down["development"] == "b;\na;"
    text = migration_file.render("20261019120000", "x", "t", s)
    doc = yaml.safe_load(text)
    assert doc["test"]["down"].strip() == "bt;\na;" and doc["development"]["down"].strip() == "b;\na;"


def test_snapshot_passwords_are_per_download():
    from app.schema import snapshot
    stored = f"CREATE USER a IDENTIFIED WITH sha256_password BY '{snapshot.PASSWORD_TOKEN}';\n" \
             f"CREATE USER b IDENTIFIED WITH sha256_password BY '{snapshot.PASSWORD_TOKEN}';"
    one, two = snapshot.with_passwords(stored), snapshot.with_passwords(stored)
    assert snapshot.PASSWORD_TOKEN not in one and one != two
    pw = [line.split("BY ")[1] for line in one.splitlines()]
    assert pw[0] != pw[1]


async def test_rolled_back_change_is_not_pending(root, client, db_session, wired):
    """A change rolled back everywhere is history: no target lists it as pending, and
    Apply pending does not stop on it."""
    db_session.add(Connection(id="c-local", name="clickhouse-local", conn_type="clickhouse",
                              params={"host": "clickhouse", "port": "8123", "user": "ct"}))
    await db_session.commit()
    t = (await client.post("/api/v1/schema/targets", json={"connection_id": "c-local", "environment": "development"})).json()
    await client.post(f"/api/v1/schema/targets/{t['id']}/init")
    migration_file.write("20261019120000", "old", "t", _sections("SELECT 1", "SELECT 1"), root)
    db_session.add(SchemaChange(title="old", status="rolled_back", migration_version="20261019120000", objects=[]))
    await db_session.commit()
    targets = (await client.get("/api/v1/schema/targets")).json()
    assert targets[0]["pending"] == []
    r = (await client.post(f"/api/v1/schema/targets/{t['id']}/apply-pending")).json()
    assert r["results"] == []
    # Applied again later, it would be pending once more on a target without it.
    c = (await db_session.execute(select(SchemaChange))).scalars().first()
    c.status = "approved"
    await db_session.commit()
    assert (await client.get("/api/v1/schema/targets")).json()[0]["pending"] == ["20261019120000"]
