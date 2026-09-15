import hashlib
import pytest
from fastapi.testclient import TestClient

from catalog import Dataset
from queries import QueryParamError, build_dataset_sql
from config import Config
from main import create_app
from tests.test_auth import FakeRegistry

KEY = "ctq_testkey123456"
KEY_HASH = hashlib.sha256(KEY.encode()).hexdigest()

RAW = Dataset(name="task_completed_raw", kind="raw", table="task_completed_raw",
              columns=[("event_id", "String"), ("timestamp", "DateTime64(3)"),
                       ("employee_code", "String")],
              time_column="timestamp")

DEFINED = Dataset(name="alx_demand", kind="defined",
                  sql_template="SELECT site, count() c FROM {db}.task_completed_raw "
                               "WHERE timestamp >= %(from)s GROUP BY site",
                  params=[{"name": "from", "type": "date", "required": True,
                           "default": None}])


def test_basic_select_with_range_and_filter():
    sql, binds = build_dataset_sql(RAW, "ct_events",
                                   {"from": "2026-07-01", "to": "2026-07-16",
                                    "employee_code": "DJF", "limit": "10"},
                                   max_rows=1000)
    assert sql == ("SELECT event_id, timestamp, employee_code "
                   "FROM ct_events.task_completed_raw "
                   "WHERE timestamp >= %(p_from)s AND timestamp < %(p_to)s "
                   "AND employee_code = %(f_employee_code)s "
                   "ORDER BY timestamp LIMIT 10 OFFSET 0")
    assert binds == {"p_from": "2026-07-01", "p_to": "2026-07-16",
                     "f_employee_code": "DJF"}


def test_limit_capped_at_max_rows():
    sql, _ = build_dataset_sql(RAW, "ct_events", {"limit": "999999"}, max_rows=500)
    assert "LIMIT 500" in sql


def test_unknown_column_rejected():
    with pytest.raises(QueryParamError):
        build_dataset_sql(RAW, "ct_events", {"nonexistent_col": "x"}, max_rows=10)
    with pytest.raises(QueryParamError):
        build_dataset_sql(RAW, "ct_events", {"columns": "event_id,evil"}, max_rows=10)
    with pytest.raises(QueryParamError):
        build_dataset_sql(RAW, "ct_events", {"order_by": "evil"}, max_rows=10)


def test_defined_dataset_binds_declared_params():
    sql, binds = build_dataset_sql(DEFINED, "ct_events", {"from": "2026-07-01"},
                                   max_rows=100)
    assert sql == ("SELECT * FROM (SELECT site, count() c "
                   "FROM ct_events.task_completed_raw "
                   "WHERE timestamp >= %(from)s GROUP BY site) LIMIT 100 OFFSET 0")
    assert binds == {"from": "2026-07-01"}


def test_defined_dataset_missing_required_param():
    with pytest.raises(QueryParamError):
        build_dataset_sql(DEFINED, "ct_events", {}, max_rows=100)


class FakeChResult:
    def __init__(self, column_names, result_rows):
        self.column_names = column_names
        self.result_rows = result_rows


class FakeChClient:
    def __init__(self, database="ct_events", fail=False):
        self.database = database
        self.fail = fail

    def query(self, sql, params=None):
        if self.fail:
            raise RuntimeError("ClickHouse connection failed")
        return FakeChResult(
            column_names=["event_id", "timestamp", "employee_code"],
            result_rows=[
                ("evt1", "2026-07-15T10:00:00.000", "DJF"),
                ("evt2", "2026-07-15T11:00:00.000", "ABC"),
            ]
        )


class FakeCatalog:
    def __init__(self, datasets):
        self._datasets = {d.name: d for d in datasets}

    def get(self, name):
        return self._datasets.get(name)

    def names(self):
        return sorted(self._datasets.keys())


def _app_with(ch=None, catalog=None, clients=None):
    if clients is None:
        clients = {}
    if ch is None:
        ch = FakeChClient()
    app = create_app(Config(), registry=FakeRegistry(clients) if clients else None,
                     catalog=catalog, ch=ch)
    return TestClient(app)


def test_route_get_dataset_200():
    """Test successful dataset query with 200 response."""
    clients = {
        KEY_HASH: {"id": "c1", "name": "test", "scopes": ["dataset:task_completed_raw"],
                   "rate_limit_per_min": 120, "max_result_rows": 1000}
    }
    catalog = FakeCatalog([RAW])
    app = _app_with(ch=FakeChClient(), catalog=catalog, clients=clients)
    r = app.get("/v1/datasets/task_completed_raw", headers={"X-API-Key": KEY})
    assert r.status_code == 200
    data = r.json()
    assert data["meta"]["name"] == "task_completed_raw"
    assert data["meta"]["row_count"] == 2
    assert len(data["data"]) == 2
    assert data["data"][0]["event_id"] == "evt1"


def test_route_get_dataset_404():
    """Test 404 when dataset doesn't exist."""
    clients = {
        KEY_HASH: {"id": "c1", "name": "test", "scopes": ["dataset:*"],
                   "rate_limit_per_min": 120, "max_result_rows": 1000}
    }
    catalog = FakeCatalog([RAW])
    app = _app_with(ch=FakeChClient(), catalog=catalog, clients=clients)
    r = app.get("/v1/datasets/nonexistent", headers={"X-API-Key": KEY})
    assert r.status_code == 404


def test_route_get_dataset_403():
    """Test 403 when client lacks dataset scope."""
    clients = {
        KEY_HASH: {"id": "c1", "name": "test", "scopes": ["dataset:other"],
                   "rate_limit_per_min": 120, "max_result_rows": 1000}
    }
    catalog = FakeCatalog([RAW])
    app = _app_with(ch=FakeChClient(), catalog=catalog, clients=clients)
    r = app.get("/v1/datasets/task_completed_raw", headers={"X-API-Key": KEY})
    assert r.status_code == 403


def test_defined_dataset_rejects_unknown_param():
    """Test that DEFINED dataset rejects unknown parameters."""
    with pytest.raises(QueryParamError, match="unknown parameter"):
        build_dataset_sql(DEFINED, "ct_events",
                         {"from": "2026-07-01", "bogus": "x"}, max_rows=100)


def test_defined_dataset_offset_applied():
    """Test that DEFINED dataset applies offset in SQL."""
    sql, binds = build_dataset_sql(DEFINED, "ct_events",
                                   {"from": "2026-07-01", "limit": "10", "offset": "20"},
                                   max_rows=100)
    assert sql.endswith("LIMIT 10 OFFSET 20")
    assert binds == {"from": "2026-07-01"}


def test_negative_limit_offset_rejected():
    """Test that negative limit/offset are rejected."""
    with pytest.raises(QueryParamError, match="limit must be positive"):
        build_dataset_sql(RAW, "ct_events", {"limit": "-5"}, max_rows=1000)
    with pytest.raises(QueryParamError, match="offset must be non-negative"):
        build_dataset_sql(RAW, "ct_events", {"offset": "-1"}, max_rows=1000)


def test_empty_columns_rejected():
    """Test that empty columns list is rejected."""
    with pytest.raises(QueryParamError, match="columns must name at least one column"):
        build_dataset_sql(RAW, "ct_events", {"columns": " "}, max_rows=1000)
