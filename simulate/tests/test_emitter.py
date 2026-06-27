"""Tests for event serialization and the Redis emitter (fake client)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import json
from datetime import datetime, timezone
from emitter import serialize_event, Emitter


class FakeRedis:
    def __init__(self):
        self.adds = []

    def xadd(self, stream, fields):
        self.adds.append((stream, fields))
        return b"1-1"


def _event():
    return {
        "event_type": "task_completed",
        "event_id": "abc",
        "timestamp": datetime(2026, 4, 11, 13, 24, 55, tzinfo=timezone.utc),
        "source": "csnx.scwt_task",
        "data": {"task_id": "110"},
    }


def test_serialize_event_stringifies_timestamp():
    original = _event()
    out = serialize_event(original)
    assert out["timestamp"] == "2026-04-11T13:24:55.000000Z"
    assert out["event_id"] == "abc"
    assert out["data"] == {"task_id": "110"}
    # serialize_event must not mutate the caller's event
    assert isinstance(original["timestamp"], datetime)


def test_emit_writes_data_json_to_stream():
    fake = FakeRedis()
    em = Emitter(fake, "ct.events")
    em.emit(_event())
    assert em.count == 1
    assert len(fake.adds) == 1
    stream, fields = fake.adds[0]
    assert stream == "ct.events"
    payload = json.loads(fields["data"])
    assert payload["event_type"] == "task_completed"
    assert payload["timestamp"] == "2026-04-11T13:24:55.000000Z"
    assert payload["event_id"] == "abc"
    assert payload["source"] == "csnx.scwt_task"
    assert payload["data"] == {"task_id": "110"}


def test_dry_run_does_not_write_but_counts():
    fake = FakeRedis()
    em = Emitter(fake, "ct.events", dry_run=True)
    em.emit(_event())
    assert em.count == 1
    assert fake.adds == []
