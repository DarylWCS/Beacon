import pytest

import chclient
from chclient import ChClient, ChUnavailable
from config import Config
from settings import NOT_LOADED, Settings

RESOLVED = {"clickhouse_user": "ct_odata_reader", "tenant_id": 1, "tenant_problem": None,
            "tenant_tz": "Africa/Johannesburg",
            "views": [{"view": "dv_item", "kind": "dimension", "date_column": None,
                       "key_columns": ["tenant_id", "item_code"], "enabled": True},
                      {"view": "rv_vendor", "kind": "detail", "date_column": None,
                       "key_columns": None, "enabled": False}],
            "measures": [{"id": "picks", "view": "kv_picks", "display_name": "Picks",
                          "key_columns": ["tenant_id", "company_code", "bucket"]}]}


def test_not_loaded_serves_nothing():
    s = Settings(Config())
    assert s.tenant_id is None and s.tenant_problem == NOT_LOADED


def test_loaded():
    s = Settings(Config())
    s.load(RESOLVED)
    assert (s.tenant_id, s.tenant_problem, s.tenant_tz) == (1, None, "Africa/Johannesburg")
    assert list(s.views) == ["dv_item"]                  # disabled rows are not served
    assert len(s.all_views) == 2
    assert s.measures["kv_picks"]["key_columns"] == ["tenant_id", "company_code", "bucket"]


def test_failed_refresh_keeps_last_good(monkeypatch):
    s = Settings(Config())
    s.load(RESOLVED)
    monkeypatch.setattr(s, "fetch", lambda: (_ for _ in ()).throw(ConnectionError("down")))
    s.refresh()
    assert s.tenant_id == 1


def test_problem_reported():
    s = Settings(Config())
    s.load({**RESOLVED, "tenant_id": None, "tenant_problem": "no OData connection designated"})
    assert s.tenant_problem == "no OData connection designated"


class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


CONN = {"conn_type": "clickhouse", "params": {"host": "h", "port": "8443", "user": "ct_odata_reader",
                                              "database": "ct_reporting", "secure": True},
        "secrets": {"password": "pw"}}


def test_data_connection_has_no_fallback(monkeypatch):
    cfg = Config()
    cfg.clickhouse_host = "local"
    ch = ChClient(cfg, "for-odata", env_fallback=False)
    monkeypatch.setattr(chclient.requests, "get", lambda *a, **k: Resp(404))
    ch.resolve()
    assert not ch.available
    with pytest.raises(ChUnavailable):
        ch.query("SELECT 1")
    monkeypatch.setattr(chclient.requests, "get", lambda *a, **k: Resp(200, CONN))
    ch.resolve()
    assert ch.available and ch.username == "ct_odata_reader"
    # ct-api down: keep the target we have
    monkeypatch.setattr(chclient.requests, "get", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    ch.resolve()
    assert ch.username == "ct_odata_reader"
    # undesignated later: drop it
    monkeypatch.setattr(chclient.requests, "get", lambda *a, **k: Resp(404))
    ch.resolve()
    assert not ch.available


def test_audit_connection_falls_back_to_env(monkeypatch):
    cfg = Config()
    cfg.clickhouse_host = "local"
    ch = ChClient(cfg, "for-query", env_fallback=True)
    monkeypatch.setattr(chclient.requests, "get", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    ch.resolve()
    assert ch.describe_target()["host"] == "local"
