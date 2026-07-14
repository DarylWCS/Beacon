import sys, os, types
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
# ibm_db has no host DLLs; stub it so importing `runner` -> `sources` -> `db2` works.
sys.modules.setdefault("ibm_db", types.ModuleType("ibm_db"))
sys.modules.setdefault("ibm_db_dbi", types.ModuleType("ibm_db_dbi"))

from runner import _config_for_connection


class _FakeClient:
    def __init__(self, resolved):
        self._r = resolved
    def resolve(self, cid):
        return self._r


def test_config_for_connection_returns_connconfig():
    client = _FakeClient({"conn_type": "clickhouse",
                          "params": {"host": "ch", "port": "8123", "user": "ct", "database": "d", "secure": False},
                          "secrets": {"password": "pw"}})
    cfg = _config_for_connection(client, "c1", fallback="FALLBACK")
    assert cfg.clickhouse_host == "ch"


def test_config_for_connection_falls_back_when_no_id():
    cfg = _config_for_connection(_FakeClient(None), None, fallback="FALLBACK")
    assert cfg == "FALLBACK"


def test_config_for_connection_raises_when_unresolvable():
    import pytest
    with pytest.raises(RuntimeError):
        _config_for_connection(_FakeClient(None), "c1", fallback="FALLBACK")
