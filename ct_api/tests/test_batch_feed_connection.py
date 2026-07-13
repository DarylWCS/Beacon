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
