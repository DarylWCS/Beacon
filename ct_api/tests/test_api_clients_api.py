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


@pytest.mark.asyncio
async def test_duplicate_name_409(client):
    r1 = await client.post("/api/v1/api-clients", json={"name": "dup", "scopes": []})
    assert r1.status_code == 201
    r2 = await client.post("/api/v1/api-clients", json={"name": "dup", "scopes": []})
    assert r2.status_code == 409
    assert "already exists" in r2.json()["detail"]


@pytest.mark.asyncio
async def test_revoked_client_cannot_be_reenabled_409(client):
    r = await client.post("/api/v1/api-clients", json={"name": "revokable", "scopes": []})
    assert r.status_code == 201
    cid = r.json()["id"]
    r2 = await client.post(f"/api/v1/api-clients/{cid}/revoke")
    assert r2.status_code == 200
    assert r2.json()["enabled"] is False
    r3 = await client.patch(f"/api/v1/api-clients/{cid}", json={"enabled": True})
    assert r3.status_code == 409
    assert "revoked client cannot be re-enabled" in r3.json()["detail"]


@pytest.mark.asyncio
async def test_last_used_endpoint(client, monkeypatch):
    import app.config
    monkeypatch.setattr(app.config.settings, "internal_token", "test-internal-token")

    # Test 401 without internal token
    r_no_token = await client.post("/api/v1/api-clients/last-used", json={"some-id": "2026-07-16T12:00:00+00:00"})
    assert r_no_token.status_code == 401

    # Create a client to update
    r_create = await client.post("/api/v1/api-clients", json={"name": "track-me", "scopes": []})
    assert r_create.status_code == 201
    client_id = r_create.json()["id"]

    # POST with valid token and valid client id
    r_update = await client.post(
        "/api/v1/api-clients/last-used",
        json={client_id: "2026-07-16T12:00:00+00:00"},
        headers=INTERNAL
    )
    assert r_update.status_code == 204

    # Verify last_used_at is updated
    r_get = await client.get("/api/v1/api-clients")
    assert r_get.status_code == 200
    updated_client = next((c for c in r_get.json() if c["id"] == client_id), None)
    assert updated_client is not None
    assert updated_client["last_used_at"] is not None

    # Test that unknown client id is ignored (still 204)
    r_unknown = await client.post(
        "/api/v1/api-clients/last-used",
        json={"unknown-id-12345": "2026-07-16T13:00:00+00:00"},
        headers=INTERNAL
    )
    assert r_unknown.status_code == 204
