"""Tests for the per-entry routing handler using a recording fake redis."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config
from service import handle_entry


class _FakeRedis:
    def __init__(self, fail_xadd=False):
        self.adds = []
        self.fail_xadd = fail_xadd

    def xadd(self, stream, fields, maxlen=None, approximate=None):
        if self.fail_xadd:
            raise RuntimeError("simulated redis down")
        self.adds.append({"stream": stream, "fields": fields, "maxlen": maxlen})


def _config():
    return Config(redis_url="redis://x", routed_stream_prefix="ct.events.", dlq_stream="ct.events._dlq", stream_maxlen=500)


def test_valid_event_routed_to_typed_stream_and_acked():
    r = _FakeRedis()
    payload = {"data": json.dumps({"event_id": "e1", "event_type": "task_completed", "data": {}})}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert len(r.adds) == 1
    assert r.adds[0]["stream"] == "ct.events.task_completed"
    assert r.adds[0]["maxlen"] == 500
    assert json.loads(r.adds[0]["fields"]["data"])["event_id"] == "e1"


def test_bad_json_routed_to_dlq_with_reason_and_acked():
    r = _FakeRedis()
    payload = {"data": "{not valid json"}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert r.adds[0]["stream"] == "ct.events._dlq"
    assert r.adds[0]["fields"]["reason"] == "invalid_json"


def test_missing_event_type_routed_to_dlq():
    r = _FakeRedis()
    payload = {"data": json.dumps({"event_id": "e1", "data": {}})}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert r.adds[0]["stream"] == "ct.events._dlq"
    assert r.adds[0]["fields"]["reason"] == "missing_event_type"


def test_xadd_failure_returns_false_not_acked():
    r = _FakeRedis(fail_xadd=True)
    payload = {"data": json.dumps({"event_id": "e1", "event_type": "task_completed", "data": {}})}
    acked = handle_entry(r, _config(), payload)
    assert acked is False
    assert r.adds == []


def test_missing_data_key_routed_to_dlq_with_reason_and_acked():
    r = _FakeRedis()
    payload = {}
    acked = handle_entry(r, _config(), payload)
    assert acked is True
    assert r.adds[0]["stream"] == "ct.events._dlq"
    assert r.adds[0]["fields"]["reason"] == "invalid_json"
