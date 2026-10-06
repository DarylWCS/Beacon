import importlib
import sys

import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    # See tests/test_for_event_store_resolved.py for why the import_module
    # guard is needed before reload (sys.modules fragility across test files
    # that del/reimport app.config or app.crypto).
    for mod in ("app.config", "app.crypto"):
        if mod not in sys.modules:
            importlib.import_module(mod)
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)

    # app.api.routes.connections did `from app.crypto import encrypt_secrets,
    # decrypt_secrets` at collection time (before this suite's first
    # del-sys.modules dance in test_crypto.py orphaned that original crypto
    # module object). Its bound names permanently reference the orphaned
    # module's globals, which are never reloaded again, so its encrypt/decrypt
    # silently drift onto a stale, frozen CT_SECRET_KEY once orphaned -- while
    # app.event_connection (imported later, lazily) binds to the live,
    # per-test-reloaded crypto module. That mismatch makes any test exercising
    # POST /connections (encrypts via the orphaned module) followed by the
    # refresh_event_clickhouse path (decrypts via the live module) fail with
    # InvalidToken. Rebind the route module's names to the live module so
    # encrypt/decrypt agree again; monkeypatch reverts this after the test.
    import app.api.routes.connections as _conn_routes
    monkeypatch.setattr(_conn_routes, "encrypt_secrets", crypto.encrypt_secrets)
    monkeypatch.setattr(_conn_routes, "decrypt_secrets", crypto.decrypt_secrets)

    yield

    # Tests below set app.clickhouse._override via the real refresh path;
    # clear it so it doesn't leak into other test files (mirrors the _reset
    # fixture in tests/test_clickhouse_override.py).
    from app import clickhouse
    clickhouse.set_clickhouse_params(None)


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


async def test_patch_designated_connection_refreshes_values_client(client):
    """Editing the connection currently designated as the event store must
    push the change into the /values ClickHouse client immediately, mirroring
    what PUT /settings/event-clickhouse-connection already does -- otherwise
    /values keeps querying the stale target until ct-api restarts."""
    cid = await _make_ch_conn(client)
    r = await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 200, r.text

    r = await client.patch(f"/api/v1/connections/{cid}", json={"fields": {"host": "newhost"}})
    assert r.status_code == 200, r.text

    from app import clickhouse
    assert clickhouse._override is not None
    assert clickhouse._override["host"] == "newhost"


async def test_patch_non_designated_connection_does_not_touch_values_client(client):
    """Editing a connection that is NOT the designated event store must leave
    the /values client's override alone."""
    designated_id = await _make_ch_conn(client, name="ch-designated")
    other_id = await _make_ch_conn(client, name="ch-other")
    r = await client.put(
        "/api/v1/settings/event-clickhouse-connection", json={"connection_id": designated_id}
    )
    assert r.status_code == 200, r.text

    from app import clickhouse
    assert clickhouse._override["host"] == "h"

    r = await client.patch(f"/api/v1/connections/{other_id}", json={"fields": {"host": "othernewhost"}})
    assert r.status_code == 200, r.text

    # Override still reflects the designated connection, untouched by editing "other".
    assert clickhouse._override["host"] == "h"


@pytest.mark.asyncio
async def test_tenant_timezone_default_set_and_refused(client):
    r = await client.get("/api/v1/settings/tenant-timezone")
    assert r.status_code == 200 and r.json()["timezone"]
    r = await client.put("/api/v1/settings/tenant-timezone", json={"timezone": "Europe/London"})
    assert r.status_code == 422 and "daylight saving" in r.text
    r = await client.put("/api/v1/settings/tenant-timezone", json={"timezone": "UTC"})
    assert r.status_code == 200 and r.json()["source"] == "setting"
    assert "Rebuild" in r.json()["note"]
    assert (await client.get("/api/v1/settings/tenant-timezone")).json()["timezone"] == "UTC"
