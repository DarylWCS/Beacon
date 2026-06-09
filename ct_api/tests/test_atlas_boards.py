import pytest
from app.models.atlas import Board, Card, Alert, AlertRead, UserPref


def test_models_have_expected_tables():
    assert Board.__tablename__ == "atlas_boards"
    assert Card.__tablename__ == "atlas_cards"
    assert Alert.__tablename__ == "atlas_alerts"
    assert AlertRead.__tablename__ == "atlas_alert_reads"
    assert UserPref.__tablename__ == "atlas_user_prefs"


@pytest.mark.asyncio
async def test_create_list_board_and_add_card(client):
    # empty initially
    r = await client.get("/api/v1/boards")
    assert r.status_code == 200 and r.json() == []

    # create board
    r = await client.post("/api/v1/boards", json={"name": "My board", "icon": "home"})
    assert r.status_code == 201
    board = r.json()
    assert board["name"] == "My board" and board["cards"] == []
    bid = board["id"]

    # add a card from a library key
    r = await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})
    assert r.status_code == 201
    card = r.json()
    assert card["type"] == "kpi" and card["key"] == "otd" and card["position"] == 0
    assert card["data"]["value"] == "94.2"

    # board now reports the card
    r = await client.get("/api/v1/boards")
    assert len(r.json()[0]["cards"]) == 1


@pytest.mark.asyncio
async def test_add_card_unknown_key_returns_404(client):
    r = await client.post("/api/v1/boards", json={"name": "B"})
    bid = r.json()["id"]
    r = await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "nope"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_add_card_to_missing_board_returns_404(client):
    r = await client.post("/api/v1/boards/missing/cards", json={"key": "otd"})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_get_library(client):
    r = await client.get("/api/v1/library")
    assert r.status_code == 200
    groups = r.json()
    assert groups[0]["group"] == "Summary stats"
    assert any(it["key"] == "otd" for it in groups[0]["items"])


@pytest.mark.asyncio
async def test_reorder_cards(client):
    r = await client.post("/api/v1/boards", json={"name": "B"})
    bid = r.json()["id"]
    c1 = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})).json()
    c2 = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "fillrate"})).json()
    # swap positions
    r = await client.patch(f"/api/v1/boards/{bid}/cards",
                           json=[{"id": c1["id"], "position": 1}, {"id": c2["id"], "position": 0}])
    assert r.status_code == 200
    cards = (await client.get("/api/v1/boards")).json()[0]["cards"]
    assert [c["key"] for c in cards] == ["fillrate", "otd"]


@pytest.mark.asyncio
async def test_reorder_rejects_card_not_on_board(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})
    # an id that isn't a card on this board must be rejected, not silently ignored
    r = await client.patch(f"/api/v1/boards/{bid}/cards",
                           json=[{"id": "not-a-real-card", "position": 0}])
    assert r.status_code == 422
