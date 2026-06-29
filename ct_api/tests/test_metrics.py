import pytest
from app.models.accumulator import Accumulator


async def _seed_accumulator(db_session, acc_id="picks"):
    db_session.add(Accumulator(
        id=acc_id, display_name="Picks", type="COUNT",
        event_sources=[{"event_type": "Perform a Pick", "field": ""}], filter="", group_by=[],
    ))
    await db_session.commit()


@pytest.mark.asyncio
async def test_create_metric_valid_formula_201(client, db_session):
    await _seed_accumulator(db_session)
    resp = await client.post("/api/v1/metrics", json={
        "id": "picks_metric", "display_name": "Picks", "formula": "picks", "unit": ""})
    assert resp.status_code == 201, resp.text


@pytest.mark.asyncio
async def test_create_metric_unknown_accumulator_422(client, db_session):
    resp = await client.post("/api/v1/metrics", json={
        "id": "bad", "display_name": "Bad", "formula": "ghost / other", "unit": ""})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_metric_unsafe_formula_422(client, db_session):
    resp = await client.post("/api/v1/metrics", json={
        "id": "bad2", "display_name": "Bad2", "formula": "__import__('os')", "unit": ""})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_metric_duplicate_id_409(client, db_session):
    await _seed_accumulator(db_session)
    body = {"id": "dup", "display_name": "Dup", "formula": "picks", "unit": ""}
    assert (await client.post("/api/v1/metrics", json=body)).status_code == 201
    assert (await client.post("/api/v1/metrics", json=body)).status_code == 409


@pytest.mark.asyncio
async def test_update_metric_formula_validated_422(client, db_session):
    await _seed_accumulator(db_session)
    await client.post("/api/v1/metrics", json={
        "id": "m", "display_name": "M", "formula": "picks", "unit": ""})
    resp = await client.put("/api/v1/metrics/m", json={"formula": "ghost"})
    assert resp.status_code == 422
