from config import Config
from registry import ClientRegistry, parse_clients

RESOLVED = [
    {"id": "c1", "name": "anylogistix", "key_hash": "h1",
     "scopes": ["dataset:*", "sql"], "rate_limit_per_min": 120,
     "max_result_rows": 100000},
]


def test_parse_clients_indexes_by_hash():
    idx = parse_clients(RESOLVED)
    assert idx["h1"]["name"] == "anylogistix"


def test_lookup_after_manual_refresh(monkeypatch):
    reg = ClientRegistry(Config())
    monkeypatch.setattr(reg, "fetch", lambda: parse_clients(RESOLVED))
    reg.refresh()
    assert reg.lookup("h1")["id"] == "c1"
    assert reg.lookup("nope") is None
    assert reg.count() == 1


def test_refresh_failure_keeps_last_good(monkeypatch):
    reg = ClientRegistry(Config())
    monkeypatch.setattr(reg, "fetch", lambda: parse_clients(RESOLVED))
    reg.refresh()
    monkeypatch.setattr(reg, "fetch", lambda: (_ for _ in ()).throw(RuntimeError("api down")))
    reg.refresh()  # must not raise
    assert reg.lookup("h1") is not None
