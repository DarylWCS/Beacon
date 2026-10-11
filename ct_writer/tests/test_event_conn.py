import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import event_conn  # noqa: E402


class _Cfg:
    ct_api_url = "http://api/api/v1"
    internal_token = "tok"
    clickhouse_host = "localenv"
    clickhouse_port = 8123
    clickhouse_user = "ct"
    clickhouse_password = "local"
    clickhouse_database = "ct_events"
    clickhouse_secure = False


class _Resp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_no_api_url_leaves_env(monkeypatch):
    cfg = _Cfg()
    cfg.ct_api_url = ""
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "localenv"


def test_overwrites_from_connection(monkeypatch):
    cfg = _Cfg()
    payload = {"conn_type": "clickhouse",
               "params": {"host": "cloud", "port": "8443", "user": "ct_ingest",
                          "database": "ct_events", "secure": True},
               "secrets": {"password": "pw"}}
    monkeypatch.setattr(event_conn.requests, "get", lambda *a, **k: _Resp(200, payload))
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "cloud"
    assert cfg.clickhouse_port == 8443
    assert cfg.clickhouse_user == "ct_ingest"
    assert cfg.clickhouse_password == "pw"
    assert cfg.clickhouse_secure is True


def test_malformed_port_leaves_env_atomic(monkeypatch):
    cfg = _Cfg()
    payload = {"conn_type": "clickhouse",
               "params": {"host": "cloud", "port": "not-a-port", "user": "ct_ingest",
                          "database": "ct_events_new", "secure": True},
               "secrets": {"password": "pw"}}
    monkeypatch.setattr(event_conn.requests, "get", lambda *a, **k: _Resp(200, payload))
    event_conn.resolve_event_clickhouse(cfg)  # must not raise
    assert cfg.clickhouse_host == "localenv"
    assert cfg.clickhouse_port == 8123
    assert cfg.clickhouse_user == "ct"
    assert cfg.clickhouse_password == "local"
    assert cfg.clickhouse_database == "ct_events"
    assert cfg.clickhouse_secure is False


def test_404_leaves_env(monkeypatch):
    cfg = _Cfg()
    monkeypatch.setattr(event_conn.requests, "get", lambda *a, **k: _Resp(404))
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "localenv"


def test_error_leaves_env(monkeypatch):
    cfg = _Cfg()
    def boom(*a, **k):
        raise Exception("down")
    monkeypatch.setattr(event_conn.requests, "get", boom)
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "localenv"


def test_connection_database_does_not_move_events(monkeypatch):
    # The designated connection points at ct_master (the replica tables); events stay
    # in the configured events database.
    cfg = _Cfg()
    payload = {"conn_type": "clickhouse",
               "params": {"host": "cloud", "port": "8443", "user": "default",
                          "database": "ct_master", "secure": True},
               "secrets": {"password": "pw"}}
    monkeypatch.setattr(event_conn.requests, "get", lambda *a, **k: _Resp(200, payload))
    event_conn.resolve_event_clickhouse(cfg)
    assert cfg.clickhouse_host == "cloud"
    assert cfg.clickhouse_database == "ct_events"
