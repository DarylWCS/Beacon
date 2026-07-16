import hashlib

import pytest

from app.api.routes.api_clients import generate_key

INTERNAL = {"X-Internal-Token": "test-internal-token"}


def test_generate_key_shape():
    key, prefix, key_hash = generate_key()
    assert key.startswith("ctq_")
    assert prefix == key[:12]
    assert key_hash == hashlib.sha256(key.encode()).hexdigest()


@pytest.mark.asyncio
async def test_create_returns_key_once_then_hidden(client):
    r = await client.post("/api/v1/api-clients", json={
        "name": "anylogistix", "scopes": ["dataset:*", "sql"]})
    assert r.status_code == 201
    body = r.json()
    assert body["api_key"].startswith("ctq_")
    assert body["key_prefix"] == body["api_key"][:12]
    r2 = await client.get("/api/v1/api-clients")
    assert r2.status_code == 200
    listed = r2.json()[0]
    assert "api_key" not in listed
    assert "key_hash" not in listed


@pytest.mark.asyncio
async def test_invalid_scope_rejected(client):
    r = await client.post("/api/v1/api-clients", json={
        "name": "bad", "scopes": ["tables:everything"]})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_revoke_disables_and_stamps(client):
    r = await client.post("/api/v1/api-clients", json={"name": "pbi", "scopes": []})
    cid = r.json()["id"]
    r2 = await client.post(f"/api/v1/api-clients/{cid}/revoke")
    assert r2.status_code == 200
    assert r2.json()["enabled"] is False
    assert r2.json()["revoked_at"] is not None


@pytest.mark.asyncio
async def test_resolved_requires_internal_token_and_filters(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")
    a = await client.post("/api/v1/api-clients", json={"name": "a", "scopes": ["sql"]})
    b = await client.post("/api/v1/api-clients", json={"name": "b", "scopes": []})
    await client.post(f"/api/v1/api-clients/{b.json()['id']}/revoke")

    assert (await client.get("/api/v1/api-clients/resolved")).status_code == 401
    r = await client.get("/api/v1/api-clients/resolved", headers=INTERNAL)
    assert r.status_code == 200
    rows = r.json()
    assert [c["name"] for c in rows] == ["a"]
    assert set(rows[0]) == {"id", "name", "key_hash", "scopes",
                            "rate_limit_per_min", "max_result_rows"}
