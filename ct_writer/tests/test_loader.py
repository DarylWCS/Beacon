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
    {"id": "1", "name": "task_completed", "description": "",
     "fields": [{"name": "task_id", "type": "number"}],
     "enable_current_table": True, "current_entity_key": ["task_id"], "current_version_field": None},
    {"id": "2", "name": "item_movement", "description": "", "fields": []},
]


def test_parse_event_types_indexes_by_name():
    out = parse_event_types(SAMPLE)
    assert set(out.keys()) == {"task_completed", "item_movement"}
    assert out["task_completed"]["fields"] == [{"name": "task_id", "type": "number"}]
    assert out["task_completed"]["enable_current_table"] is True
    assert out["task_completed"]["current_entity_key"] == ["task_id"]
    assert out["task_completed"]["current_version_field"] is None
    # defaults applied when absent
    assert out["item_movement"]["fields"] == []
    assert out["item_movement"]["enable_current_table"] is False
    assert out["item_movement"]["current_entity_key"] == []
    assert out["item_movement"]["current_version_field"] is None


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
        calls["timeout"] = timeout
        return _FakeResponse(SAMPLE)

    _install_fake_requests(fake_get)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1", refresh_interval_s=30)
    out = ldr.fetch()
    assert calls["url"] == "http://api/api/v1/event-types"
    assert calls["timeout"] == 10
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
    # Step 1: Install working handler, load data.
    def working_get(url, timeout=None):
        return _FakeResponse(SAMPLE)

    _install_fake_requests(working_get)
    import importlib
    import loader as loader_mod
    importlib.reload(loader_mod)

    ldr = loader_mod.EventTypeLoader("http://api/api/v1")
    ldr.refresh()
    # Assert snapshot contains the sample event types
    snapshot1 = ldr.snapshot()
    assert set(snapshot1.keys()) == {"task_completed", "item_movement"}

    # Step 2: Swap in failing handler (mutate sys.modules["requests"].get directly).
    # Do NOT reload the module so the loader instance keeps its data.
    def boom(url, timeout=None):
        raise RuntimeError("api down")

    sys.modules["requests"].get = boom

    # Step 3: Refresh should not raise, and snapshot should still contain prior data.
    ldr.refresh()  # must not raise
    snapshot2 = ldr.snapshot()
    assert set(snapshot2.keys()) == {"task_completed", "item_movement"}
