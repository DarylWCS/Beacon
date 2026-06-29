from datetime import datetime, timezone
import pytest
from app.metrics.sql import build_total_sql, build_series_sql, build_grouped_sql, slug, MetricSqlError

START = datetime(2026, 6, 28, 0, 0, tzinfo=timezone.utc)
END = datetime(2026, 6, 29, 0, 0, tzinfo=timezone.utc)
SRC = [{"event_type": "Perform a Pick", "field": "Pick Qty"}]


def test_slug():
    assert slug("Perform a Pick") == "perform_a_pick"
    assert slug("Pick Qty") == "pick_qty"


def test_total_sum_uses_final_and_slugged_table_and_column():
    sql, params = build_total_sql("SUM", SRC, "ct_events", START, END)
    assert "FROM ct_events.perform_a_pick_raw FINAL" in sql
    assert "pick_qty AS val" in sql
    assert "sum(val) AS v" in sql
    assert "{start:DateTime64(3)}" in sql and "{end:DateTime64(3)}" in sql
    assert params == {"start": START, "end": END}


def test_total_count_ignores_field():
    sql, _ = build_total_sql("COUNT", [{"event_type": "Perform a Pick", "field": ""}], "ct_events", START, END)
    assert "count() AS v" in sql
    assert " AS val" not in sql  # COUNT selects no value column


def test_total_last_uses_argmax():
    sql, _ = build_total_sql("LAST", SRC, "ct_events", START, END)
    assert "argMax(val, timestamp) AS v" in sql


def test_total_distinct_uses_uniqexact():
    sql, _ = build_total_sql("DISTINCT", SRC, "ct_events", START, END)
    assert "uniqExact(val) AS v" in sql


def test_multi_source_unions():
    src = [
        {"event_type": "Perform a Pick", "field": "Pick Qty"},
        {"event_type": "Item Movement", "field": "Qty"},
    ]
    sql, _ = build_total_sql("SUM", src, "ct_events", START, END)
    assert "UNION ALL" in sql
    assert "ct_events.perform_a_pick_raw FINAL" in sql
    assert "ct_events.item_movement_raw FINAL" in sql


def test_series_adds_bucket_and_with_fill():
    sql, params = build_series_sql("COUNT", SRC, "ct_events", START, END, 3600)
    assert "toStartOfInterval(timestamp, INTERVAL 3600 SECOND) AS bucket" in sql
    assert "GROUP BY bucket" in sql
    assert "ORDER BY bucket WITH FILL" in sql
    assert "TO toStartOfInterval(" in sql
    assert "STEP 3600" in sql
    assert params == {"start": START, "end": END}


def test_unknown_type_raises():
    with pytest.raises(MetricSqlError):
        build_total_sql("MEDIAN", SRC, "ct_events", START, END)


def test_empty_sources_raises():
    with pytest.raises(MetricSqlError):
        build_total_sql("SUM", [], "ct_events", START, END)


def test_grouped_sum_groups_and_orders():
    sql, params = build_grouped_sql("SUM", SRC, "ct_events", START, END, "Warehouse")
    assert "warehouse AS g" in sql
    assert "pick_qty AS val" in sql
    assert "sum(val) AS v" in sql
    assert "FROM ct_events.perform_a_pick_raw FINAL" in sql
    assert "GROUP BY g" in sql
    assert "ORDER BY v DESC" in sql
    assert "LIMIT" not in sql            # top-N is done in Python for ratio correctness
    assert params == {"start": START, "end": END}


def test_grouped_count_keeps_group_omits_val():
    sql, _ = build_grouped_sql("COUNT", [{"event_type": "Perform a Pick", "field": ""}], "ct_events", START, END, "Warehouse")
    assert "warehouse AS g" in sql
    assert "count() AS v" in sql
    assert " AS val" not in sql


def test_grouped_multi_source_unions():
    src = [
        {"event_type": "Perform a Pick", "field": "Pick Qty"},
        {"event_type": "Item Movement", "field": "Qty"},
    ]
    sql, _ = build_grouped_sql("SUM", src, "ct_events", START, END, "Warehouse")
    assert "UNION ALL" in sql
    assert "ct_events.perform_a_pick_raw FINAL" in sql
    assert "ct_events.item_movement_raw FINAL" in sql


def test_grouped_unknown_type_raises():
    with pytest.raises(MetricSqlError):
        build_grouped_sql("MEDIAN", SRC, "ct_events", START, END, "Warehouse")
