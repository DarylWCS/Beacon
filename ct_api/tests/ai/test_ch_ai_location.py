"""Beacon's SQL client follows the server chosen in the UI, keeping its own login.

ct-api holds two ClickHouse clients: /values as `ct`, Beacon's SQL as the capped
`ct_ai`. Before set_ch_ai_location existed, changing the event-storage connection
moved the first and left the second on CLICKHOUSE_HOST, so a dashboard card and the
assistant could answer the same question from different databases.
"""
import os

from app.ai import ch_ai


def _built(monkeypatch) -> dict:
    """Capture the kwargs the client would be built with."""
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(ch_ai.clickhouse_connect, "get_client", fake_get_client)
    ch_ai._get_client.cache_clear()
    ch_ai._get_client()
    return captured


def test_without_a_chosen_server_it_uses_the_environment(monkeypatch):
    monkeypatch.setenv("CLICKHOUSE_HOST", "clickhouse")
    monkeypatch.setenv("CLICKHOUSE_AI_USER", "ct_ai")
    monkeypatch.setenv("CLICKHOUSE_AI_PASSWORD", "aipw")
    ch_ai.set_ch_ai_location(None)
    got = _built(monkeypatch)
    assert got["host"] == "clickhouse"
    assert got["username"] == "ct_ai"


def test_a_chosen_server_moves_the_location_only(monkeypatch):
    monkeypatch.setenv("CLICKHOUSE_AI_USER", "ct_ai")
    monkeypatch.setenv("CLICKHOUSE_AI_PASSWORD", "aipw")
    # what resolve_event_clickhouse_params returns: location AND the `ct` credentials
    ch_ai.set_ch_ai_location({
        "host": "elsewhere.example.com", "port": 8443, "database": "ct_events",
        "secure": True, "username": "ct", "password": "not-the-ai-password",
    })
    got = _built(monkeypatch)
    # location follows the choice
    assert got["host"] == "elsewhere.example.com"
    assert got["port"] == 8443 and got["secure"] is True
    # but the capped login is kept: the other connection's credentials must not leak in
    assert got["username"] == "ct_ai"
    assert got["password"] == "aipw"


def test_clearing_the_choice_returns_to_the_environment(monkeypatch):
    monkeypatch.setenv("CLICKHOUSE_HOST", "clickhouse")
    ch_ai.set_ch_ai_location({"host": "elsewhere.example.com", "port": 8443,
                              "database": "ct_events", "secure": True})
    ch_ai.set_ch_ai_location(None)
    assert _built(monkeypatch)["host"] == "clickhouse"


def test_changing_the_choice_drops_the_cached_client(monkeypatch):
    """The client is lru_cached; without the cache_clear a change would not take
    effect until ct-api restarted."""
    ch_ai.set_ch_ai_location({"host": "first.example.com", "port": 8443,
                              "database": "ct_events", "secure": True})
    assert _built(monkeypatch)["host"] == "first.example.com"
    ch_ai.set_ch_ai_location({"host": "second.example.com", "port": 8443,
                              "database": "ct_events", "secure": True})
    assert _built(monkeypatch)["host"] == "second.example.com"
