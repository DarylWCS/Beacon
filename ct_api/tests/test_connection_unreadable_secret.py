"""A connection whose stored password no longer decrypts must not break the page.

This reproduces a real trap. CT_SECRET_KEY was regenerated while six connections held
secrets encrypted under the previous key. GET /connections decrypts every row to build
its response, so one bad row returned 500 and the Connections page hung on "loading" --
which meant the one screen that could repair the connection was the screen you could not
open. Recovering needed direct database surgery.
"""
import importlib

import pytest
from cryptography.fernet import Fernet


def _rekey(monkeypatch, key: str | None = None) -> str:
    """Point the app at a Fernet key, reloading the modules that cache it."""
    key = key or Fernet.generate_key().decode()
    monkeypatch.setenv("CT_SECRET_KEY", key)
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)
    return key


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    return _rekey(monkeypatch)


CONN = {
    "name": "ch-rekey", "conn_type": "clickhouse",
    "fields": {"host": "h", "port": "8443", "user": "ct",
               "database": "d", "secure": True, "password": "original-pw"},
}


async def test_listing_survives_a_secret_written_under_another_key(client, monkeypatch):
    created = await client.post("/api/v1/connections", json=CONN)
    assert created.status_code == 201
    assert created.json()["secrets_readable"] is True

    _rekey(monkeypatch)          # the key changes; the stored secret becomes unreadable

    listed = await client.get("/api/v1/connections")
    assert listed.status_code == 200, "one unreadable secret must not fail the whole list"
    row = next(c for c in listed.json() if c["name"] == "ch-rekey")
    assert row["secrets_readable"] is False
    assert row["has_secret"] == {"password": False}
    # everything non-secret still shows, so the connection stays identifiable and editable
    assert row["params"]["host"] == "h"


async def test_a_single_connection_still_loads(client, monkeypatch):
    cid = (await client.post("/api/v1/connections", json=CONN)).json()["id"]
    _rekey(monkeypatch)
    r = await client.get(f"/api/v1/connections/{cid}")
    assert r.status_code == 200
    assert r.json()["secrets_readable"] is False


async def test_entering_a_new_password_repairs_it(client, monkeypatch):
    """The way out of the trap: the edit page can replace a secret it cannot read."""
    cid = (await client.post("/api/v1/connections", json=CONN)).json()["id"]
    _rekey(monkeypatch)

    patched = await client.patch(f"/api/v1/connections/{cid}",
                                 json={"fields": {"password": "new-pw"}})
    assert patched.status_code == 200, "replacing an unreadable secret must not raise"
    assert patched.json()["secrets_readable"] is True
    assert patched.json()["has_secret"] == {"password": True}

    again = await client.get(f"/api/v1/connections/{cid}")
    assert again.json()["secrets_readable"] is True


async def test_healthy_connections_are_unaffected(client):
    created = await client.post("/api/v1/connections", json=CONN)
    assert created.json()["secrets_readable"] is True
    listed = await client.get("/api/v1/connections")
    assert all(c["secrets_readable"] for c in listed.json())
