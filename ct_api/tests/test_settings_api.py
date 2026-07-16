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


async def _make_ch_conn(client, name="ch-cloud", enabled=True):
    body = {"name": name, "conn_type": "clickhouse", "enabled": enabled,
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "ct_events",
                       "secure": True, "password": "pw"}}
    r = await client.post("/api/v1/connections", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_get_unset_returns_nulls(client):
    r = await client.get("/api/v1/settings/event-clickhouse-connection")
    assert r.status_code == 200
    assert r.json() == {"connection_id": None, "connection_name": None, "conn_type": None}


async def test_put_then_get_roundtrip(client):
    cid = await _make_ch_conn(client)
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 200, r.text
    assert r.json()["connection_id"] == cid
    assert r.json()["conn_type"] == "clickhouse"

    g = await client.get("/api/v1/settings/event-clickhouse-connection")
    assert g.json()["connection_id"] == cid
    assert g.json()["connection_name"] == "ch-cloud"


async def test_put_rejects_non_clickhouse(client):
    body = {"name": "db2-a", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 422


async def test_put_rejects_disabled(client):
    cid = await _make_ch_conn(client, name="ch-off", enabled=False)
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 422


async def test_put_rejects_missing(client):
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": "nope"})
    assert r.status_code == 422


async def test_put_null_clears(client):
    cid = await _make_ch_conn(client)
    await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": None})
    assert r.status_code == 200
    assert r.json()["connection_id"] is None
    g = await client.get("/api/v1/settings/event-clickhouse-connection")
    assert g.json()["connection_id"] is None
