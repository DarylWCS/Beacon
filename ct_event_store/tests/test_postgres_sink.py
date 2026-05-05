"""Tests for PostgresSink (mock-cursor regression baseline)."""

import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sinks.postgres import PostgresSink


class _Cursor:
    def __init__(self):
        self.executed: list[tuple[str, list]] = []

    def execute(self, sql, params=()):
        self.executed.append((sql, list(params)))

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
    """Build a PostgresSink without going through __init__ (which would try to
    connect for real)."""
    sink = PostgresSink.__new__(PostgresSink)
    sink._conn = conn
    sink._config = None
    return sink


def test_ensure_ready_creates_table_and_indexes():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.ensure_ready()
    statements = [s for s, _ in conn.cursors_made[0].executed]
    assert any("CREATE TABLE" in s and "events" in s for s in statements)
    assert any("CREATE INDEX" in s for s in statements)
    assert conn.commits >= 1


def test_write_batch_single_row_uses_on_conflict_do_nothing():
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
    assert "INSERT INTO events" in sql
    assert "ON CONFLICT (event_id) DO NOTHING" in sql
    # Each event contributes 5 params: event_id, event_type, timestamp, source, data(json)
    assert len(params) == 5
    assert params[0] == "e1"
    assert params[1] == "order_created"
    assert params[2] == "2026-04-11T13:24:55Z"
    assert params[3] == "csnx.scwt_task"
    # data is the FULL event JSON, not just event["data"]
    assert json.loads(params[4]) == events[0]
    assert conn.commits == 1


def test_write_batch_multiple_rows_packs_into_one_statement():
    conn = _Conn()
    sink = _make_sink(conn)
    events = [
        {"event_id": f"e{i}", "event_type": "x", "timestamp": "2026-04-11T00:00:00Z",
         "source": None, "data": {"i": i}}
        for i in range(3)
    ]
    sink.write_batch(events)

    sql, params = conn.cursors_made[0].executed[0]
    # 3 events * 5 params each = 15 params, one statement
    assert len(params) == 15
    assert sql.count("(%s, %s, %s, %s, %s)") == 3
    assert conn.commits == 1


def test_write_batch_empty_is_a_noop():
    conn = _Conn()
    sink = _make_sink(conn)
    sink.write_batch([])
    assert len(conn.cursors_made) == 0
    assert conn.commits == 0


def test_write_batch_rolls_back_on_error():
    class _BadCursor(_Cursor):
        def execute(self, sql, params=()):
            raise RuntimeError("simulated DB error")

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
