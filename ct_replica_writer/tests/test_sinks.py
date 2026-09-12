"""Sink behaviour against a recording fake client: dedup token, collapse, JSONEachRow body."""

import json
import os
import sys
import types
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# sinks imports clickhouse_connect at module level; a stub keeps the tests dependency-free
sys.modules.setdefault("clickhouse_connect", types.ModuleType("clickhouse_connect"))

from loader import Column, Feed  # noqa: E402
from message import ReplicaRow  # noqa: E402
from sinks import CurrentSink, RawSink, collapse_latest, dedup_token  # noqa: E402


class _Cfg:
    consumer_group = "replica-test"


class _Res:
    def __init__(self, rows):
        self.result_rows = rows


class _FakeClient:
    def __init__(self, existing_columns=None):
        self.commands: list[str] = []
        self.inserts: list[dict] = []
        self._cols = existing_columns or []

    def command(self, sql):
        self.commands.append(sql)

    def query(self, sql, parameters=None):
        if "system.columns" in sql:
            return _Res([(c,) for c in self._cols])
        return _Res([])

    def raw_insert(self, table, column_names=None, insert_block=None, fmt=None, settings=None):
        self.inserts.append({
            "table": table, "columns": list(column_names), "fmt": fmt, "settings": dict(settings or {}),
            "rows": [json.loads(line) for line in insert_block.decode().split("\n") if line],
        })


FEED = Feed(
    id="f1", name="scwt_task_replica", target_schema="ct_master", target_table="scwt_task",
    primary_key_columns=("task_id",), keep_history=True, retention_months=36,
    columns=(Column("TASK_ID", "task_id", "bigint"), Column("STATUS", "status", "text")),
)
TS = datetime(2026, 9, 12, 14, 0, 0, tzinfo=timezone.utc)


def _rr(op, commit, intent, task_id, status):
    return ReplicaRow("f1", op, commit, intent, TS, {"TASK_ID": task_id, "STATUS": status})


def test_dedup_token_is_order_independent_and_includes_count():
    a = dedup_token("g", "t", ["3-0", "1-0", "2-0"])
    b = dedup_token("g", "t", ["1-0", "2-0", "3-0"])
    assert a == b == "g:t:1-0:3-0:3"


def test_collapse_keeps_latest_per_key_and_preserves_delete_when_latest():
    rows = [
        _rr("I", 10, 1, 1, "A"),
        _rr("U", 10, 2, 1, "B"),      # same commit, later intent
        _rr("U", 11, 1, 2, "X"),
        _rr("D", 12, 1, 1, "B"),      # delete of task 1 is the latest
    ]
    out = collapse_latest(rows, ("task_id",), lambda r: {"task_id": r.row["TASK_ID"]})
    by_key = {r.row["TASK_ID"]: r for r in out}
    assert set(by_key) == {1, 2}
    assert by_key[1].op == "D" and by_key[1].seq == (12, 1)
    assert by_key[2].seq == (11, 1)


def test_raw_sink_inserts_every_row_in_seq_order_with_token():
    client = _FakeClient()
    sink = RawSink(_Cfg(), client)
    items = [("5-0", _rr("U", 10, 2, 1, "B")), ("4-0", _rr("I", 10, 1, 1, "A"))]
    n = sink.insert(FEED, items)
    assert n == 2
    ins = client.inserts[0]
    assert ins["table"] == "`ct_master`.`scwt_task_raw`"
    assert ins["fmt"] == "JSONEachRow"
    assert ins["columns"] == ["task_id", "status", "_op", "_commitseq", "_intentseq", "_captured_at"]
    assert [r["_intentseq"] for r in ins["rows"]] == [1, 2]
    assert ins["rows"][0] == {"task_id": 1, "status": "A", "_op": "I", "_commitseq": 10, "_intentseq": 1,
                              "_captured_at": "2026-09-12 14:00:00.000"}
    assert ins["settings"]["insert_deduplication_token"] == "replica-test:scwt_task_raw:4-0:5-0:2"


def test_current_sink_collapses_and_marks_deletes():
    client = _FakeClient()
    sink = CurrentSink(_Cfg(), client)
    items = [
        ("1-0", _rr("I", 10, 1, 1, "A")),
        ("2-0", _rr("U", 10, 2, 1, "B")),
        ("3-0", _rr("D", 11, 1, 2, "Z")),
    ]
    n = sink.insert(FEED, items)
    assert n == 2
    ins = client.inserts[0]
    assert ins["table"] == "`ct_master`.`scwt_task_current`"
    assert ins["columns"] == ["task_id", "status", "_commitseq", "is_deleted", "_captured_at"]
    rows = {r["task_id"]: r for r in ins["rows"]}
    assert rows[1] == {"task_id": 1, "status": "B", "_commitseq": 10, "is_deleted": 0, "_captured_at": "2026-09-12 14:00:00.000"}
    assert rows[2]["is_deleted"] == 1 and rows[2]["_commitseq"] == 11
    # token covers all three source messages even though only two rows were inserted
    assert ins["settings"]["insert_deduplication_token"].endswith(":1-0:3-0:3")


def test_raw_sink_skips_tables_without_history():
    flat = Feed(**{**FEED.__dict__, "keep_history": False})
    sink = RawSink(_Cfg(), _FakeClient())
    assert sink.wants(flat) is False
    assert CurrentSink(_Cfg(), _FakeClient()).wants(flat) is True


def test_ensure_creates_db_tables_views_and_adds_missing_columns():
    client = _FakeClient(existing_columns=["task_id", "_op"])  # status missing -> drift ALTER
    RawSink(_Cfg(), client).ensure(FEED)
    assert client.commands[0] == "CREATE DATABASE IF NOT EXISTS `ct_master`"
    assert client.commands[1].startswith("CREATE TABLE IF NOT EXISTS `ct_master`.`scwt_task_raw`")
    # drift ALTER must precede the view: ClickHouse freezes a view's column list at creation
    assert client.commands[2] == "ALTER TABLE `ct_master`.`scwt_task_raw` ADD COLUMN IF NOT EXISTS `status` Nullable(String)"
    assert client.commands[3].startswith("CREATE OR REPLACE VIEW `ct_master`.`vh_scwt_task`")
    assert len(client.commands) == 4
