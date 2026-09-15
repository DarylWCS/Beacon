import hashlib

from fastapi.testclient import TestClient

from catalog import Dataset
from config import Config
from main import create_app
from tests.test_auth import FakeRegistry

KEY = "ctq_fmt"
REG = FakeRegistry({hashlib.sha256(KEY.encode()).hexdigest():
                    {"id": "c1", "name": "t", "scopes": ["dataset:*"],
                     "rate_limit_per_min": 1000, "max_result_rows": 1000}})


class FakeCh:
    database = "ct_events"
    def raw_stream(self, sql, params=None, fmt="CSVWithNames"):
        self.last_fmt = fmt
        yield b"event_id,employee_code\n"
        yield b"e1,DJF\n"
    def query(self, sql, params=None):
        raise AssertionError("json path should not be used")


class FakeCatalog:
    _d = Dataset(name="task_completed_raw", kind="raw", table="task_completed_raw",
                 columns=[("event_id", "String"), ("employee_code", "String")],
                 time_column=None)
    def get(self, n): return self._d if n == self._d.name else None
    def names(self): return [self._d.name]


def _client():
    ch = FakeCh()
    app = create_app(Config(), registry=REG, catalog=FakeCatalog(), ch=ch)
    return TestClient(app), ch


def test_csv_stream():
    c, ch = _client()
    r = c.get("/v1/datasets/task_completed_raw?format=csv",
              headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.text == "event_id,employee_code\ne1,DJF\n"
    assert ch.last_fmt == "CSVWithNames"


def test_ndjson_stream_uses_jsoneachrow():
    c, ch = _client()
    r = c.get("/v1/datasets/task_completed_raw?format=ndjson",
              headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert ch.last_fmt == "JSONEachRow"


def test_unknown_format_400():
    c, _ = _client()
    r = c.get("/v1/datasets/task_completed_raw?format=parquet",
              headers={"X-API-Key": KEY})
    assert r.status_code == 400
