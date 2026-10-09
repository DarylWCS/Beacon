import pytest
from app import clickhouse


@pytest.fixture(autouse=True)
def _reset():
    yield
    clickhouse.set_clickhouse_params(None)


def test_override_used_when_set(monkeypatch):
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(clickhouse.clickhouse_connect, "get_client", fake_get_client)
    clickhouse.set_clickhouse_params({
        "host": "cloud.example", "port": 8443, "username": "ct_ingest",
        "password": "pw", "database": "ct_events", "secure": True,
    })
    clickhouse._get_client()
    assert captured["host"] == "cloud.example"
    assert captured["secure"] is True
    assert captured["autogenerate_session_id"] is False    # cards query in parallel


def test_env_used_when_override_cleared(monkeypatch):
    captured = {}
    monkeypatch.setattr(clickhouse.clickhouse_connect, "get_client",
                        lambda **k: captured.update(k) or object())
    monkeypatch.setenv("CLICKHOUSE_HOST", "clickhouse")
    clickhouse.set_clickhouse_params(None)
    clickhouse._get_client()
    assert captured["host"] == "clickhouse"
    assert captured["autogenerate_session_id"] is False
