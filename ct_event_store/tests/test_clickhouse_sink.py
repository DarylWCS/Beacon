"""Tests for ClickHouseSink (fake-client assertions)."""

import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeClient:
    def __init__(self):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self.closed = False

    def command(self, sql):
        self.commands.append(sql)

    def insert(self, table, rows, column_names=None):
        self.inserts.append({"table": table, "rows": list(rows), "columns": list(column_names or [])})

    def close(self):
        self.closed = True


def _install_fake_clickhouse_connect(client: _FakeClient):
    """Stub `clickhouse_connect` so importing the sink works without the real lib."""
    mod = types.ModuleType("clickhouse_connect")

    def get_client(**kwargs):
        client.connect_kwargs = kwargs
        return client

    mod.get_client = get_client
    sys.modules["clickhouse_connect"] = mod


# Install a default stub at import time so `from sinks.clickhouse import ...` works.
_install_fake_clickhouse_connect(_FakeClient())

from sinks.clickhouse import ClickHouseSink  # noqa: E402


def _make_sink(client: _FakeClient):
    sink = ClickHouseSink.__new__(ClickHouseSink)
    sink._client = client
    sink._config = None
    sink._database = "ct_events"
    return sink


def test_ensure_ready_creates_events_table():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.ensure_ready()
    # Should issue CREATE DATABASE then CREATE TABLE
    joined = " ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS ct_events" in joined
    assert "CREATE TABLE IF NOT EXISTS" in joined
    assert "events" in joined
    assert "ReplacingMergeTree" in joined
    assert "LowCardinality(Nullable(String))" in joined  # source column
    assert "DateTime64(3)" in joined
    assert "PARTITION BY toYYYYMM(timestamp)" in joined


def test_write_batch_single_row_inserts_one_row():
    client = _FakeClient()
    sink = _make_sink(client)
    events = [{
        "event_id": "e1",
        "event_type": "order_created",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"order_id": "O1"},
    }]
    sink.write_batch(events)
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "events"
    assert call["columns"] == ["event_id", "event_type", "timestamp", "source",
                               "tenant_id", "company_code", "data"]
    assert len(call["rows"]) == 1
    row = call["rows"][0]
    assert row[0] == "e1"
    assert row[1] == "order_created"
    assert row[2] == "2026-04-11T13:24:55Z"
    assert row[3] == "csnx.scwt_task"
    assert row[4] == 1 and row[5] == ""      # no stamp: default tenant, no company
    # data column is JSON string of the full event
    assert json.loads(row[6]) == events[0]


def test_write_batch_multi_row_one_insert_call():
    client = _FakeClient()
    sink = _make_sink(client)
    events = [
        {"event_id": f"e{i}", "event_type": "x", "timestamp": "2026-04-11T00:00:00Z",
         "source": None, "data": {"i": i}}
        for i in range(3)
    ]
    sink.write_batch(events)
    # One insert call covering all 3 rows
    assert len(client.inserts) == 1
    assert len(client.inserts[0]["rows"]) == 3
    # None source must round-trip as Python None (NULL in ClickHouse)
    for row in client.inserts[0]["rows"]:
        assert row[3] is None


def test_write_batch_empty_is_noop():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.write_batch([])
    assert client.inserts == []


def test_write_batch_propagates_client_error():
    class _BadClient(_FakeClient):
        def insert(self, table, rows, column_names=None):
            raise RuntimeError("simulated clickhouse error")

    client = _BadClient()
    sink = _make_sink(client)
    try:
        sink.write_batch([{
            "event_id": "e1", "event_type": "x",
            "timestamp": "2026-04-11T00:00:00Z", "source": None, "data": {},
        }])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError to propagate")


def test_close_calls_underlying_close():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.close()
    assert client.closed


def test_ensure_ready_adds_platform_columns_to_an_older_table():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.ensure_ready()
    joined = " ".join(client.commands)
    assert "tenant_id    UInt16 DEFAULT 1" in joined
    assert "ADD COLUMN IF NOT EXISTS tenant_id UInt16 DEFAULT 1 AFTER source" in joined
    assert "ADD COLUMN IF NOT EXISTS company_code LowCardinality(String) DEFAULT '' AFTER tenant_id" in joined


def test_write_batch_reads_the_stamp():
    client = _FakeClient()
    sink = _make_sink(client)
    sink.write_batch([{"event_id": "e1", "event_type": "x", "timestamp": "2026-10-11T00:00:00Z",
                       "source": None, "tenant_id": 2, "company_code": "01 ", "data": {}}])
    row = client.inserts[0]["rows"][0]
    assert row[4] == 2 and row[5] == "01"
