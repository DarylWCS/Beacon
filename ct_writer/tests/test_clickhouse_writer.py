"""Tests for ClickHouseWriter using a recording fake client."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class _FakeClient:
    def __init__(self, existing_columns=None):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self.closed = False
        # name -> list of column names that "exist" when queried
        self._existing = existing_columns or {}

    def command(self, sql):
        self.commands.append(sql)

    def query(self, sql, parameters=None):
        table = (parameters or {}).get("t", "")
        rows = [[c] for c in self._existing.get(table, [])]
        return _FakeResult(rows)

    def insert(self, table, rows, column_names=None):
        self.inserts.append({"table": table, "rows": list(rows), "columns": list(column_names or [])})

    def close(self):
        self.closed = True


def _install_fake_clickhouse_connect():
    mod = types.ModuleType("clickhouse_connect")
    mod.get_client = lambda **kwargs: _FakeClient()
    sys.modules["clickhouse_connect"] = mod


_install_fake_clickhouse_connect()

from clickhouse_writer import ClickHouseWriter  # noqa: E402

FIELDS = [{"name": "task_id", "type": "number"}, {"name": "employee_code", "type": "string"}]
FIELDS_SPACED = [{"name": "Pick Qty", "type": "number"}, {"name": "employee_code", "type": "string"}]


def _make_writer(client):
    w = ClickHouseWriter.__new__(ClickHouseWriter)
    w._config = None
    w._database = "ct_events"
    w._client = client
    return w


def test_ensure_table_creates_and_no_alter_when_columns_exist():
    # table reports it already has both fields (slugged names) -> no ALTER
    client = _FakeClient(existing_columns={"task_completed_raw": ["event_id", "tenant_id", "company_code", "task_id", "employee_code"]})
    w = _make_writer(client)
    w.ensure_table("task_completed", FIELDS)
    joined = " ".join(client.commands)
    assert "CREATE TABLE IF NOT EXISTS ct_events.task_completed_raw" in joined
    assert "ALTER TABLE" not in joined


def test_ensure_table_alters_for_missing_column():
    # table exists but is missing employee_code -> one ALTER for it only
    client = _FakeClient(existing_columns={"task_completed_raw": ["event_id", "tenant_id", "company_code", "task_id"]})
    w = _make_writer(client)
    w.ensure_table("task_completed", FIELDS)
    alters = [c for c in client.commands if c.startswith("ALTER TABLE")]
    assert len(alters) == 1
    assert "ADD COLUMN IF NOT EXISTS employee_code Nullable(String)" in alters[0]


def test_ensure_table_adds_platform_columns_to_an_older_table():
    # written before tenant_id/company_code existed: both are added, after source
    client = _FakeClient(existing_columns={"task_completed_raw": ["event_id", "source", "task_id", "employee_code"]})
    w = _make_writer(client)
    w.ensure_table("task_completed", FIELDS)
    alters = [c for c in client.commands if c.startswith("ALTER TABLE")]
    assert len(alters) == 2
    assert "tenant_id UInt16 DEFAULT 1 AFTER source" in alters[0]
    assert "company_code LowCardinality(String) DEFAULT '' AFTER tenant_id" in alters[1]


def test_ensure_table_no_alter_when_spaced_field_present_as_slug():
    # "Pick Qty" slugs to "pick_qty"; existing columns already contain "pick_qty" -> no ALTER
    client = _FakeClient(existing_columns={
        "perform_a_pick_raw": ["event_id", "tenant_id", "company_code", "pick_qty", "employee_code"]
    })
    w = _make_writer(client)
    w.ensure_table("Perform a Pick", FIELDS_SPACED)
    alters = [c for c in client.commands if c.startswith("ALTER TABLE")]
    assert alters == []


def test_ensure_table_alters_for_missing_slugged_column():
    # "Pick Qty" slugs to "pick_qty"; only employee_code present -> ALTER for pick_qty
    client = _FakeClient(existing_columns={
        "perform_a_pick_raw": ["event_id", "tenant_id", "company_code", "employee_code"]
    })
    w = _make_writer(client)
    w.ensure_table("Perform a Pick", FIELDS_SPACED)
    alters = [c for c in client.commands if c.startswith("ALTER TABLE")]
    assert len(alters) == 1
    assert "ADD COLUMN IF NOT EXISTS pick_qty Nullable(Float64)" in alters[0]


def test_insert_batch_one_call_with_mapped_rows():
    client = _FakeClient()
    w = _make_writer(client)
    events = [
        {"event_id": "e1", "timestamp": "2026-04-11T00:00:00Z", "source": "s",
         "data": {"task_id": 1, "employee_code": "A"}},
        {"event_id": "e2", "timestamp": "2026-04-11T00:00:01Z", "source": "s",
         "data": {"task_id": 2, "employee_code": "B"}},
    ]
    w.insert_batch("task_completed", FIELDS, events)
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "task_completed_raw"
    assert call["columns"] == ["event_id", "timestamp", "source", "tenant_id", "company_code",
                               "task_id", "employee_code", "data"]
    assert len(call["rows"]) == 2
    assert call["rows"][0][5] == 1.0


def test_insert_batch_spaced_event_type_uses_slug_table():
    """insert_batch with a spaced event type writes to the slugged table name."""
    client = _FakeClient()
    w = _make_writer(client)
    events = [
        {"event_id": "e1", "timestamp": "2026-06-27T00:00:00Z", "source": "s",
         "data": {"Pick Qty": 7, "employee_code": "A"}},
    ]
    w.insert_batch("Perform a Pick", FIELDS_SPACED, events)
    assert len(client.inserts) == 1
    call = client.inserts[0]
    assert call["table"] == "perform_a_pick_raw"
    # column name must be slugged
    assert "pick_qty" in call["columns"]
    idx = call["columns"].index("pick_qty")
    assert call["rows"][0][idx] == 7.0


def test_insert_batch_empty_is_noop():
    client = _FakeClient()
    w = _make_writer(client)
    w.insert_batch("task_completed", FIELDS, [])
    assert client.inserts == []


CUR_FIELDS = [{"name": "Company", "type": "string"}, {"name": "Pick Qty", "type": "number"}]


def test_ensure_current_creates_table_and_mv_and_backfills_when_new():
    # _current does not exist yet -> backfill should run
    client = _FakeClient(existing_columns={})  # query() returns [] for any table
    w = _make_writer(client)
    w.ensure_current("Perform a Pick", CUR_FIELDS, ["Company"], "Pick Qty")
    joined = "\n".join(client.commands)
    assert "CREATE TABLE IF NOT EXISTS ct_events.perform_a_pick_current" in joined
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS ct_events.perform_a_pick_current_mv" in joined
    assert "INSERT INTO ct_events.perform_a_pick_current" in joined  # backfill ran


def test_ensure_current_skips_backfill_when_table_exists():
    # report perform_a_pick_current as already present
    client = _FakeClient(existing_columns={"perform_a_pick_current": ["company"]})
    w = _make_writer(client)
    w.ensure_current("Perform a Pick", CUR_FIELDS, ["Company"], None)
    joined = "\n".join(client.commands)
    # CREATE TABLE + MV always run (idempotent); only the backfill is gated on first creation
    assert "CREATE TABLE IF NOT EXISTS ct_events.perform_a_pick_current" in joined
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS" in joined
    assert "INSERT INTO ct_events.perform_a_pick_current" not in joined  # no backfill


def test_ensure_current_empty_entity_key_is_noop():
    client = _FakeClient(existing_columns={})
    w = _make_writer(client)
    w.ensure_current("Perform a Pick", CUR_FIELDS, [], None)
    assert client.commands == []
