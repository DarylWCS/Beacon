from chclient import ChClient, params_from_resolved
from config import Config


def test_params_from_resolved_maps_fields():
    payload = {"conn_type": "clickhouse",
               "params": {"host": "h", "port": "8443", "user": "ro",
                          "database": "ct_events", "secure": "true"},
               "secrets": {"password": "pw"}}
    p = params_from_resolved(payload)
    assert p == {"host": "h", "port": 8443, "username": "ro", "password": "pw",
                 "database": "ct_events", "secure": True}


def test_params_from_resolved_rejects_non_clickhouse():
    assert params_from_resolved({"conn_type": "db2", "params": {}, "secrets": {}}) is None


def test_env_fallback_when_api_unreachable(monkeypatch):
    cfg = Config()
    cfg.clickhouse_host = "envhost"
    cfg.clickhouse_user = "ct"
    cfg.ct_api_url = "http://127.0.0.1:1"  # nothing listens
    cfg.internal_token = "t"
    ch = ChClient(cfg)
    ch.resolve()
    t = ch.describe_target()
    assert t["host"] == "envhost"
    assert "password" not in t


def test_get_client_passes_query_timeout_setting_env_fallback(monkeypatch):
    import clickhouse_connect

    cfg = Config()
    cfg.clickhouse_host = "envhost"
    cfg.clickhouse_user = "ct"
    cfg.ct_api_url = "http://127.0.0.1:1"  # nothing listens -- forces env fallback
    cfg.internal_token = "t"
    cfg.query_timeout_s = 45
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(clickhouse_connect, "get_client", fake_get_client)
    ch = ChClient(cfg)
    ch._get()
    assert captured["settings"] == {"max_execution_time": 45}


def test_get_client_passes_query_timeout_setting_resolved_path(monkeypatch):
    import clickhouse_connect

    cfg = Config()
    cfg.query_timeout_s = 77
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(clickhouse_connect, "get_client", fake_get_client)
    ch = ChClient(cfg)
    ch._params = {"host": "h", "port": 8443, "username": "ro", "password": "pw",
                  "database": "ct_events", "secure": True}
    ch._get()
    assert captured["settings"] == {"max_execution_time": 77}
