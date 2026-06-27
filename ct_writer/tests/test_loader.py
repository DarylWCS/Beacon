"""Tests for the event-type loader (pure parse + fetch with mocked requests)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# Stub `requests` before importing loader so the import works without the dep.
def _install_fake_requests(handler):
    mod = types.ModuleType("requests")
    mod.get = handler
    sys.modules["requests"] = mod


_install_fake_requests(lambda *a, **k: None)

from loader import parse_event_types, EventTypeLoader  # noqa: E402

SAMPLE = [
    {"id": "1", "name": "task_completed", "description": "", "fields": [{"name": "task_id", "type": "number"}]},
    {"id": "2", "name": "item_movement", "description": "", "fields": []},
]


def test_parse_event_types_indexes_by_name():
    out = parse_event_types(SAMPLE)
    assert set(out.keys()) == {"task_completed", "item_movement"}
    assert out["task_completed"] == [{"name": "task_id", "type": "number"}]
    assert out["item_movement"] == []


class _FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_fetch_calls_event_types_endpoint_and_parses():
    calls = {}

    def fake_get(url, timeout=None):
        calls["url"] = url
        return _FakeResponse(SAMPLE)

    _install_fake_requests(fake_get)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1", refresh_interval_s=30)
    out = ldr.fetch()
    assert calls["url"] == "http://api/api/v1/event-types"
    assert "task_completed" in out


def test_refresh_then_snapshot_returns_loaded_types():
    def fake_get(url, timeout=None):
        return _FakeResponse(SAMPLE)

    _install_fake_requests(fake_get)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1")
    assert ldr.snapshot() == {}
    ldr.refresh()
    assert set(ldr.snapshot().keys()) == {"task_completed", "item_movement"}


def test_refresh_swallows_errors_and_keeps_last_snapshot():
    def boom(url, timeout=None):
        raise RuntimeError("api down")

    _install_fake_requests(boom)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1")
    ldr.refresh()  # must not raise
    assert ldr.snapshot() == {}
