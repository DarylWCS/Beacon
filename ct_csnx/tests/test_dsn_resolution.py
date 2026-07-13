import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import dsn_resolver


class _Cfg:
    ct_api_url = "http://api/api/v1"
    source_connection = ""
    internal_token = "tok"
    db2_dsn = "DATABASE=ENV;HOSTNAME=env;PORT=50000;PROTOCOL=TCPIP;UID=u;PWD=p"


def test_uses_env_when_no_connection_name():
    assert dsn_resolver.resolve_db2_dsn(_Cfg()) == _Cfg.db2_dsn


def test_builds_dsn_from_connection(monkeypatch):
    cfg = _Cfg()
    cfg.source_connection = "db2-default"

    class _Resp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return {"conn_type": "db2",
                    "params": {"host": "h", "port": "50000", "database": "D", "user": "u"},
                    "secrets": {"password": "pw"}}

    monkeypatch.setattr(dsn_resolver.requests, "get", lambda *a, **k: _Resp())
    dsn = dsn_resolver.resolve_db2_dsn(cfg)
    assert "HOSTNAME=h" in dsn and "PWD=pw" in dsn


def test_falls_back_to_env_on_error(monkeypatch):
    cfg = _Cfg()
    cfg.source_connection = "db2-default"
    def boom(*a, **k): raise Exception("down")
    monkeypatch.setattr(dsn_resolver.requests, "get", boom)
    assert dsn_resolver.resolve_db2_dsn(cfg) == _Cfg.db2_dsn
