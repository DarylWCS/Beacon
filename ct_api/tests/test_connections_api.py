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


async def test_create_then_get_masks_secret(client):
    body = {"name": "ch-cloud", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": "ct", "database": "d", "secure": True, "password": "pw"}}
    r = await client.post("/api/v1/connections", json=body)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["params"]["host"] == "h"
    assert "password" not in data["params"]
    assert data["has_secret"]["password"] is True
    assert "pw" not in r.text

    r2 = await client.get(f"/api/v1/connections/{data['id']}")
    assert "pw" not in r2.text


async def test_patch_blank_secret_preserves(client):
    body = {"name": "db2-a", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "orig"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    # patch without password -> preserved
    r = await client.patch(f"/api/v1/connections/{cid}", json={"fields": {"host": "h2"}})
    assert r.status_code == 200
    assert r.json()["params"]["host"] == "h2"
    assert r.json()["has_secret"]["password"] is True


async def test_patch_same_name_is_allowed(client):
    # Re-submitting the unchanged name (the UI always sends it) must not trip
    # the rename guard.
    body = {"name": "keep-name", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    r = await client.patch(f"/api/v1/connections/{cid}", json={"name": "keep-name", "fields": {"host": "h2"}})
    assert r.status_code == 200, r.text
    assert r.json()["params"]["host"] == "h2"


async def test_patch_rename_rejected(client):
    # F10: renaming is rejected (409) because connections may be referenced by
    # name (e.g. CDC_SOURCE_CONNECTION); a silent rename would orphan that ref.
    body = {"name": "orig-name", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    r = await client.patch(f"/api/v1/connections/{cid}", json={"name": "new-name"})
    assert r.status_code == 409


async def test_delete_blocked_when_referenced(client, db_session):
    # create a connection, attach to a feed, expect 409 on delete.
    #
    # NOTE: BatchFeedCreate/the /api/v1/batch-feeds route don't accept
    # source_connection_id/target_connection_id yet -- that wiring is Task 7's
    # job (see docs/superpowers/plans/2026-07-13-named-connections.md). Posting
    # it through that API today gets silently dropped by Pydantic, so the feed
    # is inserted via the ORM directly here to genuinely exercise this router's
    # delete-guard query against BatchFeed.source_connection_id/target_connection_id.
    from app.models.batch_feed import BatchFeed

    body = {"name": "db2-ref", "conn_type": "db2",
            "fields": {"host": "h", "port": "50000", "database": "D", "user": "u", "password": "p"}}
    cid = (await client.post("/api/v1/connections", json=body)).json()["id"]
    feed = BatchFeed(
        name="f1", source_type="db2", source_config={"schema": "S", "table": "T"},
        target_type="postgres", target_schema="s", target_table="t",
        load_mode="full_refresh", schedule_cron="0 * * * *",
        source_connection_id=cid,
    )
    db_session.add(feed)
    await db_session.commit()

    r = await client.delete(f"/api/v1/connections/{cid}")
    assert r.status_code == 409
