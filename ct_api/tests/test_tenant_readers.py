import pytest

from app.clickhouse import get_ch_admin
from app.main import app


class FakeCh:
    def __init__(self, current=()):
        self.current = list(current)
        self.inserts, self.commands = [], []

    def query(self, sql, parameters=None):
        assert "FROM ct_admin.tenant_users FINAL WHERE is_deleted = 0" in sql
        return type("R", (), {"result_rows": [(u,) for u in self.current]})()

    def insert(self, table, rows, column_names=None):
        self.inserts.append((table, rows, column_names))

    def command(self, sql):
        self.commands.append(sql)


@pytest.fixture
def fake(client):
    ch = FakeCh(current=["old_analyst"])
    app.dependency_overrides[get_ch_admin] = lambda: (lambda: ch)
    return ch


async def _tenants(client):
    await client.post("/api/v1/tenants", json={"id": 1, "name": "T1", "timezone": "UTC"})
    await client.post("/api/v1/tenants", json={"id": 2, "name": "T2", "timezone": "UTC"})


@pytest.mark.asyncio
async def test_set_reader_writes_mapping_and_removes_stale(client, fake):
    await _tenants(client)
    r = await client.put("/api/v1/tenants/readers/test_analyst", json={"tenant_id": 1})
    assert r.status_code == 200 and r.json()["synced"] is True
    table, rows, cols = fake.inserts[-1]
    assert table == "ct_admin.tenant_users" and cols == ["user", "tenant_id", "version", "is_deleted"]
    assert [(u, t, d) for u, t, _, d in rows] == [("test_analyst", 1, 0), ("old_analyst", 0, 1)]
    assert fake.commands[-1] == "SYSTEM RELOAD DICTIONARY ct_admin.tenant_of_user"


@pytest.mark.asyncio
async def test_disabling_a_tenant_drops_its_readers(client, fake):
    await _tenants(client)
    await client.put("/api/v1/tenants/readers/a", json={"tenant_id": 1})
    await client.put("/api/v1/tenants/readers/b", json={"tenant_id": 2})
    fake.current = ["a", "b"]
    await client.put("/api/v1/tenants/2", json={"enabled": False})
    rows = fake.inserts[-1][1]
    assert sorted((u, d) for u, _, _, d in rows) == [("a", 0), ("b", 1)]


@pytest.mark.asyncio
async def test_reader_validation_and_delete(client, fake):
    await _tenants(client)
    assert (await client.put("/api/v1/tenants/readers/bad name", json={"tenant_id": 1})).status_code == 422
    assert (await client.put("/api/v1/tenants/readers/x", json={"tenant_id": 9})).status_code == 404
    await client.put("/api/v1/tenants/readers/sql-console:a@b.com", json={"tenant_id": 1})
    assert [r["clickhouse_user"] for r in (await client.get("/api/v1/tenants/readers")).json()] == ["sql-console:a@b.com"]
    r = await client.delete("/api/v1/tenants/readers/sql-console:a@b.com")
    assert r.status_code == 200 and r.json()["readers"] == []
    assert (await client.delete("/api/v1/tenants/readers/nobody")).status_code == 404


@pytest.mark.asyncio
async def test_failed_sync_is_reported_not_raised(client):
    await _tenants(client)
    r = await client.put("/api/v1/tenants/readers/test_analyst", json={"tenant_id": 1})
    assert r.status_code == 200
    assert r.json()["synced"] is False and "no ClickHouse" in r.json()["sync_error"]
    assert r.json()["readers"] == [{"clickhouse_user": "test_analyst", "tenant_id": 1}]
