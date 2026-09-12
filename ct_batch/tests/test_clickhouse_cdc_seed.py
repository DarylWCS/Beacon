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
    assert cur["columns"] == ["task_id", "status", "_commitseq", "is_deleted", "_captured_at"]
    assert cur["rows"][0][:4] == (1, "A", 0, 0)
    assert cur["rows"][0][4] == ctx.seed_at

    raw = client.inserts[1]
    assert raw["columns"] == ["task_id", "status", "_op", "_commitseq", "_intentseq", "_captured_at"]
    assert raw["rows"][1] == (2, "B", "R", 0, 0, ctx.seed_at)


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
