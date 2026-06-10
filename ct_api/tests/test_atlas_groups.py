import pytest


@pytest.mark.asyncio
async def test_group_crud_and_membership(client):
    # no groups initially
    r = await client.get("/api/v1/groups")
    assert r.status_code == 200 and r.json() == []

    # create a group
    r = await client.post("/api/v1/groups", json={"name": "Operations"})
    assert r.status_code == 201
    g = r.json()
    assert g["name"] == "Operations" and g["position"] == 0
    gid = g["id"]

    # create a board inside the group, and one outside
    b1 = (await client.post("/api/v1/boards", json={"name": "Daily ops", "group_id": gid})).json()
    b2 = (await client.post("/api/v1/boards", json={"name": "Sales"})).json()
    assert b1["group_id"] == gid
    assert b2["group_id"] is None

    # rename the group
    r = await client.patch(f"/api/v1/groups/{gid}", json={"name": "Ops"})
    assert r.status_code == 200 and r.json()["name"] == "Ops"

    # move b2 into the group, then back out
    r = await client.patch(f"/api/v1/boards/{b2['id']}/group", json={"group_id": gid})
    assert r.status_code == 200 and r.json()["group_id"] == gid
    r = await client.patch(f"/api/v1/boards/{b2['id']}/group", json={"group_id": None})
    assert r.status_code == 200 and r.json()["group_id"] is None


@pytest.mark.asyncio
async def test_move_to_unknown_group_404(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.patch(f"/api/v1/boards/{bid}/group", json={"group_id": "nope"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_group_orphans_its_boards(client):
    gid = (await client.post("/api/v1/groups", json={"name": "G"})).json()["id"]
    bid = (await client.post("/api/v1/boards", json={"name": "B", "group_id": gid})).json()["id"]

    r = await client.delete(f"/api/v1/groups/{gid}")
    assert r.status_code == 204

    # the board survives, now ungrouped
    boards = (await client.get("/api/v1/boards")).json()
    survivor = next(b for b in boards if b["id"] == bid)
    assert survivor["group_id"] is None
    # the group is gone
    assert (await client.get("/api/v1/groups")).json() == []


@pytest.mark.asyncio
async def test_rename_and_delete_board(client):
    bid = (await client.post("/api/v1/boards", json={"name": "Old"})).json()["id"]
    await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})

    # rename
    r = await client.patch(f"/api/v1/boards/{bid}", json={"name": "New name"})
    assert r.status_code == 200 and r.json()["name"] == "New name"

    # delete (cascades the card)
    r = await client.delete(f"/api/v1/boards/{bid}")
    assert r.status_code == 204
    assert (await client.get("/api/v1/boards")).json() == []


@pytest.mark.asyncio
async def test_delete_missing_board_404(client):
    r = await client.delete("/api/v1/boards/missing")
    assert r.status_code == 404
