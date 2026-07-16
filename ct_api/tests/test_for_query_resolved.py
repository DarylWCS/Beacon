import importlib

import pytest
from cryptography.fernet import Fernet

INTERNAL = {"X-Internal-Token": "test-internal-token"}


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    # Mirrors tests/test_connections_resolved.py: mutate the existing
    # Settings singleton in place (rather than reloading app.config) so
    # every module that already holds a reference to it -- including
    # app.api.routes.connections, imported once at collection time --
    # observes the change. crypto._fernet() is lru_cache'd, so app.crypto
    # must be reloaded per test to pick up the new secret_key.
    from app.config import settings

    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "secret_key", Fernet.generate_key().decode())

    from app import crypto
    importlib.reload(crypto)


async def _mk_ch_conn(client, name):
    r = await client.post("/api/v1/connections", json={
        "name": name, "conn_type": "clickhouse", "enabled": True,
        "fields": {"host": f"{name}.example.com", "port": "8443", "user": "u",
                   "password": "pw", "database": "ct_events", "secure": "true"},
    })
    assert r.status_code == 201
    return r.json()["id"]


@pytest.mark.asyncio
async def test_falls_back_to_event_connection(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    event_id = await _mk_ch_conn(client, "ch-event")
    await client.put("/api/v1/settings/event-clickhouse-connection",
                     json={"connection_id": event_id})
    r = await client.get("/api/v1/connections/for-query/resolved", headers=INTERNAL)
    assert r.status_code == 200
    assert r.json()["id"] == event_id


@pytest.mark.asyncio
async def test_query_pointer_wins_when_set(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    event_id = await _mk_ch_conn(client, "ch-event")
    query_id = await _mk_ch_conn(client, "ch-readonly")
    await client.put("/api/v1/settings/event-clickhouse-connection",
                     json={"connection_id": event_id})
    await client.put("/api/v1/settings/query-clickhouse-connection",
                     json={"connection_id": query_id})
    r = await client.get("/api/v1/connections/for-query/resolved", headers=INTERNAL)
    assert r.json()["id"] == query_id


@pytest.mark.asyncio
async def test_404_when_nothing_designated(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    r = await client.get("/api/v1/connections/for-query/resolved", headers=INTERNAL)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_blocked_when_designated_as_query_connection(client):
    query_id = await _mk_ch_conn(client, "ch-query")
    await client.put("/api/v1/settings/query-clickhouse-connection",
                     json={"connection_id": query_id})
    r = await client.delete(f"/api/v1/connections/{query_id}")
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_delete_blocked_when_designated_under_both_keys(client):
    conn_id = await _mk_ch_conn(client, "ch-both")
    await client.put("/api/v1/settings/event-clickhouse-connection",
                     json={"connection_id": conn_id})
    await client.put("/api/v1/settings/query-clickhouse-connection",
                     json={"connection_id": conn_id})
    r = await client.delete(f"/api/v1/connections/{conn_id}")
    assert r.status_code == 409
