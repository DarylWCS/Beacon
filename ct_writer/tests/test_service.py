"""Tests for the orchestrator's reconcile logic (workers/tables per type)."""

import json
import os
import sys
import threading
import types
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# service.py imports clickhouse_connect (via clickhouse_writer) and requests
# (via loader); stub both so the import succeeds.
sys.modules.setdefault("clickhouse_connect", types.ModuleType("clickhouse_connect"))
sys.modules["clickhouse_connect"].get_client = lambda **k: None
sys.modules.setdefault("requests", types.ModuleType("requests"))
sys.modules["requests"].get = lambda *a, **k: None

from service import Orchestrator, ensure_group, run_worker  # noqa: E402


class _FakeWriter:
    def __init__(self):
        self.ensured = []
        self.ensured_current = []

    def ensure_table(self, event_type, fields):
        self.ensured.append((event_type, list(fields)))

    def ensure_current(self, event_type, fields, entity_key, version_field):
        self.ensured_current.append((event_type, list(entity_key), version_field))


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


def _cfg(fields, enable=False, key=None, version=None):
    return {"fields": fields, "enable_current_table": enable,
            "current_entity_key": key or [], "current_version_field": version}


def _orch(snapshot):
    started = []
    writer = _FakeWriter()
    r = _FakeRedis()
    loader = _FakeLoader(snapshot)
    orch = Orchestrator(_Config(), writer, r, loader, start_worker=lambda t, f: started.append(t))
    return orch, writer, r, started


def test_reconcile_starts_each_new_type_once():
    snap = {"task_completed": _cfg([{"name": "task_id", "type": "number"}]), "item_movement": _cfg([])}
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
    snap = {"task_completed": _cfg([])}
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    assert started == ["task_completed"]
    # add a new type to the (mutable) snapshot dict the loader returns
    snap["adjustment"] = _cfg([{"name": "qty", "type": "number"}])
    new = orch.reconcile()
    assert new == ["adjustment"]
    assert started == ["task_completed", "adjustment"]


def test_reconcile_spaced_event_type_uses_slugged_stream():
    """A human-readable event type like 'Perform a Pick' must produce a slugged stream name."""
    snap = {"Perform a Pick": _cfg([{"name": "Pick Qty", "type": "number"}])}
    orch, writer, r, started = _orch(snap)
    new = orch.reconcile()
    assert new == ["Perform a Pick"]
    # stream must be slugged
    streams = [s for s, _ in r.groups]
    assert streams == ["ct.events.perform_a_pick"]
    # writer.ensure_table receives the original event_type key
    assert writer.ensured[0][0] == "Perform a Pick"


def test_reconcile_shipment_line_slugged_stream():
    snap = {"Shipment Line": _cfg([])}
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    streams = [s for s, _ in r.groups]
    assert "ct.events.shipment_line" in streams


def test_reconcile_calls_ensure_current_only_when_enabled():
    snap = {
        "Perform a Pick": _cfg([{"name": "Assignment", "type": "string"}], enable=True, key=["Assignment"], version=None),
        "item_movement": _cfg([], enable=False),
    }
    orch, writer, r, started = _orch(snap)
    orch.reconcile()
    assert [e[0] for e in writer.ensured_current] == ["Perform a Pick"]
    assert writer.ensured_current[0] == ("Perform a Pick", ["Assignment"], None)
    # disabled type: ensure_table yes, ensure_current no
    assert "item_movement" in [e[0] for e in writer.ensured]
    assert "item_movement" not in [e[0] for e in writer.ensured_current]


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


# ---------------------------------------------------------------------------
# run_worker drop-logging tests
# ---------------------------------------------------------------------------

class _WorkerConfig:
    redis_url = "redis://localhost:6379"
    routed_stream_prefix = "ct.events."
    consumer_group = "ct-writer"
    batch_size = 100
    flush_interval_s = 5
    batch_count = 10
    block_ms = 100


class _FakeWorkerRedis:
    """Fake Redis client for run_worker tests.

    Yields one batch of messages on the first xreadgroup call, then signals
    stop_event and returns empty on all subsequent calls so the loop exits
    cleanly.
    """

    def __init__(self, messages, stop_event):
        self._messages = messages
        self._stop_event = stop_event
        self.acked = []
        self._called = 0

    def xreadgroup(self, group, consumer, streams, count=None, block=None):
        self._called += 1
        if self._called == 1:
            return self._messages
        # Signal stop after the first real call so the worker exits.
        self._stop_event.set()
        return []

    def xack(self, stream, group, msg_id):
        self.acked.append(msg_id)

    def close(self):
        pass


def _make_poison_message(msg_id, raw_data):
    """Return a (stream, entries) structure as xreadgroup would."""
    stream = "ct.events.task_completed"
    entries = [(msg_id, {"data": raw_data})]
    return [(stream, entries)]


def test_run_worker_acks_message_missing_event_id(caplog):
    """A message whose JSON has no event_id must be acked (not left pending)."""
    stop_event = threading.Event()
    msg_id = "1234-0"
    payload = json.dumps({"some_field": "no_event_id_here"})
    fake_r = _FakeWorkerRedis(_make_poison_message(msg_id, payload), stop_event)

    with unittest.mock.patch("service.redis") as mock_redis_mod:
        mock_redis_mod.from_url.return_value = fake_r
        mock_redis_mod.exceptions = types.SimpleNamespace(ResponseError=Exception)

        import logging
        with caplog.at_level(logging.WARNING, logger="service"):
            run_worker(_WorkerConfig(), "task_completed", [], writer=None, stop_event=stop_event)

    assert msg_id in fake_r.acked, "poison message should be acked to avoid redelivery loop"


def test_run_worker_logs_warning_for_missing_event_id(caplog):
    """Dropping a message with no event_id must emit a WARNING (no silent drops)."""
    stop_event = threading.Event()
    msg_id = "9999-0"
    payload = json.dumps({"not_an_event_id": True})
    fake_r = _FakeWorkerRedis(_make_poison_message(msg_id, payload), stop_event)

    with unittest.mock.patch("service.redis") as mock_redis_mod:
        mock_redis_mod.from_url.return_value = fake_r
        mock_redis_mod.exceptions = types.SimpleNamespace(ResponseError=Exception)

        import logging
        with caplog.at_level(logging.WARNING, logger="service"):
            run_worker(_WorkerConfig(), "task_completed", [], writer=None, stop_event=stop_event)

    warning_texts = [r.message for r in caplog.records if r.levelno == logging.WARNING]
    assert any(msg_id in t for t in warning_texts), (
        f"Expected a WARNING containing msg_id {msg_id!r}; got: {warning_texts}"
    )


def test_run_worker_acks_unparseable_json(caplog):
    """A message with non-JSON data must be acked and a warning logged."""
    stop_event = threading.Event()
    msg_id = "7777-0"
    fake_r = _FakeWorkerRedis(_make_poison_message(msg_id, "not-valid-json{{"), stop_event)

    with unittest.mock.patch("service.redis") as mock_redis_mod:
        mock_redis_mod.from_url.return_value = fake_r
        mock_redis_mod.exceptions = types.SimpleNamespace(ResponseError=Exception)

        import logging
        with caplog.at_level(logging.WARNING, logger="service"):
            run_worker(_WorkerConfig(), "task_completed", [], writer=None, stop_event=stop_event)

    assert msg_id in fake_r.acked
    warning_texts = [r.message for r in caplog.records if r.levelno == logging.WARNING]
    assert any(msg_id in t for t in warning_texts)
