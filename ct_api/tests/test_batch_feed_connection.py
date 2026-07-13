import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    import importlib
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


async def test_feed_derives_target_type_from_connection(client):
    conn = {"name": "ch-1", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "d", "secure": True, "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    feed = {"name": "f-derive", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_type": "postgres",  # deliberately wrong; should be overwritten to clickhouse
            "target_schema": "s", "target_table": "t", "load_mode": "full_refresh",
            "schedule_cron": "0 * * * *", "target_connection_id": cid,
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 201, r.text
    assert r.json()["target_type"] == "clickhouse"
    assert r.json()["target_connection_id"] == cid


async def test_feed_rejects_unknown_connection(client):
    feed = {"name": "f-bad", "source_type": "db2", "source_config": {},
            "target_type": "postgres", "target_schema": "s", "target_table": "t",
            "load_mode": "full_refresh", "schedule_cron": "0 * * * *",
            "source_connection_id": "does-not-exist",
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 400


async def test_snapshot_append_with_clickhouse_connection_and_no_literal_target_type(client):
    # Direction-2 (false rejection): omit target_type entirely (schema default is
    # "postgres") and rely on the derived type from a clickhouse connection. The
    # literal-type check must not run when target_connection_id is set, or this
    # would 422 before the route ever derives the real target_type.
    conn = {"name": "ch-2", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "d", "secure": True, "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    feed = {"name": "f-snapshot-ch", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_schema": "s", "target_table": "t", "load_mode": "snapshot_append",
            "snapshot_date_column": "as_of", "schedule_cron": "0 * * * *", "target_connection_id": cid,
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 201, r.text
    assert r.json()["target_type"] == "clickhouse"


async def test_snapshot_append_literal_clickhouse_but_postgres_connection_rejected(client):
    # Direction-1 (silent invalid persist): the literal target_type="clickhouse"
    # would pass the old parse-time validator, but the derived type from a
    # postgres connection is "postgres", which is invalid for snapshot_append.
    # The route must reject the derived combo, not the literal one.
    conn = {"name": "pg-1", "conn_type": "postgres",
            "fields": {"host": "h", "port": "5432", "user": "ct", "database": "d", "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    feed = {"name": "f-snapshot-pg", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_type": "clickhouse",  # literal type, overridden by the connection's postgres type
            "target_schema": "s", "target_table": "t", "load_mode": "snapshot_append",
            "snapshot_date_column": "as_of", "schedule_cron": "0 * * * *", "target_connection_id": cid,
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 400


async def test_feed_rejects_non_db2_source_connection(client):
    # F8: a source_connection_id pointing at a non-db2 (here clickhouse)
    # connection derives source_type="clickhouse", which is not a valid source
    # type. The route must reject it at create time rather than let the feed
    # fail every run at SOURCE_REGISTRY.create.
    conn = {"name": "ch-src", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "d", "secure": True, "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    feed = {"name": "f-bad-src", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_type": "postgres", "target_schema": "s", "target_table": "t",
            "load_mode": "full_refresh", "schedule_cron": "0 * * * *", "source_connection_id": cid,
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 400


async def test_feed_rejects_db2_target_connection(client):
    # Important: a target_connection_id pointing at a db2 connection (db2 is
    # source-only) must be rejected, even though db2 isn't in the TargetType
    # Literal and would otherwise slip through unvalidated once derived.
    conn = {"name": "db2-1", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "user": "ct", "database": "d", "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    feed = {"name": "f-db2-target", "source_type": "db2", "source_config": {"schema": "S", "table": "T"},
            "target_type": "postgres", "target_schema": "s", "target_table": "t",
            "load_mode": "full_refresh", "schedule_cron": "0 * * * *", "target_connection_id": cid,
            "columns": [{"source_column": "A", "target_column": "a", "target_type": "text", "ordinal": 0}]}
    r = await client.post("/api/v1/batch-feeds", json=feed)
    assert r.status_code == 400
