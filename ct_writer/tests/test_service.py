"""Tests for the orchestrator's reconcile logic (workers/tables per type)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# service.py imports clickhouse_connect (via clickhouse_writer) and requests
# (via loader); stub both so the import succeeds.
sys.modules.setdefault("clickhouse_connect", types.ModuleType("clickhouse_connect"))
sys.modules["clickhouse_connect"].get_client = lambda **k: None
sys.modules.setdefault("requests", types.ModuleType("requests"))
sys.modules["requests"].get = lambda *a, **k: None

from service import Orchestrator, ensure_group  # noqa: E402


class _FakeWriter:
    def __init__(self):
        self.ensured = []

    def ensure_table(self, event_type, fields):
        self.ensured.append((event_type, list(fields)))


class _FakeRedis:
    def __init__(self):
        self.groups = []

    def xgroup_create(self, stream, group, id="0", mkstream=False):
        self.groups.append((stream, group))


class _FakeLoader:
    def __init__(self, snap):
        self._snap = snap

    def refresh(self):
        pass

    def snapshot(self):
        return self._snap


class _Config:
    routed_stream_prefix = "ct.events."
    consumer_group = "ct-writer"


def _orch(snapshot):
    started = []
    writer = _FakeWriter()
    r = _FakeRedis()
    loader = _FakeLoader(snapshot)
    orch = Orchestrator(_Config(), writer, r, loader, start_worker=lambda t, f: started.append(t))
    return orch, writer, r, started


def test_reconcile_starts_each_new_type_once():
    snap = {"task_completed": [{"name": "task_id", "type": "number"}], "item_movement": []}
    orch, writer, r, started = _orch(snap)

    new1 = orch.reconcile()
    assert sorted(new1) == ["item_movement", "task_completed"]
    assert sorted(t for t, _ in writer.ensured) == ["item_movement", "task_completed"]
    # simple names that are already valid slugs -> stream names unchanged
    assert sorted(s for s, _ in r.groups) == ["ct.events.item_movement", "ct.events.task_completed"]
    assert sorted(started) == ["item_movement", "task_completed"]

    # second reconcile with same snapshot -> nothing new
    new2 = orch.reconcile()
    assert new2 == []
    assert sorted(started) == ["item_movement", "task_completed"]


def test_reconcile_picks_up_newly_added_type():
    snap = {"task_completed": []}
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    assert started == ["task_completed"]
    # add a new type to the (mutable) snapshot dict the loader returns
    snap["adjustment"] = [{"name": "qty", "type": "number"}]
    new = orch.reconcile()
    assert new == ["adjustment"]
    assert started == ["task_completed", "adjustment"]


def test_reconcile_spaced_event_type_uses_slugged_stream():
    """A human-readable event type like 'Perform a Pick' must produce a slugged stream name."""
    snap = {"Perform a Pick": [{"name": "Pick Qty", "type": "number"}]}
    orch, writer, r, started = _orch(snap)
    new = orch.reconcile()
    assert new == ["Perform a Pick"]
    # stream must be slugged
    streams = [s for s, _ in r.groups]
    assert streams == ["ct.events.perform_a_pick"]
    # writer.ensure_table receives the original event_type key
    assert writer.ensured[0][0] == "Perform a Pick"


def test_reconcile_shipment_line_slugged_stream():
    snap = {"Shipment Line": []}
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    streams = [s for s, _ in r.groups]
    assert "ct.events.shipment_line" in streams


def test_ensure_group_is_busygroup_tolerant():
    class _BusyRedis:
        def xgroup_create(self, *a, **k):
            import builtins
            raise _ResponseError("BUSYGROUP Consumer Group name already exists")

    # minimal stand-in matching redis.exceptions.ResponseError by message check
    import service
    called = {"n": 0}

    class _R:
        def xgroup_create(self, *a, **k):
            called["n"] += 1
            raise service.redis.exceptions.ResponseError("BUSYGROUP already exists")

    ensure_group(_R(), "ct.events.x", "ct-writer")  # must not raise
    assert called["n"] == 1


class _ResponseError(Exception):
    pass
