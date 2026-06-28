import pytest
from app.models.atlas import Board, Card


async def _seed_board_with_kpi(db_session):
    board = Board(id="b1", name="Ops", owner="maya")
    db_session.add(board)
    db_session.add(Card(id="c1", board_id="b1", key="otd", type="kpi",
                        title="On-time", span=1, position=0, data={"value": "1"}))
    await db_session.commit()


@pytest.mark.asyncio
async def test_card_binding_defaults_null(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.get("/api/v1/boards")
    assert resp.status_code == 200, resp.text
    card = resp.json()[0]["cards"][0]
    assert card["metric_binding"] is None


@pytest.mark.asyncio
async def test_patch_card_sets_binding_and_roundtrips(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"] == binding

    again = await client.get("/api/v1/boards")
    assert again.json()[0]["cards"][0]["metric_binding"] == binding


@pytest.mark.asyncio
async def test_patch_other_field_preserves_binding(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    # a later partial update of an unrelated field must NOT clobber the binding
    await client.patch("/api/v1/cards/c1", json={"title": "Updated"})
    again = await client.get("/api/v1/boards")
    card = again.json()[0]["cards"][0]
    assert card["metric_binding"] == binding
    assert card["title"] == "Updated"
