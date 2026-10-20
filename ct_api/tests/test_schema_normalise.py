"""normalise_ddl against real SHOW CREATE text captured from ClickHouse Cloud (26.8) and
the compose container (26.9) on 2026-10-19 (tests/fixtures/show_create.json)."""
import json
import os

import pytest

from app.schema.normalise import ddl_hash, normalise_ddl

FIXTURES = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "show_create.json"),
                          encoding="utf-8"))
CLOUD, LOCAL = FIXTURES["cloud"], FIXTURES["local"]


@pytest.mark.parametrize("name", ["ct_master.location_current", "ct_master.v_location",
                                  "ct_master.v_scwt_task", "ct_master.vh_scwt_task",
                                  "ct_reporting.dv_task", "ct_reporting.dv_calendar",
                                  "ct_reporting.item_dict"])
def test_same_object_hashes_alike_on_cloud_and_container(name):
    assert ddl_hash(CLOUD[name]["ddl"], "default") == ddl_hash(LOCAL[name]["ddl"], "ct")


def test_real_differences_survive():
    # The container's tables were built by an older writer: sorting key and TTL differ.
    for name in ("ct_master.scwt_task_current", "ct_master.scwt_task_raw", "ct_master.location_raw"):
        assert ddl_hash(CLOUD[name]["ddl"], "default") != ddl_hash(LOCAL[name]["ddl"], "ct")


def test_shared_engine_and_default_granularity():
    cloud = ("CREATE TABLE ct_plan.t (`a` UInt8) ENGINE = SharedReplacingMergeTree("
             "'/clickhouse/tables/{uuid}/{shard}', '{replica}', v, d) ORDER BY a "
             "SETTINGS index_granularity = 8192 COMMENT 'x'")
    plain = "CREATE TABLE ct_plan.t (`a` UInt8) ENGINE = ReplacingMergeTree(v, d) ORDER BY a COMMENT 'x'"
    assert normalise_ddl(cloud) == normalise_ddl(plain)
    shared_no_args = ("CREATE TABLE x.t (`a` UInt8) ENGINE = SharedMergeTree("
                      "'/clickhouse/tables/{uuid}/{shard}', '{replica}') ORDER BY a")
    assert normalise_ddl(shared_no_args) == "CREATE TABLE x.t (`a` UInt8) ENGINE = MergeTree ORDER BY a"


def test_other_settings_are_kept():
    a = "CREATE TABLE x.t (a UInt8) ENGINE = MergeTree ORDER BY a SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1"
    assert normalise_ddl(a).endswith("SETTINGS ttl_only_drop_parts = 1")


def test_query_settings_in_a_view_are_not_touched():
    v = "CREATE VIEW x.v AS SELECT 1 SETTINGS index_granularity = 8192"
    assert normalise_ddl(v) == v


def test_definer_is_the_reading_user_only():
    v = "CREATE VIEW r.v DEFINER = default SQL SECURITY DEFINER AS SELECT 1"
    assert normalise_ddl(v, "default") == normalise_ddl(v.replace("default", "ct", 1), "ct")
    built = "CREATE VIEW r.kv_x DEFINER = ct_metric_builder SQL SECURITY DEFINER AS SELECT 1"
    assert "ct_metric_builder" in normalise_ddl(built, "default")


def test_whitespace_and_uuid_do_not_count():
    a = "CREATE TABLE x.t UUID '0f2b6c1e-1111-2222-3333-444455556666'\n(\n    a UInt8\n)\nENGINE = MergeTree\nORDER BY a"
    assert normalise_ddl(a) == "CREATE TABLE x.t ( a UInt8 ) ENGINE = MergeTree ORDER BY a"


def test_a_changed_where_is_drift():
    a = CLOUD["ct_reporting.dv_task"]["ddl"]
    b = a.replace("FROM ct_master", "FROM  ct_master", 1)
    assert ddl_hash(a) == ddl_hash(b)
    assert ddl_hash(a) != ddl_hash(a + " WHERE 1")
