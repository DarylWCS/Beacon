"""ClickHouseSink cdc seed: version-0 rows into _current (and op 'R' into _raw), never creates tables."""

import os
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Reuse the fake client / module stub from the main sink tests.
from tests.test_clickhouse_sink import _FakeClient, _new_sink_with_client, _ColStub  # noqa: E402
from sinks.base import RunContext  # noqa: E402


@dataclass
class _CdcFeedStub:
    name: str = "scwt_task_replica"
    load_mode: str = "cdc"
    target_schema: str = "ct_master"
    target_table: str = "scwt_task"
    columns: list = field(default_factory=list)
    primary_key_columns: list = field(default_factory=lambda: ["task_id"])
    auto_create_target: bool = True
    batch_size: int = 1000
    snapshot_date_column: str | None = None
    keep_history: bool = True
    retention_months: int | None = 36
    source_config: dict = field(default_factory=dict)


def _feed(**over):
    cols = [
        _ColStub("TASK_ID", "task_id", "BIGINT", nullable=False, is_primary_key=True),
        _ColStub("STATUS", "status", "TEXT", nullable=True),
    ]
    return _CdcFeedStub(columns=cols, **over)


def _client_with_tables(*tables):
    client = _FakeClient()
    for t in tables:
        client.query_results[f"EXISTS TABLE `ct_master`.`{t}`"] = 1
    return client


def test_begin_refuses_when_tables_missing():
    client = _client_with_tables("scwt_task_current")  # _raw missing
    sink = _new_sink_with_client(client)
    try:
        sink.begin_run(_feed(), RunContext())
    except RuntimeError as e:
        assert "scwt_task_raw" in str(e)
        assert "ct-replica" in str(e)
    else:
        raise AssertionError("expected RuntimeError")
    # never tries to create anything itself
    assert not any(c.startswith("CREATE") for c in client.commands)


def test_begin_only_needs_current_when_history_off():
    client = _client_with_tables("scwt_task_current")
    sink = _new_sink_with_client(client)
    ctx = RunContext()
    sink.begin_run(_feed(keep_history=False), ctx)
    assert ctx.seed_at is not None


def test_write_seeds_current_at_version_zero_and_raw_as_R():
    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    sink = _new_sink_with_client(client)
    feed = _feed()
    ctx = RunContext()
    sink.begin_run(feed, ctx)
    n = sink.write_batch(feed, ctx, [{"task_id": 1, "status": "A"}, {"task_id": 2, "status": "B"}])
    assert n == 2
    assert [i["table"] for i in client.inserts] == ["`ct_master`.`scwt_task_current`", "`ct_master`.`scwt_task_raw`"]

    cur = client.inserts[0]
    assert cur["columns"] == ["tenant_id", "task_id", "status", "_commitseq", "is_deleted",
                              "_commit_ts", "_captured_at"]
    assert cur["rows"][0] == (1, 1, "A", 0, 0, ctx.seed_at, ctx.seed_at)

    raw = client.inserts[1]
    assert raw["columns"] == ["tenant_id", "task_id", "status", "_op", "_commitseq", "_intentseq",
                              "_commit_ts", "_captured_at"]
    # a seed row has no commit of its own: _commit_ts is the seed time, so the whole seed
    # lands in one _raw partition
    assert raw["rows"][1] == (1, 2, "B", "R", 0, 0, ctx.seed_at, ctx.seed_at)


def test_write_skips_raw_when_history_off():
    client = _client_with_tables("scwt_task_current")
    sink = _new_sink_with_client(client)
    feed = _feed(keep_history=False)
    ctx = RunContext()
    sink.begin_run(feed, ctx)
    sink.write_batch(feed, ctx, [{"task_id": 1, "status": "A"}])
    assert [i["table"] for i in client.inserts] == ["`ct_master`.`scwt_task_current`"]


def test_commit_and_rollback_are_noops_for_cdc():
    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    sink = _new_sink_with_client(client)
    feed = _feed()
    ctx = RunContext()
    sink.begin_run(feed, ctx)
    before = list(client.commands)
    sink.commit_run(feed, ctx)
    sink.rollback_run(feed, ctx)
    assert client.commands == before


def test_time_and_other_non_str_values_are_coerced_for_string_columns():
    """DB2 TIME arrives as datetime.time; ClickHouse has no time type so the column is
    String, and clickhouse-connect cannot encode a time object. Ints headed for Int
    columns must be left alone."""
    from datetime import date, time

    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    sink = _new_sink_with_client(client)
    feed = _CdcFeedStub(columns=[
        _ColStub("TASK_ID", "task_id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("START_TM", "start_tm", "time", nullable=True),      # -> String
        _ColStub("NOTE", "note", "text", nullable=True),              # -> String
        _ColStub("QTY", "qty", "INTEGER", nullable=True),
    ])
    ctx = RunContext()
    sink.begin_run(feed, ctx)
    sink.write_batch(feed, ctx, [
        {"task_id": 1, "start_tm": time(14, 3, 11), "note": date(2026, 9, 12), "qty": 5},
        {"task_id": 2, "start_tm": None, "note": "plain", "qty": None},
    ])
    rows = client.inserts[0]["rows"]   # [0] is tenant_id
    assert rows[0][1:5] == (1, "14:03:11", "2026-09-12", 5)
    assert rows[1][1:5] == (2, None, "plain", None)


def test_out_of_range_dates_are_clamped_like_clickhouse_saturates():
    """DB2 holds impossible dates (0001-07-01, 8026-08-04); ClickHouse Date spans
    1970-01-01..2149-06-06 and the server saturates on its own input path, so the
    Python path must do the same rather than fail the batch."""
    from datetime import date, datetime

    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    sink = _new_sink_with_client(client)
    feed = _CdcFeedStub(columns=[
        _ColStub("TASK_ID", "task_id", "INTEGER", nullable=False, is_primary_key=True),
        _ColStub("COMPLETE_DATE", "complete_date", "date", nullable=True),
        _ColStub("UPD_TS", "upd_ts", "timestamp", nullable=True),
    ])
    ctx = RunContext()
    sink.begin_run(feed, ctx)
    sink.write_batch(feed, ctx, [
        {"task_id": 1, "complete_date": date(1, 7, 1), "upd_ts": datetime(1, 1, 1)},
        {"task_id": 2, "complete_date": date(8026, 8, 4), "upd_ts": datetime(9999, 12, 31, 23, 59, 59)},
        {"task_id": 3, "complete_date": date(2026, 8, 25), "upd_ts": datetime(2026, 8, 25, 14, 3, 11)},
        {"task_id": 4, "complete_date": None, "upd_ts": None},
    ])
    rows = client.inserts[0]["rows"]   # [0] is tenant_id, [1] task_id
    assert rows[0][2:4] == (date(1970, 1, 1), datetime(1900, 1, 1))
    assert rows[1][2:4] == (date(2149, 6, 6), datetime(2299, 12, 31, 23, 59, 59, 999000))
    assert rows[2][2:4] == (date(2026, 8, 25), datetime(2026, 8, 25, 14, 3, 11))
    assert rows[3][2:4] == (None, None)


def test_final_state_seed_refused_onto_a_table_with_rows():
    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    client.query_results["SELECT count() FROM `ct_master`.`scwt_task_current`"] = 5
    sink = _new_sink_with_client(client)
    try:
        sink.begin_run(_feed(source_config={"final_state": True}), RunContext())
    except RuntimeError as e:
        assert "final_state" in str(e) and "version 0" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_final_state_seed_allowed_onto_an_empty_table():
    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    client.query_results["SELECT count() FROM `ct_master`.`scwt_task_current`"] = 0
    sink = _new_sink_with_client(client)
    ctx = RunContext()
    sink.begin_run(_feed(source_config={"final_state": True}), ctx)
    assert ctx.seed_at is not None


def test_ordinary_seed_does_not_count_rows():
    client = _client_with_tables("scwt_task_current", "scwt_task_raw")
    sink = _new_sink_with_client(client)
    sink.begin_run(_feed(), RunContext())
    assert not any(c.startswith("SELECT count()") for c in client.commands)
