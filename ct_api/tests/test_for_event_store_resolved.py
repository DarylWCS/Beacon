import importlib
import sys

import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("CT_INTERNAL_TOKEN", "tok")
    # This file sorts alphabetically right after tests/test_crypto.py, whose
    # fixture does `del sys.modules['app.config']` / `['app.crypto']`
    # without ever re-adding them: `from app import config` resolves the
    # already-cached `app.config` attribute on the `app` package without
    # re-importing (the fromlist import shortcut skips the check once the
    # attribute exists), so nothing ever repopulates sys.modules -- and a
    # bare `importlib.reload()` then fails with "module app.config not in
    # sys.modules". `importlib.import_module` doesn't have that shortcut
    # (it always consults sys.modules directly), so force a real import
    # first when the entry is missing; then reload always has something
    # valid to reload, exactly reproducing the intended per-test rotation.
    for mod in ("app.config", "app.crypto"):
        if mod not in sys.modules:
            importlib.import_module(mod)
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


HDR = {"X-Internal-Token": "tok"}


async def _make_ch_conn(client, name="ch-cloud"):
    body = {"name": name, "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "ct_events",
                       "secure": True, "password": "pw"}}
    return (await client.post("/api/v1/connections", json=body)).json()["id"]


async def test_resolved_requires_token(client):
    r = await client.get("/api/v1/connections/for-event-store/resolved")
    assert r.status_code == 401


async def test_resolved_404_when_unset(client):
    r = await client.get("/api/v1/connections/for-event-store/resolved", headers=HDR)
    assert r.status_code == 404


async def test_resolved_returns_secrets(client):
    cid = await _make_ch_conn(client)
    await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    r = await client.get("/api/v1/connections/for-event-store/resolved", headers=HDR)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["conn_type"] == "clickhouse"
    assert data["params"]["host"] == "h"
    assert data["secrets"]["password"] == "pw"


async def test_delete_blocked_when_designated(client):
    cid = await _make_ch_conn(client)
    await client.put("/api/v1/settings/event-clickhouse-connection", json={"connection_id": cid})
    r = await client.delete(f"/api/v1/connections/{cid}")
    assert r.status_code == 409
