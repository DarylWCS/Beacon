import pytest


@pytest.mark.asyncio
async def test_create_event_type_defaults_current_disabled(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Shipment Line",
        "description": "",
        "fields": [{"name": "Shipment", "type": "string"}, {"name": "Maint Timestamp", "type": "date"}],
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["enable_current_table"] is False
    assert body["current_entity_key"] == []
    assert body["current_version_field"] is None


@pytest.mark.asyncio
async def test_create_with_current_table_enabled_roundtrips(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Perform a Pick",
        "fields": [{"name": "Assignment", "type": "string"}, {"name": "Pick Qty", "type": "number"}],
        "enable_current_table": True,
        "current_entity_key": ["Assignment"],
        "current_version_field": "Pick Qty",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["enable_current_table"] is True
    assert body["current_entity_key"] == ["Assignment"]
    assert body["current_version_field"] == "Pick Qty"


@pytest.mark.asyncio
async def test_enable_without_entity_key_is_422(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Bad One",
        "fields": [{"name": "A", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": [],
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_entity_key_field_must_exist_is_422(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Bad Two",
        "fields": [{"name": "A", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": ["Nonexistent"],
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_version_field_must_exist_is_422(client):
    resp = await client.post("/api/v1/event-types", json={
        "name": "Bad Three",
        "fields": [{"name": "A", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": ["A"],
        "current_version_field": "Nope",
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_update_can_enable_current_table(client):
    create = await client.post("/api/v1/event-types", json={
        "name": "Updatable",
        "fields": [{"name": "K", "type": "string"}],
    })
    et_id = create.json()["id"]
    resp = await client.put(f"/api/v1/event-types/{et_id}", json={
        "enable_current_table": True,
        "current_entity_key": ["K"],
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["enable_current_table"] is True
    assert resp.json()["current_entity_key"] == ["K"]


@pytest.mark.asyncio
async def test_update_can_disable_current_table(client):
    create = await client.post("/api/v1/event-types", json={
        "name": "DisableMe",
        "fields": [{"name": "K", "type": "string"}],
        "enable_current_table": True,
        "current_entity_key": ["K"],
    })
    et_id = create.json()["id"]
    resp = await client.put(f"/api/v1/event-types/{et_id}", json={
        "enable_current_table": False,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["enable_current_table"] is False


@pytest.mark.asyncio
async def test_update_can_clear_version_field(client):
    create = await client.post("/api/v1/event-types", json={
        "name": "ClearVersion",
        "fields": [{"name": "K", "type": "string"}, {"name": "V", "type": "number"}],
        "enable_current_table": True,
        "current_entity_key": ["K"],
        "current_version_field": "V",
    })
    et_id = create.json()["id"]
    resp = await client.put(f"/api/v1/event-types/{et_id}", json={
        "current_version_field": None,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["current_version_field"] is None
