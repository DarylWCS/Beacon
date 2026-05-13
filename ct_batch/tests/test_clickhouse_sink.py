"""Tests for ClickHouseSink (fake-client assertions)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeClient:
    """Records all `command()` and `insert()` calls for assertion."""

    def __init__(self):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self.query_results: dict[str, object] = {}
        self.closed = False

    def command(self, sql, *args, **kwargs):
        self.commands.append(sql)
        # Allow tests to stub specific query results
        return self.query_results.get(sql)

    def insert(self, table, rows, column_names=None):
        self.inserts.append({"table": table, "rows": list(rows), "columns": list(column_names or [])})

    def query(self, sql, *args, **kwargs):
        class _R:
            def __init__(self, rows):
                self.result_rows = rows
        return _R(self.query_results.get(sql, []))

    def close(self):
        self.closed = True


def _install_fake_clickhouse_connect():
    """Stub `clickhouse_connect` so importing the sink works without the real lib."""
    mod = types.ModuleType("clickhouse_connect")

    def get_client(**kwargs):
        raise NotImplementedError("patch clickhouse_connect.get_client per test")

    mod.get_client = get_client
    sys.modules["clickhouse_connect"] = mod


_install_fake_clickhouse_connect()

from sinks.clickhouse import _q, _to_clickhouse_type  # noqa: E402


def test_q_simple_identifier():
    assert _q("events") == "`events`"


def test_q_with_embedded_backtick():
    # Doubles embedded backticks
    assert _q("we`ird") == "`we``ird`"


def test_q_with_hyphen():
    assert _q("my-feed") == "`my-feed`"


def test_type_mapping_basic_types():
    assert _to_clickhouse_type("TEXT", nullable=False) == "String"
    assert _to_clickhouse_type("VARCHAR", nullable=False) == "String"
    assert _to_clickhouse_type("CHAR", nullable=False) == "String"
    assert _to_clickhouse_type("CLOB", nullable=False) == "String"
    assert _to_clickhouse_type("INTEGER", nullable=False) == "Int32"
    assert _to_clickhouse_type("INT", nullable=False) == "Int32"
    assert _to_clickhouse_type("SMALLINT", nullable=False) == "Int16"
    assert _to_clickhouse_type("BIGINT", nullable=False) == "Int64"
    assert _to_clickhouse_type("BOOLEAN", nullable=False) == "Bool"
    assert _to_clickhouse_type("DATE", nullable=False) == "Date"
    assert _to_clickhouse_type("TIME", nullable=False) == "String"
    assert _to_clickhouse_type("TIMESTAMP", nullable=False) == "DateTime64(3)"
    assert _to_clickhouse_type("TIMESTAMPTZ", nullable=False) == "DateTime64(3, 'UTC')"
    assert _to_clickhouse_type("DOUBLE PRECISION", nullable=False) == "Float64"
    assert _to_clickhouse_type("REAL", nullable=False) == "Float64"
    assert _to_clickhouse_type("FLOAT", nullable=False) == "Float64"


def test_type_mapping_numeric_preserves_precision():
    assert _to_clickhouse_type("NUMERIC(18,4)", nullable=False) == "Decimal(18, 4)"
    assert _to_clickhouse_type("DECIMAL(10,2)", nullable=False) == "Decimal(10, 2)"
    # Whitespace tolerance
    assert _to_clickhouse_type("NUMERIC( 18 , 4 )", nullable=False) == "Decimal(18, 4)"


def test_type_mapping_unknown_falls_back_to_string():
    assert _to_clickhouse_type("XYZ", nullable=False) == "String"


def test_type_mapping_nullable_wraps():
    assert _to_clickhouse_type("INTEGER", nullable=True) == "Nullable(Int32)"
    assert _to_clickhouse_type("TEXT", nullable=True) == "Nullable(String)"
    assert _to_clickhouse_type("NUMERIC(18,4)", nullable=True) == "Nullable(Decimal(18, 4))"
