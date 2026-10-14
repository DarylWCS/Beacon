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


def test_read_clients_fail_inside_the_proxy_timeout(monkeypatch):
    """/values and ct_ai give up before the Beacon proxy's 60 s, so a stalled ClickHouse
    answers a card with a 503 instead of leaving requests piling up behind it."""
    from app.ai import ch_ai

    seen = []
    monkeypatch.setattr(clickhouse.clickhouse_connect, "get_client",
                        lambda **k: seen.append(k) or object())
    clickhouse.set_clickhouse_params({"host": "cloud.example", "port": 8443, "username": "u",
                                      "password": "p", "database": "ct_events", "secure": True})
    clickhouse._get_client()
    clickhouse.set_clickhouse_params(None)
    clickhouse._get_client()
    ch_ai.set_ch_ai_location(None)
    ch_ai._get_client()
    ch_ai._get_client.cache_clear()
    assert len(seen) == 3
    assert all(k["send_receive_timeout"] == 45 and k["connect_timeout"] == 10 for k in seen)

    monkeypatch.setenv("CLICKHOUSE_READ_TIMEOUT_S", "20")
    assert clickhouse.read_timeouts()["send_receive_timeout"] == 20
