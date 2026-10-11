"""The guard is the first line of defence for model-authored SQL, so the reject
matrix is exhaustive on purpose. A false accept here is a security bug; a false
reject is a retry."""
import pytest

from app.ai.sql_guard import SqlNotAllowed, validate_sql

KNOWN = {
    "ct_master.v_scwt_task",
    "ct_master.scwt_task_current",
    "ct_master.scwt_task_raw",
    "ct_master.v_scwt_booking_delay",
    "ct_master.item_master_current",
    "ct_events.perform_a_pick_raw",
    "ct.scwt_plan_ship_lin",
}


def v(sql, **kw):
    return validate_sql(sql, KNOWN, **kw)


# --------------------------------------------------------------------------- rejects

@pytest.mark.parametrize("sql,because", [
    ("SELECT 1 FROM ct.scwt_plan_ship_lin; DROP TABLE ct.scwt_plan_ship_lin", "two statements"),
    ("INSERT INTO ct.scwt_plan_ship_lin VALUES (1)", "not a select"),
    ("ALTER TABLE ct.scwt_plan_ship_lin DELETE WHERE 1", "alter"),
    ("DROP TABLE ct.scwt_plan_ship_lin", "drop"),
    ("TRUNCATE TABLE ct.scwt_plan_ship_lin", "truncate"),
    ("CREATE TABLE x (a Int32) ENGINE=Memory", "create"),
    ("OPTIMIZE TABLE ct.scwt_plan_ship_lin FINAL", "optimize"),
    ("GRANT SELECT ON ct.* TO ct_ai", "grant"),
    ("SELECT * FROM url('http://evil/x', CSV)", "url table function"),
    ("SELECT * FROM s3('s3://b/k', 'CSV')", "s3 table function"),
    ("SELECT * FROM remote('other:9000', ct.t)", "remote table function"),
    ("SELECT * FROM file('/etc/passwd', 'CSV')", "file table function"),
    ("SELECT count() FROM system.query_log", "system table not allowlisted"),
    ("SELECT count() FROM system.users", "system table not allowlisted"),
    ("SELECT 1 FROM ct.scwt_plan_ship_lin INTO OUTFILE '/tmp/x'", "into outfile"),
    ("SELECT 1 FROM ct.scwt_plan_ship_lin FORMAT JSON", "format clause"),
    ("SELECT 1 FROM ct.scwt_plan_ship_lin SETTINGS max_threads = 1", "settings clause"),
    ("SELECT * FROM scwt_task_current", "unqualified table"),
    ("SELECT * FROM ct_events.nope_raw", "unknown table"),
    ("SELECT * FROM public.item_master_current", "unknown database"),
    ("", "empty"),
    ("   ", "whitespace only"),
    ("-- just a comment", "empty after comment strip"),
])
def test_rejects(sql, because):
    with pytest.raises(SqlNotAllowed):
        v(sql)


def test_comment_split_verb_is_rejected():
    """Stripping comments must happen before the keyword scan, or this slips through."""
    with pytest.raises(SqlNotAllowed):
        v("/* x */ DROP TABLE ct.scwt_plan_ship_lin")
    with pytest.raises(SqlNotAllowed):
        v("SELECT 1 FROM ct.scwt_plan_ship_lin -- \n; DROP TABLE ct.scwt_plan_ship_lin")


def test_unknown_table_message_suggests_near_matches():
    with pytest.raises(SqlNotAllowed) as e:
        v("SELECT * FROM ct_master.scwt_task_curent")       # typo
    assert "scwt_task_current" in str(e.value)


# --------------------------------------------------------------------------- accepts

def test_plain_aggregate():
    r = v("SELECT count() FROM ct_master.v_scwt_task")
    assert r.tables == ("ct_master.v_scwt_task",)
    assert r.sql.endswith("LIMIT 200")


def test_group_by_with_final():
    r = v("SELECT task_status, count() FROM ct_master.scwt_task_current FINAL GROUP BY 1")
    assert r.tables == ("ct_master.scwt_task_current",)


def test_cte_is_not_treated_as_a_table():
    r = v("WITH recent AS (SELECT * FROM ct_master.v_scwt_task) SELECT count() FROM recent")
    assert r.tables == ("ct_master.v_scwt_task",)


def test_multiple_ctes():
    sql = ("WITH a AS (SELECT 1 AS x FROM ct_master.v_scwt_task), "
           "b AS (SELECT 1 AS x FROM ct.scwt_plan_ship_lin) "
           "SELECT count() FROM a JOIN b ON a.x = b.x")
    r = v(sql)
    assert r.tables == ("ct.scwt_plan_ship_lin", "ct_master.v_scwt_task")


def test_join_across_databases():
    r = v("SELECT t.task_id FROM ct_master.v_scwt_task AS t "
          "JOIN ct.scwt_plan_ship_lin AS l ON l.plan_shipment = t.plan_shipment")
    assert r.tables == ("ct.scwt_plan_ship_lin", "ct_master.v_scwt_task")


def test_subquery_in_from():
    r = v("SELECT count() FROM (SELECT task_id FROM ct_master.v_scwt_task)")
    assert r.tables == ("ct_master.v_scwt_task",)


def test_allowed_system_table():
    r = v("SELECT name FROM system.columns WHERE database = 'ct_master'")
    assert "system.columns" in r.tables or r.tables == ()


def test_array_join_is_not_a_table():
    r = v("SELECT x FROM ct_master.v_scwt_task ARRAY JOIN arr AS x")
    assert r.tables == ("ct_master.v_scwt_task",)


def test_string_literal_containing_banned_words_is_not_rejected():
    """The false-positive guard: blanking literals must happen before the keyword scan."""
    r = v("SELECT delay FROM ct_master.v_scwt_booking_delay "
          "WHERE delay_comment = 'system failure -- drop shipment'")
    assert r.tables == ("ct_master.v_scwt_booking_delay",)


def test_column_names_containing_banned_words_are_fine():
    r = v("SELECT update_serial, is_deleted, maint_user FROM ct_master.scwt_task_raw")
    assert r.tables == ("ct_master.scwt_task_raw",)


def test_escaped_quote_inside_literal():
    r = v("SELECT 1 FROM ct_master.v_scwt_task WHERE from_area = 'O''Brien drop zone'")
    assert r.tables == ("ct_master.v_scwt_task",)


# --------------------------------------------------------------------------- LIMIT

def test_limit_appended_when_absent():
    assert v("SELECT 1 FROM ct_master.v_scwt_task").sql.endswith("LIMIT 200")


def test_limit_lowered_when_too_high():
    r = v("SELECT 1 FROM ct_master.v_scwt_task LIMIT 5000")
    assert r.sql.endswith("LIMIT 200")


def test_limit_kept_when_already_low():
    r = v("SELECT 1 FROM ct_master.v_scwt_task LIMIT 10")
    assert r.sql.endswith("LIMIT 10")
    assert "200" not in r.sql


def test_limit_n_by_still_gets_an_outer_limit():
    """LIMIT n BY caps rows per group, not overall -- an outer cap is still needed."""
    r = v("SELECT task_id FROM ct_master.v_scwt_task ORDER BY task_id LIMIT 1 BY employee_code")
    assert r.sql.rstrip().endswith("LIMIT 200")
    assert "LIMIT 1 BY employee_code" in r.sql


def test_limit_inside_subquery_is_not_the_outer_limit():
    r = v("SELECT count() FROM (SELECT task_id FROM ct_master.v_scwt_task LIMIT 9999)")
    assert r.sql.rstrip().endswith("LIMIT 200")
    assert "LIMIT 9999" in r.sql          # the inner one is left alone


def test_limit_offset_form_is_clamped():
    r = v("SELECT 1 FROM ct_master.v_scwt_task LIMIT 10, 5000")
    assert "LIMIT 10, 200" in r.sql


def test_custom_max_limit():
    r = v("SELECT 1 FROM ct_master.v_scwt_task", max_limit=25)
    assert r.sql.endswith("LIMIT 25")


def test_trailing_semicolon_is_stripped_not_rejected():
    r = v("SELECT count() FROM ct_master.v_scwt_task;")
    assert ";" not in r.sql


# --- query parameters (report criteria) -------------------------------------------

def test_query_parameters_are_values_not_sql():
    known = {"ct_reporting.dv_assignment"}
    sql = ("SELECT section_code, count() FROM ct_reporting.dv_assignment "
           "WHERE warehouse_code = {warehouse:String} AND completed_ts >= {from:DateTime} "
           "AND completed_ts < {to:Nullable(DateTime64(3))} GROUP BY 1")
    safe = validate_sql(sql, known)
    assert "{from:DateTime}" in safe.sql and safe.tables == ("ct_reporting.dv_assignment",)


def test_a_brace_that_is_not_a_parameter_is_still_inspected():
    with pytest.raises(SqlNotAllowed):
        validate_sql("SELECT {'a': 1} FROM ct_master.t; DROP TABLE x", {"ct_master.t"})
    with pytest.raises(SqlNotAllowed):
        validate_sql("SELECT map('k', 1) FROM ct_master.t WHERE x = {drop table y}", {"ct_master.t"})
