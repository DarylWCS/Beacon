import hashlib

from fastapi.testclient import TestClient

from audit import AUDIT_DDL, AuditBuffer
from config import Config
from main import create_app
from tests.test_auth import FakeRegistry

KEY = "ctq_audit"
REG = FakeRegistry({hashlib.sha256(KEY.encode()).hexdigest():
                    {"id": "c1", "name": "t", "scopes": ["dataset:*"],
                     "rate_limit_per_min": 1000, "max_result_rows": 100}})


class FakeCh:
    database = "ct_events"
    def __init__(self):
        self.inserted, self.commands = [], []
    def command(self, sql):
        self.commands.append(sql)
    def insert(self, table, rows, column_names):
        self.inserted.append((table, rows, column_names))
    def ping(self):
        return True
    def describe_target(self):
        return {"host": "fake", "database": self.database, "username": "", "secure": False}
    def query(self, sql, params=None):
        class R:
            column_names = ["event_id"]
            result_rows = [("e1",)]
        return R()


def test_ddl_names_and_engine():
    assert "api_audit_log" in AUDIT_DDL
    assert "MergeTree" in AUDIT_DDL


def test_record_and_flush():
    ch = FakeCh()
    buf = AuditBuffer(Config(), ch)
    buf.record({"client_id": "c1", "client_name": "t", "endpoint": "/v1/datasets/x",
                "dataset": "x", "query_text": "SELECT 1", "params": "{}",
                "rows_returned": 1, "bytes_sent": 10, "duration_ms": 5,
                "status": 200, "error_class": "", "source_ip": "1.2.3.4",
                "auth_method": "api_key"})
    assert buf.stats()["pending"] == 1
    buf.flush()
    assert buf.stats()["pending"] == 0
    assert len(ch.inserted) == 1
    table, rows, cols = ch.inserted[0]
    assert table == "api_audit_log"
    assert rows[0][cols.index("client_id")] == "c1"


def test_flush_failure_drops_and_counts(monkeypatch):
    ch = FakeCh()
    monkeypatch.setattr(ch, "insert",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    buf = AuditBuffer(Config(), ch)
    buf.record({"client_id": "c1", "status": 200})
    buf.flush()  # must not raise
    assert buf.stats()["dropped"] == 1


def test_middleware_records_authed_request():
    ch = FakeCh()
    buf = AuditBuffer(Config(), ch)

    class FakeCatalog:
        def names(self): return []
        def get(self, n): return None

    app = create_app(Config(), registry=REG, catalog=FakeCatalog(), ch=ch, audit=buf)
    c = TestClient(app)
    c.get("/v1/datasets", headers={"X-API-Key": KEY})
    assert buf.stats()["pending"] == 1
    c.get("/healthz")  # not audited
    assert buf.stats()["pending"] == 1


def test_middleware_records_rows_returned_for_json_dataset_response():
    # Security-review finding: rows_returned was hardcoded to 0 for every
    # response, even the JSON dataset path where the handler already knows
    # the row count.
    from catalog import Dataset

    ch = FakeCh()
    buf = AuditBuffer(Config(), ch)

    class FakeCatalog:
        _d = Dataset(name="task_completed_raw", kind="raw", table="task_completed_raw",
                     columns=[("event_id", "String"), ("timestamp", "DateTime64(3)")],
                     time_column="timestamp")

        def names(self):
            return [self._d.name]

        def get(self, n):
            return self._d if n == self._d.name else None

    app = create_app(Config(), registry=REG, catalog=FakeCatalog(), ch=ch, audit=buf)
    c = TestClient(app)
    r = c.get("/v1/datasets/task_completed_raw", headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert len(r.json()["data"]) == 1
    assert buf._pending[-1]["rows_returned"] == 1
