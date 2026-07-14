import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from connection_client import ConnectionClient


class _FakeResp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status
    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"status {self.status_code}")
    def json(self):
        return self._p


def test_resolve_caches(monkeypatch):
    calls = {"n": 0}
    payload = {"id": "c1", "name": "db2-default", "conn_type": "db2", "params": {}, "secrets": {}}

    def fake_get(url, headers=None, timeout=None):
        calls["n"] += 1
        return _FakeResp(payload)

    client = ConnectionClient("http://api/api/v1", "tok", refresh_interval_s=1000)
    monkeypatch.setattr("connection_client.requests.get", fake_get)
    assert client.resolve("c1")["conn_type"] == "db2"
    assert client.resolve("c1")["conn_type"] == "db2"
    assert calls["n"] == 1  # second call served from cache


def test_resolve_sends_token(monkeypatch):
    seen = {}
    def fake_get(url, headers=None, timeout=None):
        seen["headers"] = headers
        return _FakeResp({"id": "c1", "conn_type": "db2", "params": {}, "secrets": {}})
    client = ConnectionClient("http://api/api/v1", "tok", refresh_interval_s=1000)
    monkeypatch.setattr("connection_client.requests.get", fake_get)
    client.resolve("c1")
    assert seen["headers"]["X-Internal-Token"] == "tok"
