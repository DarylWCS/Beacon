import pytest

PAYLOAD = {
    "name": "alx_demand_by_site",
    "description": "Demand volumes for anyLogistix network optimization",
    "sql_template": (
        "SELECT site, toDate(timestamp) AS day, count() AS demand "
        "FROM {db}.task_completed_raw "
        "WHERE timestamp >= %(from)s AND timestamp < %(to)s "
        "GROUP BY site, day"
    ),
    "params": [
        {"name": "from", "type": "date", "required": True, "default": None},
        {"name": "to", "type": "date", "required": True, "default": None},
    ],
}


@pytest.mark.asyncio
async def test_create_and_list(client):
    r = await client.post("/api/v1/api-datasets", json=PAYLOAD)
    assert r.status_code == 201
    r2 = await client.get("/api/v1/api-datasets")
    assert r2.status_code == 200
    row = r2.json()[0]
    assert row["name"] == "alx_demand_by_site"
    assert row["enabled"] is True
    assert row["params"][0]["name"] == "from"


@pytest.mark.asyncio
async def test_duplicate_name_conflict(client):
    await client.post("/api/v1/api-datasets", json=PAYLOAD)
    r = await client.post("/api/v1/api-datasets", json=PAYLOAD)
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_delete(client):
    r = await client.post("/api/v1/api-datasets", json=PAYLOAD)
    ds_id = r.json()["id"]
    assert (await client.delete(f"/api/v1/api-datasets/{ds_id}")).status_code == 204
    assert (await client.get("/api/v1/api-datasets")).json() == []
