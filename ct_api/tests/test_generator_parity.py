"""The generators in ct-api are copies of the writers' DDL builders (schema manager D2).
These render the same configuration through both and fail when the copies drift apart.
The writers' modules are loaded from their folders by file path, under private names,
so neither `schema.py` collides with anything here."""
import importlib.util
import os
import sys
import types

import pytest

from app.schema.generators import events as ev_gen
from app.schema.generators import replica as rep_gen

REPO = os.path.join(os.path.dirname(__file__), "..", "..")


def _load(name: str, path: str, extra_modules: dict | None = None):
    saved = {k: sys.modules.get(k) for k in (extra_modules or {})}
    sys.modules.update(extra_modules or {})
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


@pytest.fixture(scope="module")
def writer():
    # The writer's schema.py does `from loader import Feed`; loader.py imports requests at
    # module level, which a type hint does not need, so give it our copy of the dataclass.
    fake_loader = types.ModuleType("loader")
    fake_loader.Feed = rep_gen.Feed
    return _load("_replica_writer_schema", os.path.join(REPO, "ct_replica_writer", "schema.py"),
                 {"loader": fake_loader})


@pytest.fixture(scope="module")
def event_writer():
    return _load("_ct_writer_schema", os.path.join(REPO, "ct_writer", "schema.py"))


def _feed(**kw):
    cols = (
        rep_gen.Column("CPY_CD", "cpy_cd", "CHAR", nullable=False),
        rep_gen.Column("TASK_ID", "task_id", "INTEGER", nullable=False),
        rep_gen.Column("QTY", "qty", "DECIMAL(15, 5)"),
        rep_gen.Column("CREATED", "created", "TIMESTAMP"),
        rep_gen.Column("NOTE", "note", "VARCHAR"),
    )
    base = dict(id="f1", name="SCWT_TASK", target_schema="ct_master", target_table="scwt_task",
                primary_key_columns=("cpy_cd", "task_id"), keep_history=True, retention_months=36,
                columns=cols)
    return rep_gen.Feed(**{**base, **kw})


FEEDS = {
    "history_ttl": _feed(),
    "no_history": _feed(keep_history=False, retention_months=None),
    "own_tenant": _feed(columns=_feed().columns + (rep_gen.Column("TENANT", "tenant_id", "SMALLINT", nullable=False),)),
    "odd_names": _feed(target_table="weird`name", columns=(rep_gen.Column("A", "a b", "NUMERIC(9,2)", nullable=False),),
                       primary_key_columns=("a b",)),
}


@pytest.mark.parametrize("name", list(FEEDS))
def test_replica_ddl_matches_the_writer(writer, name):
    feed = FEEDS[name]
    assert rep_gen.build_raw_ddl(feed) == writer.build_raw_ddl(feed)
    assert rep_gen.build_current_ddl(feed) == writer.build_current_ddl(feed)
    for col in feed.columns:
        assert rep_gen.build_add_column(feed, "t", col) == writer.build_add_column(feed, "t", col)
    for meta in (writer.RAW_META_DDL, writer.CURRENT_META_DDL):
        assert rep_gen.meta_defs(feed, meta) == writer.meta_defs(feed, meta)


def test_replica_constants_match_the_writer(writer):
    assert rep_gen._TYPE_MAP == writer._TYPE_MAP
    assert rep_gen.RAW_META_DDL == writer.RAW_META_DDL and rep_gen.CURRENT_META_DDL == writer.CURRENT_META_DDL
    assert rep_gen.DEDUP_WINDOW == writer.DEDUP_WINDOW


FIELDS = [{"name": "Task ID", "type": "number"}, {"name": "employee code", "type": "string"},
          {"name": "complete_date", "type": "date"}, {"name": "tenant_id", "type": "number"},
          {"name": "flag", "type": "boolean"}]


def test_event_ddl_matches_ct_writer(event_writer):
    assert ev_gen.build_create_table_sql("ct_events", "task_completed_raw", FIELDS) == \
        event_writer.build_create_table_sql("ct_events", "task_completed_raw", FIELDS)
    for key, version in ((["task id"], None), (["task id", "employee code"], "complete_date")):
        assert ev_gen.build_create_current_table_sql("ct_events", "Task Completed", FIELDS, key) == \
            event_writer.build_create_current_table_sql("ct_events", "Task Completed", FIELDS, key)
        assert ev_gen.build_current_mv_sql("ct_events", "Task Completed", FIELDS, version) == \
            event_writer.build_current_mv_sql("ct_events", "Task Completed", FIELDS, version)
    assert ev_gen.build_alter_platform_columns_sql("ct_events", "t", {"source"}) == \
        event_writer.build_alter_platform_columns_sql("ct_events", "t", {"source"})
    assert ev_gen.PLATFORM_COLUMNS == event_writer.PLATFORM_COLUMNS
