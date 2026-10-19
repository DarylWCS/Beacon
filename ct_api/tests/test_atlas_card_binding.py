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
    assert resp.json()["metric_binding"] == {**binding, "good": "up", "group_by": None, "filters": None,
                                                  "ignore_board": False,
                                                  "target": None, "horizontal": None, "sort": None,
                                                  "compare_last_year": None,
                                                  "variant": None, "show": None}

    again = await client.get("/api/v1/boards")
    assert again.json()[0]["cards"][0]["metric_binding"] == {**binding, "good": "up", "group_by": None, "filters": None,
                                                  "ignore_board": False,
                                                  "target": None, "horizontal": None, "sort": None,
                                                  "compare_last_year": None,
                                                  "variant": None, "show": None}


@pytest.mark.asyncio
async def test_patch_other_field_preserves_binding(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    # a later partial update of an unrelated field must NOT clobber the binding
    await client.patch("/api/v1/cards/c1", json={"title": "Updated"})
    again = await client.get("/api/v1/boards")
    card = again.json()[0]["cards"][0]
    assert card["metric_binding"] == {**binding, "good": "up", "group_by": None, "filters": None,
                                                  "ignore_board": False,
                                                  "target": None, "horizontal": None, "sort": None,
                                                  "compare_last_year": None,
                                                  "variant": None, "show": None}
    assert card["title"] == "Updated"


@pytest.mark.asyncio
async def test_patch_metric_binding_null_clears_binding(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": None})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"] is None
    again = await client.get("/api/v1/boards")
    assert again.json()[0]["cards"][0]["metric_binding"] is None


@pytest.mark.asyncio
async def test_binding_good_roundtrips(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h", "good": "down"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"]["good"] == "down"


@pytest.mark.asyncio
async def test_binding_good_defaults_up(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "pick_count", "window": "24h", "bucket": "1h"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.json()["metric_binding"]["good"] == "up"


@pytest.mark.asyncio
async def test_binding_group_by_roundtrips(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "m", "window": "24h", "bucket": "1h", "good": "up", "group_by": "Warehouse"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.status_code == 200, resp.text
    assert resp.json()["metric_binding"]["group_by"] == "Warehouse"


@pytest.mark.asyncio
async def test_binding_group_by_defaults_none(client, db_session):
    await _seed_board_with_kpi(db_session)
    binding = {"metric_id": "m", "window": "24h", "bucket": "1h"}
    resp = await client.patch("/api/v1/cards/c1", json={"metric_binding": binding})
    assert resp.json()["metric_binding"]["group_by"] is None


@pytest.mark.asyncio
async def test_patch_type_changes_type_and_resets_data(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"type": "bar"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["type"] == "bar"
    assert body["data"] == {"labels": [], "values": []}


@pytest.mark.asyncio
async def test_patch_same_type_leaves_data(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"type": "kpi"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == {"value": "1"}  # unchanged


@pytest.mark.asyncio
async def test_patch_type_omitted_leaves_data(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"title": "Renamed"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == {"value": "1"}


@pytest.mark.asyncio
async def test_patch_invalid_type_422(client, db_session):
    await _seed_board_with_kpi(db_session)
    resp = await client.patch("/api/v1/cards/c1", json={"type": "pie"})
    assert resp.status_code == 422
