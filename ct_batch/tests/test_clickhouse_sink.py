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
    """Stub `clickhouse_connect` so importing the sink works without the real lib.

    Reuses the module object already in `sys.modules` (e.g. the stub conftest.py
    installs) rather than replacing it outright. Other test modules may have
    already done `import clickhouse_connect` inside `sinks/clickhouse.py` before
    this file is collected (e.g. via `api.py` -> `sinks`), which binds their local
    name to whatever object is in `sys.modules` at that moment. Swapping in a
    brand-new module here would leave those earlier bindings pointing at a stale
    object with no `get_client`, independent of collection order.
    """
    mod = sys.modules.get("clickhouse_connect") or types.ModuleType("clickhouse_connect")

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


from sinks.clickhouse import ClickHouseSink  # noqa: E402

from dataclasses import dataclass, field
from sinks.base import RunContext


@dataclass
class _CfgStub:
    clickhouse_host: str = "ch.example.com"
    clickhouse_port: int = 8443
    clickhouse_user: str = "u"
    clickhouse_password: str = "p"
    clickhouse_database: str = "default"
    clickhouse_secure: bool = True
    tenant_id: int = 1


@dataclass
class _ColStub:
    source_column: str
    target_column: str
    target_type: str
    nullable: bool = True
    is_primary_key: bool = False
    ordinal: int = 0
    transform: str | None = None
    source_type: str | None = None


@dataclass
class _FeedStub:
    name: str = "f"
    load_mode: str = "snapshot_append"
    target_schema: str = "public"
    target_table: str = "pallet_state"
    columns: list = field(default_factory=list)
    primary_key_columns: list = field(default_factory=list)
    auto_create_target: bool = True
    batch_size: int = 1000
    snapshot_date_column: str | None = None
    target_config: dict = field(default_factory=dict)


def _new_sink_with_client(client):
    sink = ClickHouseSink.__new__(ClickHouseSink)
    sink._config = _CfgStub()
    sink._client = client
    return sink


def test_open_creates_client_with_creds():
    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return _FakeClient()

    sys.modules["clickhouse_connect"].get_client = fake_get_client

    cfg = _CfgStub(clickhouse_host="h", clickhouse_user="user", clickhouse_password="pw")
    sink = ClickHouseSink(cfg)
    sink.open()
    assert sink._client is not None
    assert captured["host"] == "h"
    assert captured["username"] == "user"
    assert captured["password"] == "pw"
    assert captured["port"] == 8443
    assert captured["secure"] is True


def test_open_raises_on_missing_host():
    sink = ClickHouseSink(_CfgStub(clickhouse_host=""))
    try:
        sink.open()
    except RuntimeError as e:
        assert "CLICKHOUSE_HOST" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_open_raises_on_missing_user():
    sink = ClickHouseSink(_CfgStub(clickhouse_user=""))
    try:
        sink.open()
    except RuntimeError as e:
        assert "CLICKHOUSE_USER" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_open_raises_on_missing_password():
    sink = ClickHouseSink(_CfgStub(clickhouse_password=""))
    try:
        sink.open()
    except RuntimeError as e:
        assert "CLICKHOUSE_PASSWORD" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_open_is_idempotent():
    """Calling open twice doesn't reconnect."""
    calls = []

    def fake_get_client(**kwargs):
        calls.append(kwargs)
        return _FakeClient()

    sys.modules["clickhouse_connect"].get_client = fake_get_client

    sink = ClickHouseSink(_CfgStub())
    sink.open()
    sink.open()
    assert len(calls) == 1


def test_close_calls_underlying_close():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    sink.close()
    assert client.closed
    assert sink._client is None


def test_begin_run_rejects_unknown_load_mode():
    sink = _new_sink_with_client(_FakeClient())
    feed = _FeedStub(load_mode="bogus")
    ctx = RunContext()
    try:
        sink.begin_run(feed, ctx)
    except ValueError as e:
        assert "load_mode" in str(e).lower()
    else:
        raise AssertionError("expected ValueError")


from datetime import date


def _snapshot_feed():
    cols = [
        _ColStub("id", "id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("name", "name", "TEXT", nullable=True),
    ]
    return _FeedStub(
        name="pallets",
        load_mode="snapshot_append",
        target_schema="public",
        target_table="pallet_state",
        columns=cols,
        primary_key_columns=["id"],
        auto_create_target=True,
    )


def test_snapshot_append_begin_creates_db_table_and_drops_today():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `public`" in joined
    assert "CREATE TABLE IF NOT EXISTS `public`.`pallet_state`" in joined
    assert "ReplacingMergeTree" in joined
    assert "PARTITION BY `snapshot_date`" in joined
    # ORDER BY uses pk columns then snapshot_date
    assert "ORDER BY (`id`, `snapshot_date`)" in joined
    # snapshot_date column
    assert "`snapshot_date` Date" in joined
    # tenant_id is a plain column here: reordering a snapshot table's key would mean
    # dropping dated history that cannot be re-read from DB2
    assert "`tenant_id` UInt16 DEFAULT 1" in joined
    assert "ALTER TABLE `public`.`pallet_state` ADD COLUMN IF NOT EXISTS `tenant_id` UInt16 DEFAULT 1" in joined
    # column types: id non-null Int32, name nullable String
    assert "`id` Int32" in joined
    assert "`name` Nullable(String)" in joined
    # DROP PARTITION today
    assert "ALTER TABLE `public`.`pallet_state` DROP PARTITION '2026-05-13'" in joined


def test_snapshot_append_begin_no_pk_orders_by_snapshot_date_only():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.primary_key_columns = []
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "ORDER BY (`snapshot_date`)" in joined


def test_snapshot_append_begin_skips_create_when_auto_create_false():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.auto_create_target = False
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE" not in joined
    assert "CREATE TABLE" not in joined
    # But still does DROP PARTITION
    assert "DROP PARTITION '2026-05-13'" in joined


def test_snapshot_append_begin_requires_snapshot_date_in_ctx():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    try:
        sink.begin_run(feed, RunContext(snapshot_date=None))
    except ValueError as e:
        assert "snapshot_date" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_snapshot_append_write_batch_inserts_with_snapshot_date():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    rows = [{"id": 1, "name": "A"}, {"id": 2, "name": None}]
    written = sink.write_batch(feed, ctx, rows)
    assert written == 2
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "`public`.`pallet_state`"
    assert call["columns"] == ["tenant_id", "id", "name", "snapshot_date"]
    assert call["rows"][0] == (1, 1, "A", date(2026, 5, 13))
    assert call["rows"][1] == (1, 2, None, date(2026, 5, 13))


def test_snapshot_append_write_empty_batch_is_noop():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    assert sink.write_batch(feed, ctx, []) == 0
    assert client.inserts == []


def test_snapshot_append_commit_and_rollback_are_noops():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.commit_run(feed, ctx)
    sink.rollback_run(feed, ctx)
    assert client.commands == []
    assert client.inserts == []


def _full_refresh_feed():
    cols = [
        _ColStub("id", "id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("status", "status", "TEXT", nullable=True),
    ]
    return _FeedStub(
        name="ref",
        load_mode="full_refresh",
        target_schema="public",
        target_table="reference",
        columns=cols,
        primary_key_columns=["id"],
        auto_create_target=True,
    )


def _stub_table_exists(client: _FakeClient, db: str, table: str, exists: bool) -> None:
    sql = (
        f"EXISTS TABLE {_q(db)}.{_q(table)}"
    )
    client.query_results[sql] = [[1 if exists else 0]]


def test_full_refresh_begin_creates_db_and_staging():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.begin_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `public`" in joined
    assert "DROP TABLE IF EXISTS `public`.`reference__stg`" in joined
    assert "CREATE TABLE `public`.`reference__stg`" in joined
    assert "ENGINE = MergeTree" in joined
    assert "ORDER BY (`id`)" in joined


def test_full_refresh_begin_orders_by_tuple_when_no_pk():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    feed.primary_key_columns = []
    sink.begin_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "ORDER BY tuple()" in joined


def test_full_refresh_write_inserts_into_staging():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    rows = [{"id": 1, "status": "open"}]
    written = sink.write_batch(feed, RunContext(), rows)
    assert written == 1
    call = client.inserts[0]
    assert call["table"] == "`public`.`reference__stg`"
    assert call["columns"] == ["id", "status"]
    assert call["rows"][0] == (1, "open")


def test_full_refresh_commit_exchanges_when_target_exists():
    from sinks.clickhouse import _q as q
    client = _FakeClient()
    _stub_table_exists(client, "public", "reference", exists=True)
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.commit_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "EXCHANGE TABLES `public`.`reference` AND `public`.`reference__stg`" in joined
    assert "DROP TABLE `public`.`reference__stg`" in joined


def test_full_refresh_commit_renames_when_target_absent():
    client = _FakeClient()
    _stub_table_exists(client, "public", "reference", exists=False)
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.commit_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "RENAME TABLE `public`.`reference__stg` TO `public`.`reference`" in joined
    assert "EXCHANGE TABLES" not in joined


def test_full_refresh_rollback_drops_staging():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    sink.rollback_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "DROP TABLE IF EXISTS `public`.`reference__stg`" in joined


from datetime import datetime


def _incremental_feed():
    cols = [
        _ColStub("id", "id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("data", "data", "TEXT", nullable=True),
    ]
    return _FeedStub(
        name="orders",
        load_mode="incremental",
        target_schema="public",
        target_table="orders",
        columns=cols,
        primary_key_columns=["id"],
        auto_create_target=True,
    )


def test_incremental_begin_creates_replacing_mergetree_with_version():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _incremental_feed()
    sink.begin_run(feed, RunContext())
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `public`" in joined
    assert "CREATE TABLE IF NOT EXISTS `public`.`orders`" in joined
    assert "ReplacingMergeTree(_version)" in joined
    assert "ORDER BY (`id`)" in joined
    assert "`_version` DateTime64(3)" in joined


def test_incremental_begin_requires_pk_columns():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _incremental_feed()
    feed.primary_key_columns = []
    try:
        sink.begin_run(feed, RunContext())
    except ValueError as e:
        assert "primary_key" in str(e).lower()
    else:
        raise AssertionError("expected ValueError")


def test_incremental_write_appends_version_column():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _incremental_feed()
    rows = [{"id": 1, "data": "x"}, {"id": 2, "data": "y"}]
    written = sink.write_batch(feed, RunContext(), rows)
    assert written == 2
    call = client.inserts[0]
    assert call["table"] == "`public`.`orders`"
    assert call["columns"] == ["id", "data", "_version"]
    # All rows in one batch share the same _version (a datetime)
    versions = [row[2] for row in call["rows"]]
    assert isinstance(versions[0], datetime)
    assert versions[0] == versions[1]
    assert call["rows"][0][:2] == (1, "x")
    assert call["rows"][1][:2] == (2, "y")


def test_out_of_range_date_saturates_at_the_type_bounds():
    """Replaces the epoch-clamping tests that came with the named-connections branch.

    That branch sent every out-of-range value to 1970-01-01, which put a year-8026
    sentinel *before* a real 2026 date. Saturating at each bound keeps the ordering and
    matches what the ClickHouse server does on its own input path.
    """
    from datetime import date as _d
    from sinks.clickhouse import _coerce_date
    # 1001-01-01 (DB2 'no date' sentinel) is below ClickHouse Date's 1970 floor.
    assert _coerce_date(_d(1001, 1, 1)) == _d(1970, 1, 1)
    # Above Date's upper bound saturates at the ceiling, not back to the epoch.
    assert _coerce_date(_d(2200, 1, 1)) == _d(2149, 6, 6)
    # In-range dates pass through untouched.
    assert _coerce_date(_d(2025, 12, 17)) == _d(2025, 12, 17)
    assert _coerce_date(_d(1970, 1, 1)) == _d(1970, 1, 1)


def test_out_of_range_datetime_saturates_at_the_type_bounds():
    from datetime import datetime as _dt
    from sinks.clickhouse import _coerce_datetime
    assert _coerce_datetime(_dt(1001, 1, 1)) == _dt(1900, 1, 1)
    assert _coerce_datetime(_dt(2025, 1, 1, 12, 30)) == _dt(2025, 1, 1, 12, 30)


def test_string_columns_render_values_clickhouse_connect_cannot_encode():
    """TIME maps to String; a datetime.time must be rendered or clickhouse-connect
    raises "'datetime.time' object has no attribute 'encode'"."""
    from datetime import time as _t, date as _d
    from sinks.clickhouse import _coerce_string
    assert _coerce_string(_t(13, 24, 55)) == "13:24:55"
    assert _coerce_string(_t(0, 0, 0)) == "00:00:00"
    assert _coerce_string(_d(2026, 9, 15)) == "2026-09-15"
    assert _coerce_string("MRPCO") == "MRPCO"
    assert _coerce_string(None) is None


def test_coercers_dispatch_on_the_mapped_column_type():
    """The reason this survived the merge: dispatch is on the declared ClickHouse type,
    so a date arriving in a String column is rendered rather than failing to encode."""
    from sinks.clickhouse import _coercers
    cols = [
        _ColStub("a", "a", "DATE"),
        _ColStub("b", "b", "TIME"),          # -> String
        _ColStub("c", "c", "TIMESTAMP"),     # -> DateTime64(3)
        _ColStub("d", "d", "INTEGER"),       # no coercer needed
    ]
    got = _coercers(cols)
    assert set(got) == {"a", "b", "c"}


def test_full_refresh_write_stringifies_time():
    from datetime import time as _t
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    feed.columns.append(_ColStub("create_time", "create_time", "TIME", nullable=True))
    rows = [{"id": 1, "status": "open", "create_time": _t(8, 30, 0)}]
    sink.write_batch(feed, RunContext(), rows)
    assert client.inserts[0]["rows"][0][2] == "08:30:00"


def test_full_refresh_write_clamps_out_of_range_date():
    from datetime import date as _d
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    feed.columns.append(_ColStub("ship_date", "ship_date", "DATE", nullable=False))
    rows = [{"id": 1, "status": "open", "ship_date": _d(1001, 1, 1)}]
    sink.write_batch(feed, RunContext(), rows)
    # ship_date is the 3rd value in the tuple (id, status, ship_date)
    assert client.inserts[0]["rows"][0][2] == _d(1970, 1, 1)


def test_database_prefers_target_config_database():
    """target_config.database wins over feed.target_schema for the CH database."""
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.target_schema = "public"
    feed.target_config = {"database": "analytics"}
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `analytics`" in joined
    assert "CREATE TABLE IF NOT EXISTS `analytics`.`pallet_state`" in joined
    assert "`public`" not in joined


def test_database_falls_back_to_target_schema_when_no_target_config():
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.target_schema = "warehouse"
    feed.target_config = {}
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `warehouse`" in joined


def test_database_falls_back_to_env_when_schema_and_config_empty():
    """If neither target_config.database nor target_schema is set, use the
    connection's configured database (CLICKHOUSE_DATABASE)."""
    client = _FakeClient()
    sink = _new_sink_with_client(client)  # _CfgStub.clickhouse_database == "default"
    feed = _snapshot_feed()
    feed.target_schema = ""
    feed.target_config = {}
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    assert "CREATE DATABASE IF NOT EXISTS `default`" in joined


def test_database_resolution_applies_to_full_refresh_and_incremental():
    # full_refresh
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _full_refresh_feed()
    feed.target_config = {"database": "analytics"}
    sink.begin_run(feed, RunContext())
    assert "CREATE TABLE `analytics`.`reference__stg`" in " | ".join(client.commands)

    # incremental
    client2 = _FakeClient()
    sink2 = _new_sink_with_client(client2)
    feed2 = _incremental_feed()
    feed2.target_config = {"database": "analytics"}
    sink2.begin_run(feed2, RunContext())
    assert "CREATE TABLE IF NOT EXISTS `analytics`.`orders`" in " | ".join(client2.commands)


def test_snapshot_append_honors_snapshot_date_column_override():
    """When feed.snapshot_date_column is set to a custom name, the DDL uses it
    consistently in column definition, PARTITION BY, and ORDER BY."""
    client = _FakeClient()
    sink = _new_sink_with_client(client)
    feed = _snapshot_feed()
    feed.snapshot_date_column = "as_of_date"
    ctx = RunContext(snapshot_date=date(2026, 5, 13))
    sink.begin_run(feed, ctx)
    joined = " | ".join(client.commands)
    # Column definition uses the custom name
    assert "`as_of_date` Date" in joined
    # PARTITION BY uses the custom name (not literal `snapshot_date`)
    assert "PARTITION BY `as_of_date`" in joined
    assert "PARTITION BY snapshot_date" not in joined
    # ORDER BY uses the custom name
    assert "ORDER BY (`id`, `as_of_date`)" in joined
