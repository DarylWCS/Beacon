import hashlib

import pytest
from fastapi.testclient import TestClient

from sqlguard import SqlValidationError, validate_sql
from catalog import Dataset
from config import Config
from main import create_app
from tests.test_auth import FakeRegistry

ALLOWED = {"task_completed_raw", "adjustment_raw"}


DATABASE = "ct_events"


def ok(sql, max_rows=1000, database=DATABASE):
    return validate_sql(sql, ALLOWED, max_rows, database)


def rejected(sql, database=DATABASE):
    with pytest.raises(SqlValidationError):
        validate_sql(sql, ALLOWED, 1000, database)


def test_simple_select_allowed_and_limit_injected():
    out = ok("SELECT event_id FROM task_completed_raw")
    assert "LIMIT 1000" in out


def test_existing_limit_respected_when_under_cap():
    out = ok("SELECT event_id FROM task_completed_raw LIMIT 10")
    assert "LIMIT 10" in out


def test_oversized_limit_clamped():
    out = ok("SELECT event_id FROM task_completed_raw LIMIT 999999")
    assert "LIMIT 1000" in out


def test_join_between_allowed_tables():
    ok("SELECT a.event_id FROM task_completed_raw a "
       "JOIN adjustment_raw b ON a.event_id = b.event_id")


def test_qualified_allowed_table():
    ok("SELECT event_id FROM ct_events.task_completed_raw")


def test_resolved_database_qualifier_allowed():
    # Security-review finding: the guard must resolve the caller's qualifier
    # against the *actual* connection database, not just check the table name.
    ok("SELECT event_id FROM ct_events.task_completed_raw", database="ct_events")


def test_aggregates_and_group_by():
    ok("SELECT employee_code, count() c FROM task_completed_raw GROUP BY employee_code")


# --- rejections ---

def test_unauthorized_table():
    rejected("SELECT * FROM secret_financials")


def test_unauthorized_table_in_join():
    rejected("SELECT * FROM task_completed_raw a JOIN hr_salaries b ON 1=1")


def test_unauthorized_table_in_subquery():
    rejected("SELECT * FROM (SELECT * FROM hr_salaries)")


def test_system_tables():
    rejected("SELECT * FROM system.tables")
    rejected("SELECT * FROM system.users")


def test_foreign_database_qualifier_rejected():
    # Security-review finding: a caller scoped to task_completed_raw could
    # dodge the allowlist by qualifying the table with a different database
    # (the guard previously only checked the table NAME, ignoring node.db).
    rejected("SELECT event_id FROM otherdb.task_completed_raw")


def test_ddl_dml():
    rejected("DROP TABLE task_completed_raw")
    rejected("INSERT INTO task_completed_raw VALUES (1)")
    rejected("ALTER TABLE task_completed_raw DELETE WHERE 1=1")
    rejected("TRUNCATE TABLE task_completed_raw")
    rejected("CREATE TABLE x (a Int32) ENGINE=Memory")


def test_multi_statement():
    rejected("SELECT 1; SELECT 2")
    rejected("SELECT event_id FROM task_completed_raw; DROP TABLE task_completed_raw")


def test_table_functions():
    rejected("SELECT * FROM url('http://evil/x', CSV, 'a String')")
    rejected("SELECT * FROM remote('evil:9000', db.t)")
    rejected("SELECT * FROM file('/etc/passwd', CSV, 'a String')")


def test_settings_and_outfile():
    rejected("SELECT event_id FROM task_completed_raw SETTINGS max_memory_usage=1")
    rejected("SELECT event_id FROM task_completed_raw INTO OUTFILE '/tmp/x'")


def test_settings_in_nested_subquery_rejected():
    # Security-review fix round 1: SETTINGS on a nested SELECT bypassed the
    # root-only check. (Nested INTO OUTFILE is not parseable by sqlglot's
    # clickhouse dialect, so it's already rejected as a parse error.)
    rejected("SELECT * FROM (SELECT event_id FROM task_completed_raw "
             "SETTINGS max_memory_usage = 1) t")


def test_unparseable():
    rejected("SELEKT chaos FROM nowhere !!!")


def test_empty():
    rejected("")


def test_limit_by_rejected():
    # "LIMIT n BY col" caps rows per group, not total -- n=5 here is well
    # under max_rows(1000) yet the query can still return far more than
    # 1000 rows overall if the BY column is high-cardinality. Found during
    # self-review; not in the brief's original corpus.
    rejected("SELECT event_id, employee_code FROM task_completed_raw LIMIT 5 BY employee_code")


# --- route tests ---

KEY = "ctq_sql"
KEY_HASH = hashlib.sha256(KEY.encode()).hexdigest()


class FakeCh:
    database = "ct_events"

    def __init__(self):
        self.last_sql = None

    def query(self, sql, binds=None):
        self.last_sql = sql

        class _Res:
            column_names = ["event_id"]
            result_rows = [("e1",)]

        return _Res()


class FakeCatalog:
    _d = Dataset(name="task_completed_raw", kind="raw", table="task_completed_raw",
                 columns=[("event_id", "String")], time_column="timestamp")

    def get(self, n):
        return self._d if n == self._d.name else None

    def names(self):
        return [self._d.name]


def _client(scopes):
    reg = FakeRegistry({KEY_HASH: {"id": "c1", "name": "t", "scopes": scopes,
                                   "rate_limit_per_min": 1000, "max_result_rows": 1000}})
    ch = FakeCh()
    app = create_app(Config(), registry=reg, catalog=FakeCatalog(), ch=ch)
    return TestClient(app), ch


def test_route_403_without_sql_scope():
    c, _ = _client(["dataset:*"])
    r = c.post("/v1/sql", json={"query": "SELECT event_id FROM task_completed_raw"},
               headers={"X-API-Key": KEY})
    assert r.status_code == 403


def test_route_400_on_rejected_sql():
    c, _ = _client(["sql"])
    r = c.post("/v1/sql", json={"query": "SELECT * FROM secret_financials"},
               headers={"X-API-Key": KEY})
    assert r.status_code == 400


def test_route_200_happy_path():
    c, ch = _client(["sql", "dataset:*"])
    r = c.post("/v1/sql", json={"query": "SELECT event_id FROM task_completed_raw"},
               headers={"X-API-Key": KEY})
    assert r.status_code == 200
    body = r.json()
    assert body["data"] == [{"event_id": "e1"}]
    assert "LIMIT" in ch.last_sql
