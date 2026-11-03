"""CSV snapshot feeds: a csv connection can be created and a cdc feed switched onto it."""
import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    import importlib
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


def _cdc_feed(**over):
    body = {
        "name": "csv-test-feed", "source_type": "db2",
        "source_config": {"schema": "CSNX", "table": "SCWT_TRUCK"},
        "target_type": "clickhouse", "target_schema": "ct_master", "target_table": "scwt_truck",
        "load_mode": "cdc", "primary_key_columns": ["truck"],
        "columns": [{"source_column": "TRUCK", "source_type": "VARCHAR", "target_column": "truck",
                     "target_type": "text", "nullable": False, "is_primary_key": True, "ordinal": 0}],
    }
    body.update(over)
    return body


async def test_csv_connection_can_be_created(client):
    r = await client.post("/api/v1/connections", json={
        "name": "csv-customer", "conn_type": "csv", "fields": {"root": "/data/csv"}})
    assert r.status_code == 201, r.text
    assert r.json()["params"]["root"] == "/data/csv"


async def test_cdc_feed_switches_to_csv_connection(client):
    conn_id = (await client.post("/api/v1/connections", json={
        "name": "csv-customer", "conn_type": "csv", "fields": {"root": "/data/csv"}})).json()["id"]
    r = await client.post("/api/v1/batch-feeds", json=_cdc_feed())
    assert r.status_code == 201, r.text
    feed_id = r.json()["id"]
    r = await client.put(f"/api/v1/batch-feeds/{feed_id}", json={
        "source_type": "csv", "source_connection_id": conn_id,
        "source_config": {"file": "{table}.csv", "encoding": "cp1252", "null_token": "(null)"}})
    assert r.status_code == 200, r.text
    assert r.json()["source_type"] == "csv"


async def test_csv_source_refused_outside_cdc(client):
    r = await client.post("/api/v1/batch-feeds", json=_cdc_feed(
        name="csv-not-cdc", source_type="csv", load_mode="snapshot_append",
        schedule_cron="0 1 * * *", snapshot_date_column="snapshot_date"))
    assert r.status_code == 400, r.text


def _csv_feed(name, **cfg):
    return _cdc_feed(name=name, source_type="csv",
                     source_config={"file": "SCWT_SHIP_HDR.csv", **cfg})


async def test_final_state_is_stored(client):
    r = await client.post("/api/v1/batch-feeds", json=_csv_feed("ship-final", final_state=True))
    assert r.status_code == 201, r.text
    assert r.json()["source_config"]["final_state"] is True


async def test_final_state_must_be_a_boolean(client):
    r = await client.post("/api/v1/batch-feeds", json=_csv_feed("ship-final-str", final_state="yes"))
    assert r.status_code == 400, r.text


async def test_final_state_refused_on_an_audit_feed(client):
    r = await client.post("/api/v1/batch-feeds", json=_csv_feed(
        "pallet-final", final_state=True, audit={"file": "SCWA_PALLET.csv"}))
    assert r.status_code == 400, r.text
    feed_id = (await client.post("/api/v1/batch-feeds", json=_csv_feed(
        "pallet-audit", audit={"file": "SCWA_PALLET.csv"}))).json()["id"]
    r = await client.put(f"/api/v1/batch-feeds/{feed_id}", json={"source_config": {
        "file": "SCWT_PALLET.csv", "audit": {"file": "SCWA_PALLET.csv"}, "final_state": True}})
    assert r.status_code == 400, r.text
