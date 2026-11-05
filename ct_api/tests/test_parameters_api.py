"""Operating parameters: the vocabulary, the API, the ClickHouse copy and the seed."""
import pytest

from app.main import app
from app.metrics.ch_builder import get_builder
from app.models.parameter import Parameter
from app.parameters import sync
from app.parameters.keys import ParameterValueError, normalise
from app.tenancy import seed_tenants


class FakeBuilder:
    """Records statements and inserts; `fail` makes every call raise."""
    def __init__(self):
        self.commands, self.inserts, self.fail = [], [], False

    def command(self, sql):
        if self.fail:
            raise ConnectionError("Connection refused")
        self.commands.append(sql)

    def insert(self, table, rows, columns):
        if self.fail:
            raise ConnectionError("Connection refused")
        self.inserts.append((table, rows, columns))


@pytest.fixture
async def builder(db_session, client):
    await seed_tenants(db_session)
    sync.forget_ensured()
    f = FakeBuilder()
    app.dependency_overrides[get_builder] = lambda: f
    yield f
    sync.forget_ensured()


def test_values_are_normalised_by_kind():
    assert normalise("shift_end", "6:05") == ("06:05", 365.0)
    assert normalise("arrival_tolerance_min", " 30 ") == ("30", 30.0)
    assert normalise("receipt_variance_red_pct", "2.50") == ("2.5", 2.5)
    assert normalise("receipt_turnaround_target_min", "480") == ("480", 480.0)
    for key, bad in [("shift_end", "25:00"), ("putaway_backlog_red", "1.5"),
                     ("receipt_variance_red_pct", "-1"), ("nope", "1")]:
        with pytest.raises(ParameterValueError):
            normalise(key, bad)


async def test_create_pushes_the_copy(client, builder):
    r = await client.post("/api/v1/parameters", json={
        "key": "putaway_age_red_min", "value": "120", "facility_code": "1",
        "effective_from": "2026-10-01"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["sync"]["status"] == "synced" and body["parameter"]["value"] == "120"
    table, rows, cols = builder.inserts[-1]
    row = dict(zip(cols, rows[0]))
    assert table == "ct_plan.parameter_values"
    assert (row["key"], row["value_num"], row["unit"], row["is_deleted"]) == ("putaway_age_red_min", 120.0, "min", 0)
    assert any("CREATE ROW POLICY" in c for c in builder.commands)


async def test_a_second_value_for_the_same_scope_and_date_is_a_409(client, builder):
    body = {"key": "shift_start", "value": "06:00", "effective_from": "2026-10-01"}
    assert (await client.post("/api/v1/parameters", json=body)).status_code == 201
    assert (await client.post("/api/v1/parameters", json=body)).status_code == 409


async def test_only_carrier_keys_take_a_carrier(client, builder):
    r = await client.post("/api/v1/parameters", json={"key": "shift_start", "value": "06:00",
                                                       "carrier_code": "DHL"})
    assert r.status_code == 422
    r = await client.post("/api/v1/parameters", json={"key": "carrier_cutoff", "value": "18:30",
                                                       "carrier_code": "DHL"})
    assert r.status_code == 201


async def test_update_and_delete_version_the_copy(client, builder):
    pid = (await client.post("/api/v1/parameters", json={
        "key": "arrival_tolerance_min", "value": "30", "effective_from": "2026-10-01"})).json()["parameter"]["id"]
    r = await client.put(f"/api/v1/parameters/{pid}", json={
        "key": "arrival_tolerance_min", "value": "45", "effective_from": "2026-10-01"})
    assert r.json()["parameter"]["value"] == "45"
    r = await client.put(f"/api/v1/parameters/{pid}", json={
        "key": "arrival_tolerance_min", "value": "45", "effective_from": "2026-10-02"})
    assert r.status_code == 422
    assert (await client.delete(f"/api/v1/parameters/{pid}")).status_code == 200
    versions = [dict(zip(c, rows[0]))["sync_version"] for _, rows, c in builder.inserts]
    assert versions == [1, 2, 3]
    assert dict(zip(builder.inserts[-1][2], builder.inserts[-1][1][0]))["is_deleted"] == 1
    assert (await client.get("/api/v1/parameters")).json() == []


async def test_a_failed_push_stays_pending_until_resync(client, builder):
    builder.fail = True
    r = await client.post("/api/v1/parameters", json={"key": "shift_end", "value": "22:00"})
    assert r.json()["sync"]["status"] == "pending"
    builder.fail = False
    assert (await client.post("/api/v1/parameters/resync")).json()["pushed"] == 1


async def test_the_seed_adds_the_arrival_tolerance_once(db_session):
    assert await sync.seed_parameters(db_session) == 1
    assert await sync.seed_parameters(db_session) == 0
    p = (await db_session.execute(Parameter.__table__.select())).first()
    assert (p.key, p.value) == ("arrival_tolerance_min", "30")
