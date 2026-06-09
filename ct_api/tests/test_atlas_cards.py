import pytest_asyncio


@pytest_asyncio.fixture
async def board_with_card(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    card = (await client.post(f"/api/v1/boards/{bid}/cards", json={"key": "otd"})).json()
    return bid, card


async def test_patch_card_edits_title_and_span(client, board_with_card):
    _, card = board_with_card
    r = await client.patch(f"/api/v1/cards/{card['id']}", json={"title": "Renamed", "span": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Renamed" and body["span"] == 2


async def test_patch_card_refresh_reseeds_data(client, board_with_card):
    _, card = board_with_card
    r = await client.patch(f"/api/v1/cards/{card['id']}", json={"refresh": True})
    assert r.status_code == 200
    # otd is deterministic, so refreshed data equals the seed value
    assert r.json()["data"]["value"] == "94.2"


async def test_duplicate_card_inserts_after(client, board_with_card):
    bid, card = board_with_card
    r = await client.post(f"/api/v1/cards/{card['id']}/duplicate")
    assert r.status_code == 201
    dup = r.json()
    assert dup["id"] != card["id"] and dup["key"] == "otd" and dup["position"] == 1
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert len(cards) == 2


async def test_delete_card(client, board_with_card):
    bid, card = board_with_card
    r = await client.delete(f"/api/v1/cards/{card['id']}")
    assert r.status_code == 204
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert cards == []


async def test_mutations_on_missing_card_404(client):
    assert (await client.patch("/api/v1/cards/nope", json={"title": "x"})).status_code == 404
    assert (await client.delete("/api/v1/cards/nope")).status_code == 404
    assert (await client.post("/api/v1/cards/nope/duplicate")).status_code == 404
