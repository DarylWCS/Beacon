"""DDL text for the two replica tables."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from loader import Column, Feed  # noqa: E402
from schema import (  # noqa: E402
    build_add_column,
    build_current_ddl,
    build_raw_ddl,
    column_type,
    meta_columns,
)
from schema import CURRENT_META, RAW_META  # noqa: E402


def _feed(**over):
    base = dict(
        id="f1", name="scwt_task_replica", target_schema="ct_master", target_table="scwt_task",
        primary_key_columns=("task_id",), keep_history=True, retention_months=36,
        columns=(
            Column("TASK_ID", "task_id", "bigint", None, nullable=True),
            Column("STATUS", "status", "text", None, nullable=True),
            Column("QTY", "qty", "numeric(18,4)", None, nullable=False),
            Column("UPD_TS", "upd_ts", "timestamptz", None, nullable=True),
        ),
    )
    base.update(over)
    return Feed(**base)


def test_pk_column_forced_non_nullable():
    f = _feed()
    assert column_type(f, f.columns[0]) == "Int64"          # task_id: nullable in source, PK -> not Nullable
    assert column_type(f, f.columns[1]) == "Nullable(String)"
    assert column_type(f, f.columns[2]) == "Decimal(18, 4)"


def test_raw_ddl_shape():
    create, view = build_raw_ddl(_feed())
    assert create.startswith("CREATE TABLE IF NOT EXISTS `ct_master`.`scwt_task_raw`")
    assert "ENGINE = MergeTree" in create
    # commit time, not poll time: a catch-up must not land months of history in one partition
    assert "PARTITION BY toYYYYMM(`_commit_ts`)" in create
    assert "ORDER BY (`tenant_id`, `task_id`, `_commitseq`, `_intentseq`)" in create
    assert "TTL toDateTime(`_commit_ts`) + INTERVAL 36 MONTH" in create
    assert "non_replicated_deduplication_window = 1000" in create
    for meta in ("`tenant_id` UInt16 DEFAULT 1", "`_op` LowCardinality(String)", "`_commitseq` UInt128",
                 "`_intentseq` UInt128", "`_commit_ts` DateTime64(3)",
                 "`_captured_at` DateTime64(3)", "`_ingested_at` DateTime DEFAULT now()"):
        assert meta in create
    assert view.startswith("CREATE OR REPLACE VIEW `ct_master`.`vh_scwt_task`")
    assert "ORDER BY `_commitseq`, `_intentseq`" in view


def test_raw_ddl_without_retention_has_no_ttl():
    create, _ = build_raw_ddl(_feed(retention_months=None))
    assert "TTL" not in create


def test_current_ddl_shape():
    create, view = build_current_ddl(_feed())
    assert create.startswith("CREATE TABLE IF NOT EXISTS `ct_master`.`scwt_task_current`")
    # is_deleted as the second engine argument: FINAL drops a key whose winning row is a delete
    assert "ENGINE = ReplacingMergeTree(`_commitseq`, `is_deleted`)" in create
    assert "ORDER BY (`tenant_id`, `task_id`)" in create
    assert "`tenant_id` UInt16 DEFAULT 1" in create
    assert "`is_deleted` UInt8 DEFAULT 0" in create
    assert "`_commit_ts` DateTime64(3)" in create
    assert "PARTITION BY" not in create and "TTL" not in create
    assert "non_replicated_deduplication_window = 1000" in create
    assert "FROM `ct_master`.`scwt_task_current` FINAL" in view
    assert "WHERE `is_deleted` = 0" in view
    assert "EXCEPT (`_commitseq`, `_commit_ts`, `_captured_at`, `is_deleted`)" in view


def test_composite_key_order_preserved():
    f = _feed(primary_key_columns=("status", "task_id"))
    create, _ = build_current_ddl(f)
    assert "ORDER BY (`tenant_id`, `status`, `task_id`)" in create


def test_tenant_column_leads_the_column_list():
    create, _ = build_current_ddl(_feed())
    body = create[create.index("(") + 1:]
    assert body.lstrip().startswith("`tenant_id` UInt16 DEFAULT 1")


def test_feed_that_maps_its_own_tenant_column_keeps_it():
    """A source table with a real tenant_id owns that column: no plumbing copy, and the
    mapping -- not the writer -- decides where it sits in the key."""
    f = _feed(columns=_feed().columns + (Column("TENANT", "tenant_id", "integer", None, False),))
    create, _ = build_current_ddl(f)
    assert "`tenant_id` UInt16 DEFAULT 1" not in create
    assert "`tenant_id` Int32" in create
    assert "ORDER BY (`task_id`)" in create
    assert meta_columns(f, CURRENT_META) == ["_commitseq", "is_deleted", "_commit_ts", "_captured_at"]
    assert meta_columns(f, RAW_META) == ["_op", "_commitseq", "_intentseq", "_commit_ts", "_captured_at"]


def test_add_column_sql():
    f = _feed()
    sql = build_add_column(f, "scwt_task_raw", Column("NEW_COL", "new_col", "integer", None, True))
    assert sql == "ALTER TABLE `ct_master`.`scwt_task_raw` ADD COLUMN IF NOT EXISTS `new_col` Nullable(Int32)"
