"""Schema manager Phase 3: generated objects built by ct-api (plan Tasks 3.1-3.5)."""
import pytest

from app.api.routes.schema import get_build_client_factory
from app.main import app
from app.models.batch_feed import BatchFeed, BatchFeedColumn
from app.models.connection import Connection
from app.models.schema import SchemaObjectState, SchemaTarget
from app.schema.build import get_build_scheduler
from app.schema.generators import replica, reporting_views


class BuildCH:
    """Records commands; answers the column and table lookups a build makes."""
    user = "default"

    def __init__(self, columns: dict[tuple[str, str], list[str]] | None = None):
        self.columns = dict(columns or {})
        self.commands: list[str] = []

    def command(self, sql):
        self.commands.append(sql)

    def query(self, sql, params=None):
        if sql.startswith("SELECT name FROM system.columns"):
            return [(c,) for c in self.columns.get((params["d"], params["t"]), [])]
        if "FROM system.tables AS t" in sql:           # tenant_scope.TENANT_TABLES_SQL
            return [("ct_master", "things_raw"), ("ct_master", "things_current"), ("ct_master", "other_raw")]
        if "FROM system.tables" in sql or "FROM system.row_policies" in sql:
            return []
        if sql.startswith("SELECT name FROM system.") or "system.grants" in sql or "system.role_grants" in sql:
            return []
        raise AssertionError(sql)


def _feed(keep_history=True):
    cols = (replica.Column("A", "a", "INTEGER", nullable=False), replica.Column("B", "b", "VARCHAR"))
    return replica.Feed(id="f1", name="THINGS", target_schema="ct_master", target_table="things",
                        primary_key_columns=("a",), keep_history=keep_history, retention_months=36, columns=cols)


def test_replica_build_order_and_drift():
    # The table exists already without column b and without _commit_ts: both are ALTERed in.
    ch = BuildCH({("ct_master", "things_raw"): ["tenant_id", "a", "_op", "_commitseq", "_intentseq",
                                                 "_captured_at", "_ingested_at"],
                  ("ct_master", "things_current"): ["tenant_id", "a", "b", "_commitseq", "is_deleted",
                                                     "_commit_ts", "_captured_at"]})
    lines = []
    stmts = replica.build(ch, _feed(), lines.append)
    assert [s.id for s in stmts] == ["table:ct_master.things_raw", "view:ct_master.vh_things",
                                     "table:ct_master.things_current", "view:ct_master.v_things"]
    heads = [c.split("\n")[0][:60] for c in ch.commands]
    assert heads[0] == "CREATE DATABASE IF NOT EXISTS `ct_master`"
    assert heads[1].startswith("CREATE TABLE IF NOT EXISTS `ct_master`.`things_raw`")
    assert "ADD COLUMN IF NOT EXISTS `b`" in ch.commands[2]
    assert "ADD COLUMN IF NOT EXISTS `_commit_ts`" in ch.commands[3]
    assert heads[4].startswith("CREATE OR REPLACE VIEW `ct_master`.`vh_things`")
    assert heads[5].startswith("CREATE TABLE IF NOT EXISTS `ct_master`.`things_current`")
    assert heads[6].startswith("CREATE OR REPLACE VIEW `ct_master`.`v_things`")
    assert any("predates the current replica shape" in ln for ln in lines)


def test_reporting_view_hides_plumbing_and_leads_history():
    cols = ["tenant_id", "a", "_op", "_commitseq", "_intentseq", "_commit_ts", "_captured_at", "_ingested_at"]
    sql = reporting_views.build_view("rh_things", "ct_master", "vh_things", cols, history=True)
    body = sql.split("SELECT\n")[1].split("\nFROM")[0]
    assert [c.strip(" ,`") for c in body.splitlines()] == ["_op", "_commit_ts", "_commitseq", "tenant_id", "a"]
    ch = BuildCH({("ct_master", "v_things"): ["tenant_id", "a"]})
    stmts, missing = reporting_views.statements(ch, _feed())
    assert [s.id for s in stmts] == ["view:ct_reporting.rv_things"] and missing == ["ct_master.vh_things"]
    text = reporting_views.render_file(stmts, 1)
    assert text.startswith("-- ====") and "-- 1 views." in text and text.endswith(";\n")


async def _seed_feed(db, enabled=True):
    db.add(Connection(id="c-cloud", name="Clickhouse-Cloud", conn_type="clickhouse",
                      params={"host": "cloud", "port": "8443", "user": "default"}))
    feed = BatchFeed(id="f1", name="THINGS", source_type="db2", source_config={}, target_type="clickhouse",
                     target_schema="ct_master", target_table="things", load_mode="cdc", enabled=enabled,
                     keep_history=True, retention_months=36, primary_key_columns=["a"],
                     target_connection_id="c-cloud")
    feed.columns = [BatchFeedColumn(source_column="A", target_column="a", target_type="INTEGER", nullable=False,
                                    is_primary_key=True, ordinal=0),
                    BatchFeedColumn(source_column="B", target_column="b", target_type="VARCHAR", ordinal=1)]
    db.add(feed)
    await db.commit()


async def test_feed_build_endpoint_builds_six_objects_and_policies(client, db_session, monkeypatch):
    await _seed_feed(db_session)
    ch = BuildCH({("ct_master", "v_things"): ["tenant_id", "a", "b"],
                  ("ct_master", "vh_things"): ["tenant_id", "a", "b", "_op", "_commitseq", "_commit_ts"]})

    async def factory(db, connection_id):
        assert connection_id == "c-cloud"
        return ch
    app.dependency_overrides[get_build_client_factory] = lambda: factory
    recorded = {}

    async def fake_record(db, connection_id, ids, client_factory=None):
        recorded[connection_id] = ids
    monkeypatch.setattr("app.schema.record.record_quietly", fake_record)

    r = await client.post("/api/v1/schema/feeds/f1/build")
    assert r.status_code == 200, r.text
    built = r.json()["built"]
    assert built[:4] == ["table:ct_master.things_raw", "view:ct_master.vh_things",
                         "table:ct_master.things_current", "view:ct_master.v_things"]
    assert {"view:ct_reporting.rv_things", "view:ct_reporting.rh_things",
            "row_policy:ct_master.tenant_scope@things_raw",
            "row_policy:ct_master.tenant_scope@things_current"} <= set(built)
    # Only this feed's tables get a policy, not every tenant table on the server.
    assert "row_policy:ct_master.tenant_scope@other_raw" not in built
    assert recorded["c-cloud"] == built
    assert any(c.startswith("CREATE OR REPLACE VIEW `ct_reporting`.`rh_things`") for c in ch.commands)
    assert sum("CREATE ROW POLICY" in c for c in ch.commands) == 2


async def test_feed_save_schedules_a_build(client, db_session):
    calls = []
    app.dependency_overrides[get_build_scheduler] = lambda: (lambda kind, ref: calls.append((kind, ref)))
    db_session.add(Connection(id="c-cloud", name="Clickhouse-Cloud", conn_type="clickhouse",
                              params={"host": "cloud", "port": "8443", "user": "default"}))
    await db_session.commit()
    r = await client.post("/api/v1/event-types", json={"name": "Thing Done", "fields": [{"name": "x", "type": "number"}]})
    assert r.status_code == 201, r.text
    assert calls == [("event_type", r.json()["id"])]


async def test_rebuild_refuses_hand_objects(client, db_session):
    from app.models.schema import SchemaObject
    db_session.add(SchemaObject(id="view:ct_reporting.dv_x", database="ct_reporting", name="dv_x", kind="view",
                                layer="reporting", origin="hand", depends_on=[]))
    await db_session.commit()
    r = await client.post("/api/v1/schema/objects/view:ct_reporting.dv_x/rebuild")
    assert r.status_code == 422 and "schema change" in r.text


async def test_record_stores_expected_hashes(db_session):
    from app.schema import record
    db_session.add(Connection(id="c-cloud", name="Clickhouse-Cloud", conn_type="clickhouse", params={}))
    t = SchemaTarget(connection_id="c-cloud", name="Cloud", environment="test", is_reference=True)
    db_session.add(t)
    await db_session.commit()

    class LiveCH(BuildCH):
        def query(self, sql, params=None):
            if "IN {p:Array" in sql:
                return [("ct_master", "v_things", "View", "CREATE VIEW ct_master.v_things AS SELECT 1")]
            return super().query(sql, params)
    n = await record.record(db_session, t, LiveCH(), ["view:ct_master.v_things", "table:ct_master.gone"])
    assert n == 1
    state = await db_session.get(SchemaObjectState, (t.id, "view:ct_master.v_things"))
    assert state.status == "ok" and state.expected_ddl_hash == state.live_ddl_hash



# --- several feeds on one table (ship feeds over the plan tables, 3 Nov 2026) -------------

def _cols(*specs):
    return [BatchFeedColumn(source_column=n.upper(), target_column=n, target_type=t, nullable=nl,
                            is_primary_key=(n == "a"), ordinal=i) for i, (n, t, nl) in enumerate(specs)]


async def _seed_shared(db):
    import datetime as dt
    db.add(Connection(id="c-cloud", name="Clickhouse-Cloud", conn_type="clickhouse",
                      params={"host": "cloud", "port": "8443", "user": "default"}))
    plan = BatchFeed(id="f-plan", name="PLAN", source_type="csv", source_config={}, target_type="clickhouse",
                     target_schema="ct_master", target_table="things", load_mode="cdc", enabled=True,
                     keep_history=True, retention_months=36, primary_key_columns=["a"],
                     target_connection_id="c-cloud", created_at=dt.datetime(2026, 9, 1))
    plan.columns = _cols(("a", "INTEGER", False), ("b", "VARCHAR", True))
    ship = BatchFeed(id="f-ship", name="SHIP", source_type="csv", source_config={"final_state": True},
                     target_type="clickhouse", target_schema="ct_master", target_table="things", load_mode="cdc",
                     enabled=True, keep_history=True, retention_months=36, primary_key_columns=["a"],
                     target_connection_id="c-cloud", created_at=dt.datetime(2026, 10, 1))
    ship.columns = _cols(("a", "INTEGER", False), ("b", "VARCHAR", True), ("seal", "VARCHAR", True))
    db.add_all([plan, ship])
    await db.commit()


async def test_shared_table_builds_every_feed_and_one_set_of_views(client, db_session, monkeypatch):
    await _seed_shared(db_session)
    ch = BuildCH({("ct_master", "v_things"): ["tenant_id", "a", "b", "seal"],
                  ("ct_master", "vh_things"): ["tenant_id", "a", "b", "seal", "_op", "_commitseq", "_commit_ts"]})

    async def factory(db, connection_id):
        return ch
    app.dependency_overrides[get_build_client_factory] = lambda: factory

    async def fake_record(db, connection_id, ids, client_factory=None):
        pass
    monkeypatch.setattr("app.schema.record.record_quietly", fake_record)

    r = await client.post("/api/v1/schema/feeds/f-ship/build")
    assert r.status_code == 200, r.text
    built = r.json()["built"]
    assert len(built) == len(set(built))
    assert sum(b == "view:ct_reporting.rv_things" for b in built) == 1
    # both feeds' columns were ensured: the ship feed's seal is ALTERed in
    assert any("ADD COLUMN IF NOT EXISTS `seal`" in c for c in ch.commands)
    assert sum(c.startswith("CREATE OR REPLACE VIEW `ct_reporting`.`rv_things`") for c in ch.commands) == 1


async def test_reporting_views_file_has_one_pair_per_table(client, db_session):
    await _seed_shared(db_session)
    ch = BuildCH({("ct_master", "v_things"): ["tenant_id", "a", "b", "seal"],
                  ("ct_master", "vh_things"): ["tenant_id", "a", "b", "seal", "_op", "_commitseq", "_commit_ts"]})

    async def factory(db, connection_id):
        return ch
    app.dependency_overrides[get_build_client_factory] = lambda: factory
    from app.schema import build
    stmts, missing, n_feeds = await build.reporting_views_all(db_session, ch)
    assert [s.id for s in stmts] == ["view:ct_reporting.rv_things", "view:ct_reporting.rh_things"]
    assert n_feeds == 2 and missing == []


async def test_registry_gives_a_shared_table_to_the_oldest_feed(db_session):
    from app.schema import registry
    await _seed_shared(db_session)
    every = await registry.wanted_objects(db_session, root="/nonexistent")
    by_id = {w.id: w for w in every}
    assert len(by_id) == len(every)                     # no object listed twice
    assert by_id["table:ct_master.things_current"].origin_ref == "f-plan"
    assert by_id["view:ct_reporting.rv_things"].origin_ref == "f-plan"


def _feed_body(name, cols, pk=("a",), **over):
    body = {
        "name": name, "source_type": "csv", "source_config": {"file": f"{name}.csv"},
        "target_type": "clickhouse", "target_schema": "ct_master", "target_table": "things",
        "target_connection_id": "c-cloud", "load_mode": "cdc", "primary_key_columns": list(pk),
        "columns": [{"source_column": n.upper(), "source_type": "VARCHAR", "target_column": n, "target_type": t,
                     "nullable": nl, "is_primary_key": n in pk, "ordinal": i}
                    for i, (n, t, nl) in enumerate(cols)],
    }
    body.update(over)
    return body


async def test_save_refuses_a_second_feed_with_another_key(client, db_session):
    app.dependency_overrides[get_build_scheduler] = lambda: (lambda kind, ref: None)
    await _seed_shared(db_session)
    r = await client.post("/api/v1/batch-feeds", json=_feed_body(
        "THIRD", [("a", "INTEGER", False), ("b", "VARCHAR", True)], pk=("a", "b")))
    assert r.status_code == 422 and "primary key" in r.text


async def test_save_refuses_a_shared_column_of_another_type(client, db_session):
    app.dependency_overrides[get_build_scheduler] = lambda: (lambda kind, ref: None)
    await _seed_shared(db_session)
    r = await client.post("/api/v1/batch-feeds", json=_feed_body(
        "THIRD", [("a", "INTEGER", False), ("b", "INTEGER", True)]))
    assert r.status_code == 422 and "column b" in r.text


async def test_save_accepts_a_compatible_feed_and_a_retarget(client, db_session):
    app.dependency_overrides[get_build_scheduler] = lambda: (lambda kind, ref: None)
    await _seed_shared(db_session)
    r = await client.post("/api/v1/batch-feeds", json=_feed_body(
        "THIRD", [("a", "INTEGER", False), ("extra", "DATE", True)]))
    assert r.status_code == 201, r.text
    # moving a feed onto a table it conflicts with is refused too
    r = await client.post("/api/v1/batch-feeds", json=_feed_body(
        "ELSEWHERE", [("a", "VARCHAR", False)], target_table="others"))
    assert r.status_code == 201, r.text
    r = await client.put(f"/api/v1/batch-feeds/{r.json()['id']}", json={"target_table": "things"})
    assert r.status_code == 422 and "column a" in r.text


async def test_a_disabled_feed_does_not_block(client, db_session):
    app.dependency_overrides[get_build_scheduler] = lambda: (lambda kind, ref: None)
    await _seed_shared(db_session)
    r = await client.post("/api/v1/batch-feeds", json=_feed_body(
        "OFF", [("a", "VARCHAR", False)], enabled=False))
    assert r.status_code == 201, r.text
