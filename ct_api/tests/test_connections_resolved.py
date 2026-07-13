import importlib

import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    # NOTE: We deliberately do NOT `importlib.reload(app.config)` here.
    # `app.main` (and therefore `app.api.routes.connections`, which does
    # `from app.config import settings`) is imported exactly once, at
    # conftest.py collection time, and binds a reference to the *original*
    # Settings singleton. Reloading app.config constructs a brand-new
    # Settings() instance that only the freshly-reloaded modules see --
    # connections.py's `settings` name would keep pointing at the stale
    # object, so `settings.internal_token` there would never reflect
    # CT_INTERNAL_TOKEN set here, and the auth check would always 401.
    #
    # Instead we mutate the *existing* singleton in place (monkeypatch
    # auto-restores it after the test), so every module that already holds
    # a reference to it observes the change.
    from app.config import settings

    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("CT_INTERNAL_TOKEN", "tok123")
    monkeypatch.setattr(settings, "secret_key", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "internal_token", "tok123")

    # crypto._fernet() is lru_cache'd, so it must be reset per test to pick
    # up the new secret_key. Reloading app.crypto re-executes
    # `from app.config import settings`, which -- since app.config itself
    # was never reloaded -- rebinds crypto's local name to the very same
    # (now-mutated) singleton object.
    from app import crypto
    importlib.reload(crypto)


async def test_resolved_requires_token(client):
    body = {"name": "db2-r", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    r = await client.get(f"/api/v1/connections/{cid}/resolved")
    assert r.status_code == 401
    r_wrong = await client.get(f"/api/v1/connections/{cid}/resolved", headers={"X-Internal-Token": "nope"})
    assert r_wrong.status_code == 401
    r2 = await client.get(f"/api/v1/connections/{cid}/resolved", headers={"X-Internal-Token": "tok123"})
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["secrets"]["password"] == "p"
    assert body2["id"] == cid
    assert body2["name"] == "db2-r"
    assert body2["conn_type"] == "db2"
    assert body2["params"]["host"] == "h"


async def test_resolved_by_name(client):
    body = {"name": "db2-byname", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    await client.post("/api/v1/connections", json=body)
    r = await client.get("/api/v1/connections/by-name/db2-byname/resolved",
                          headers={"X-Internal-Token": "tok123"})
    assert r.status_code == 200
    assert r.json()["conn_type"] == "db2"
    assert r.json()["secrets"]["password"] == "p"

    r_unauth = await client.get("/api/v1/connections/by-name/db2-byname/resolved")
    assert r_unauth.status_code == 401


async def test_resolved_404_for_unknown_id_and_name(client):
    r = await client.get("/api/v1/connections/does-not-exist/resolved",
                          headers={"X-Internal-Token": "tok123"})
    assert r.status_code == 404
    r2 = await client.get("/api/v1/connections/by-name/does-not-exist/resolved",
                           headers={"X-Internal-Token": "tok123"})
    assert r2.status_code == 404


async def test_resolved_rejects_when_token_unset(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "internal_token", "")
    body = {"name": "db2-unset", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    # Even a request with an empty header value must not be treated as a match.
    r = await client.get(f"/api/v1/connections/{cid}/resolved", headers={"X-Internal-Token": ""})
    assert r.status_code == 401


async def test_resolved_excluded_from_openapi_schema(client):
    schema = (await client.get("/openapi.json")).json()
    paths = schema["paths"]
    assert "/api/v1/connections/{conn_id}/resolved" not in paths
    assert "/api/v1/connections/by-name/{name}/resolved" not in paths
