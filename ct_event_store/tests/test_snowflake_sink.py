"""Tests for SnowflakeSink (mock-cursor MERGE assertions)."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# We need to stub out the snowflake.connector module so importing the sink
# doesn't blow up if the package isn't installed locally.
import types
if "snowflake" not in sys.modules:
    snowflake_mod = types.ModuleType("snowflake")
    sys.modules["snowflake"] = snowflake_mod
if "snowflake.connector" not in sys.modules:
    connector_mod = types.ModuleType("snowflake.connector")

    def _connect(**kwargs):  # patched per-test as needed
        raise NotImplementedError("connect should be patched in tests")

    connector_mod.connect = _connect
    sys.modules["snowflake.connector"] = connector_mod
    sys.modules["snowflake"].connector = connector_mod

from sinks.snowflake import SnowflakeSink


class _Cursor:
    def __init__(self):
        self.executed: list[tuple[str, list]] = []

    def execute(self, sql, params=None):
        self.executed.append((sql, list(params or [])))

    def close(self):
        pass


class _Conn:
    def __init__(self):
        self.cursors_made: list[_Cursor] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self):
        c = _Cursor()
        self.cursors_made.append(c)
        return c

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _make_sink(conn):
    sink = SnowflakeSink.__new__(SnowflakeSink)
    sink._conn = conn
    sink._config = None
    return sink


def test_ensure_ready_creates_events_table():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.ensure_ready()
    sql = conn.cursors_made[0].executed[0][0]
    assert "CREATE TABLE IF NOT EXISTS events" in sql
    assert "VARIANT" in sql
    assert "TIMESTAMP_NTZ" in sql
    assert conn.commits >= 1


def test_write_batch_single_row_uses_merge():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [{
        "event_id": "e1",
        "event_type": "order_created",
        "timestamp": "2026-04-11T13:24:55Z",
        "source": "csnx.scwt_task",
        "data": {"order_id": "O1"},
    }]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    assert "MERGE INTO events" in sql
    assert "WHEN NOT MATCHED THEN" in sql
    assert "PARSE_JSON" in sql
    # 1 row * 5 params = 5 params
    assert len(params) == 5
    assert params[0] == "e1"
    assert params[1] == "order_created"
    assert params[2] == "2026-04-11T13:24:55Z"
    assert params[3] == "csnx.scwt_task"
    assert json.loads(params[4]) == events[0]
    assert conn.commits == 1


def test_write_batch_multi_row_packs_into_one_merge():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [
        {"event_id": f"e{i}", "event_type": "x", "timestamp": "2026-04-11T00:00:00Z",
         "source": None, "data": {"i": i}}
        for i in range(3)
    ]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    # 3 rows * 5 params = 15
    assert len(params) == 15
    assert sql.count("(%s, %s, %s, %s, %s)") == 3
    assert "MERGE INTO events" in sql
    assert conn.commits == 1


def test_write_batch_empty_is_a_noop():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.write_batch([])
    assert len(conn.cursors_made) == 0
    assert conn.commits == 0


def test_write_batch_rolls_back_on_error():
    class _BadCursor(_Cursor):
        def execute(self, sql, params=None):
            raise RuntimeError("simulated snowflake error")

    class _BadConn(_Conn):
        def cursor(self):
            c = _BadCursor()
            self.cursors_made.append(c)
            return c

    conn = _BadConn()
    sink = _make_sink(conn)
    try:
        sink.write_batch([{"event_id": "e1", "event_type": "x",
                           "timestamp": "2026-04-11T00:00:00Z", "source": None, "data": {}}])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError to propagate")
    assert conn.rollbacks == 1
    assert conn.commits == 0


def test_close_calls_underlying_close():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.close()
    assert conn.closed
