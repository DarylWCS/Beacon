import pytest


@pytest.mark.asyncio
async def test_get_prefs_returns_defaults(client):
    r = await client.get("/api/v1/prefs")
    assert r.status_code == 200
    p = r.json()
    assert p["theme"] == "calm" and p["density"] == "comfortable"
    assert p["chat_side"] == "right" and p["rail_open"] is True


@pytest.mark.asyncio
async def test_patch_prefs_persists(client):
    r = await client.patch("/api/v1/prefs", json={"theme": "precise", "dotgrid": True})
    assert r.status_code == 200
    assert r.json()["theme"] == "precise" and r.json()["dotgrid"] is True
    # round-trip
    assert (await client.get("/api/v1/prefs")).json()["theme"] == "precise"
