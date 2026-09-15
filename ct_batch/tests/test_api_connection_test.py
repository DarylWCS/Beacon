import sys, os, types
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
# ibm_db has no host DLLs; stub it so importing `api` -> `sources` -> `db2` works.
sys.modules.setdefault("ibm_db", types.ModuleType("ibm_db"))
sys.modules.setdefault("ibm_db_dbi", types.ModuleType("ibm_db_dbi"))

from fastapi.testclient import TestClient
import api as api_mod
from sinks import REGISTRY as SINK_REGISTRY
from sources import REGISTRY as SOURCE_REGISTRY


class _FakeScheduler:
    def scheduled_feed_ids(self): return []


class _FakeSink:
    def __init__(self, config): self.config = config
    def open(self): pass
    def close(self): pass


class _FakeSource:
    def __init__(self, config): self.config = config
    def open(self): pass
    def close(self): pass
    def discover_columns(self, source_config):
        return [{"name": "id", "type": "INTEGER", "nullable": False}]


class _FakeConnectionClient:
    def __init__(self, resolved_by_id: dict): self._resolved_by_id = resolved_by_id
    def resolve(self, conn_id): return self._resolved_by_id.get(conn_id)


def _client(monkeypatch, connection_client=None):
    app = api_mod.build_app(_FakeScheduler(), config=object(), connection_client=connection_client)
    return TestClient(app)


def test_test_inline_clickhouse_ok(monkeypatch):
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _FakeSink)
    c = _client(monkeypatch)
    r = c.post("/connections/test", json={"conn_type": "clickhouse",
              "params": {"host": "h", "port": "8123", "user": "ct", "database": "d", "secure": False},
              "secrets": {"password": "pw"}})
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_test_reports_failure(monkeypatch):
    # F9: a failed test reports ok=False with only the exception TYPE, never the
    # raw driver message (which can contain host/DSN fragments).
    class _BadSink(_FakeSink):
        def open(self): raise RuntimeError("bad creds host=secret.internal pw=hunter2")
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _BadSink)
    c = _client(monkeypatch)
    r = c.post("/connections/test", json={"conn_type": "clickhouse", "params": {}, "secrets": {}})
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert r.json()["detail"] == "RuntimeError"
    assert "hunter2" not in r.text and "secret.internal" not in r.text


def test_test_missing_id_and_type_is_400(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/connections/test", json={})
    assert r.status_code == 400


def test_test_by_connection_id_without_client_is_500(monkeypatch):
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _FakeSink)
    c = _client(monkeypatch, connection_client=None)
    r = c.post("/connections/test", json={"connection_id": "abc"})
    assert r.status_code == 500


def test_test_by_connection_id_not_found_is_404(monkeypatch):
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _FakeSink)
    client = _FakeConnectionClient({})
    c = _client(monkeypatch, connection_client=client)
    r = c.post("/connections/test", json={"connection_id": "missing"})
    assert r.status_code == 404


def test_test_by_connection_id_resolves_and_opens(monkeypatch):
    monkeypatch.setitem(SINK_REGISTRY._classes, "clickhouse", _FakeSink)
    resolved = {
        "conn_type": "clickhouse",
        "params": {"host": "h", "port": "8123", "user": "ct", "database": "d", "secure": False},
        "secrets": {"password": "pw"},
    }
    client = _FakeConnectionClient({"abc": resolved})
    c = _client(monkeypatch, connection_client=client)
    r = c.post("/connections/test", json={"connection_id": "abc"})
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_discover_inline_source_ok(monkeypatch):
    monkeypatch.setitem(SOURCE_REGISTRY._classes, "db2", _FakeSource)
    c = _client(monkeypatch)
    r = c.post("/connections/discover", json={
        "conn_type": "db2",
        "params": {"host": "h", "port": "50000", "database": "d", "user": "u"},
        "secrets": {"password": "pw"},
        "source_config": {"schema": "CSNX", "table": "SCWT_TASK"},
    })
    assert r.status_code == 200
    assert r.json()["columns"] == [{"name": "id", "type": "INTEGER", "nullable": False}]


def test_discover_source_error_is_502(monkeypatch):
    class _BadSource(_FakeSource):
        def open(self): raise RuntimeError("connection refused")
    monkeypatch.setitem(SOURCE_REGISTRY._classes, "db2", _BadSource)
    c = _client(monkeypatch)
    r = c.post("/connections/discover", json={
        "conn_type": "db2",
        "params": {"host": "h", "port": "50000", "database": "d", "user": "u"},
        "secrets": {"password": "pw"},
    })
    assert r.status_code == 502


def test_discover_by_connection_id(monkeypatch):
    monkeypatch.setitem(SOURCE_REGISTRY._classes, "db2", _FakeSource)
    resolved = {
        "conn_type": "db2",
        "params": {"host": "h", "port": "50000", "database": "d", "user": "u"},
        "secrets": {"password": "pw"},
    }
    client = _FakeConnectionClient({"abc": resolved})
    c = _client(monkeypatch, connection_client=client)
    r = c.post("/connections/discover", json={
        "connection_id": "abc",
        "source_config": {"schema": "CSNX", "table": "SCWT_TASK"},
    })
    assert r.status_code == 200
    assert r.json()["columns"] == [{"name": "id", "type": "INTEGER", "nullable": False}]


def test_test_inline_unsupported_conn_type_is_400(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/connections/test", json={
        "conn_type": "oracle",
        "params": {},
        "secrets": {},
    })
    assert r.status_code == 400


def test_discover_inline_unsupported_conn_type_is_400(monkeypatch):
    c = _client(monkeypatch)
    r = c.post("/connections/discover", json={
        "conn_type": "oracle",
        "params": {},
        "secrets": {},
    })
    assert r.status_code == 400
