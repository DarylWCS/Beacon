from catalog import build_datasets

EVENT_TYPES = [
    {"name": "Task Completed",
     "fields": [{"name": "Task Id", "type": "number"},
                {"name": "Employee Code", "type": "string"}],
     "enable_current_table": True,
     "current_entity_key": ["Task Id"], "current_version_field": None},
    {"name": "Adjustment", "fields": [{"name": "Qty", "type": "number"}],
     "enable_current_table": False,
     "current_entity_key": [], "current_version_field": None},
]

DEFINED = [
    {"name": "alx_demand_by_site", "description": "demand", "enabled": True,
     "sql_template": "SELECT 1", "params": [{"name": "from", "type": "date",
                                             "required": True, "default": None}]},
    {"name": "disabled_one", "description": None, "enabled": False,
     "sql_template": "SELECT 1", "params": []},
]


def test_build_datasets_auto_and_defined():
    ds = build_datasets(EVENT_TYPES, DEFINED)
    assert set(ds) == {"task_completed_raw", "task_completed_current",
                       "adjustment_raw", "alx_demand_by_site"}
    raw = ds["task_completed_raw"]
    assert raw.kind == "raw"
    assert raw.table == "task_completed_raw"
    assert ("task_id", "Float64") in raw.columns
    assert ("event_id", "String") in raw.columns
    assert raw.time_column == "timestamp"
    cur = ds["task_completed_current"]
    assert cur.kind == "current"
    assert cur.time_column == "version"
    defined = ds["alx_demand_by_site"]
    assert defined.kind == "defined"
    assert defined.sql_template == "SELECT 1"


def test_disabled_defined_dataset_excluded():
    ds = build_datasets([], DEFINED)
    assert "disabled_one" not in ds


def test_list_datasets_filtered_by_scope():
    import hashlib
    from fastapi.testclient import TestClient
    from config import Config
    from main import create_app
    from tests.test_auth import FakeRegistry  # reuse

    key = "ctq_k"
    reg = FakeRegistry({hashlib.sha256(key.encode()).hexdigest():
                        {"id": "c1", "name": "t", "scopes": ["dataset:adjustment_raw"],
                         "rate_limit_per_min": 120, "max_result_rows": 1000}})

    class FakeCatalog:
        def __init__(self, ds): self._ds = ds
        def names(self): return sorted(self._ds)
        def get(self, n): return self._ds.get(n)

    cat = FakeCatalog(build_datasets(EVENT_TYPES, []))
    c = TestClient(create_app(Config(), registry=reg, catalog=cat))
    r = c.get("/v1/datasets", headers={"X-API-Key": key})
    assert r.status_code == 200
    assert [d["name"] for d in r.json()] == ["adjustment_raw"]
