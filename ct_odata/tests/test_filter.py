"""$filter corpus (spec test 1): operators, functions, precedence, literals, refusals."""
from datetime import date
from decimal import Decimal

import pytest

from catalog import EntitySet, Prop
from errors import ODataError
from odata_filter import compile_filter


def task():
    return EntitySet("dv_task", "fact", [
        Prop("tenant_id", "UInt16", "Edm.Int32", False),
        Prop("task_id", "Int32", "Edm.Int32", False),
        Prop("employee_code", "Nullable(String)", "Edm.String", True),
        Prop("pallet_qty", "Decimal(15, 5)", "Edm.Decimal", False, 15, 5),
        Prop("cycle", "Nullable(Float64)", "Edm.Double", True),
        Prop("created_date", "Date", "Edm.Date", False),
        Prop("completed_ts", "Nullable(DateTime64(3, 'UTC'))", "Edm.DateTimeOffset", True, 3),
        Prop("is_ok", "Bool", "Edm.Boolean", False),
        Prop("uid", "UUID", "Edm.Guid", False),
    ], key=["tenant_id", "task_id"], date_column="created_date")


def kv():
    return EntitySet("kv_picks", "measures", [
        Prop("tenant_id", "UInt16", "Edm.Int32", False),
        Prop("bucket", "DateTime", "Edm.DateTimeOffset", False, 0),
        Prop("bucket_date", "Date", "Edm.Date", False)], key=["tenant_id", "bucket"])


def sql(text, es=None, **kw):
    c = compile_filter(es or task(), text, **kw)
    return c.sql, c.params


@pytest.mark.parametrize("text,expected,params", [
    ("task_id eq 5", "`task_id` = %(p1)s", {"p1": 5}),
    ("task_id ne 5", "`task_id` != %(p1)s", {"p1": 5}),
    ("task_id gt 5", "`task_id` > %(p1)s", {"p1": 5}),
    ("task_id ge 5", "`task_id` >= %(p1)s", {"p1": 5}),
    ("task_id lt 5", "`task_id` < %(p1)s", {"p1": 5}),
    ("task_id le 5", "`task_id` <= %(p1)s", {"p1": 5}),
    ("5 lt task_id", "%(p1)s < `task_id`", {"p1": 5}),
    ("employee_code eq 'O''Brien'", "`employee_code` = %(p1)s", {"p1": "O'Brien"}),
    ("employee_code eq null", "isNull(`employee_code`)", {}),
    ("null ne employee_code", "isNotNull(`employee_code`)", {}),
    ("employee_code in ('A', 'B')", "`employee_code` IN (%(p1)s, %(p2)s)", {"p1": "A", "p2": "B"}),
    ("pallet_qty gt 2.5", "`pallet_qty` > %(p1)s", {"p1": Decimal("2.5")}),
    ("cycle lt 1e3", "`cycle` < %(p1)s", {"p1": 1000.0}),
    ("task_id eq -3", "`task_id` = %(p1)s", {"p1": -3}),
    ("is_ok", "`is_ok`", {}),
    ("is_ok eq true", "`is_ok` = true", {}),
    ("not is_ok", "NOT (`is_ok`)", {}),
    ("uid eq 01234567-89ab-cdef-0123-456789abcdef",
     "`uid` = toUUID(%(p1)s)", {"p1": "01234567-89ab-cdef-0123-456789abcdef"}),
    ("created_date ge 2026-10-01", "`created_date` >= toDate(%(p1)s)", {"p1": "2026-10-01"}),
    ("completed_ts ge 2026-10-01T08:00:00+02:00",
     "`completed_ts` >= toDateTime64(%(p1)s, 6, 'UTC')", {"p1": "2026-10-01 06:00:00.000000"}),
    ("completed_ts lt 2026-10-01T08:00Z",
     "`completed_ts` < toDateTime64(%(p1)s, 6, 'UTC')", {"p1": "2026-10-01 08:00:00.000000"}),
    ("completed_ts ge 2026-10-01", "`completed_ts` >= toDateTime64(%(p1)s, 6, 'UTC')",
     {"p1": "2026-10-01 00:00:00.000000"}),
])
def test_comparisons_and_literals(text, expected, params):
    assert sql(text) == (expected, params)


@pytest.mark.parametrize("text,expected", [
    ("contains(employee_code,'DJ')", "positionUTF8(`employee_code`, %(p1)s) > 0"),
    ("startswith(employee_code,'D')", "startsWith(`employee_code`, %(p1)s)"),
    ("endswith(employee_code,'F')", "endsWith(`employee_code`, %(p1)s)"),
    ("tolower(employee_code) eq 'djf'", "lowerUTF8(`employee_code`) = %(p1)s"),
    ("toupper(employee_code) eq 'DJF'", "upperUTF8(`employee_code`) = %(p1)s"),
    ("trim(employee_code) eq 'x'", "trimBoth(`employee_code`) = %(p1)s"),
    ("length(employee_code) gt 2", "lengthUTF8(`employee_code`) > %(p1)s"),
    ("indexof(employee_code,'J') eq 1",
     "(toInt64(positionUTF8(`employee_code`, %(p1)s)) - 1) = %(p2)s"),
    ("substring(employee_code,1) eq 'JF'", "substringUTF8(`employee_code`, %(p1)s + 1) = %(p2)s"),
    ("substring(employee_code,0,2) eq 'DJ'",
     "substringUTF8(`employee_code`, %(p1)s + 1, %(p2)s) = %(p3)s"),
    ("year(created_date) eq 2026", "toYear(`created_date`) = %(p1)s"),
    ("month(created_date) eq 10", "toMonth(`created_date`) = %(p1)s"),
    ("day(created_date) eq 1", "toDayOfMonth(`created_date`) = %(p1)s"),
    ("hour(completed_ts) ge 6", "toHour(`completed_ts`) >= %(p1)s"),
    ("minute(completed_ts) eq 0", "toMinute(`completed_ts`) = %(p1)s"),
    ("second(completed_ts) eq 0", "toSecond(`completed_ts`) = %(p1)s"),
    ("date(completed_ts) eq 2026-10-01", "toDate(`completed_ts`) = toDate(%(p1)s)"),
    ("time(completed_ts) ge 06:30", "formatDateTime(`completed_ts`, '%H:%i:%S') >= %(p1)s"),
    ("completed_ts lt now()", "`completed_ts` < now64(6, 'UTC')"),
])
def test_functions(text, expected):
    assert sql(text)[0] == expected


def test_time_literal_is_padded():
    assert sql("time(completed_ts) ge 06:30")[1] == {"p1": "06:30:00"}


@pytest.mark.parametrize("text,expected", [
    ("task_id add 1 eq 5", "(`task_id` + %(p1)s) = %(p2)s"),
    ("task_id sub 1 gt 5", "(`task_id` - %(p1)s) > %(p2)s"),
    ("task_id mul 2 gt 5", "(`task_id` * %(p1)s) > %(p2)s"),
    ("task_id div 2 eq 5", "intDiv(`task_id`, %(p1)s) = %(p2)s"),
    ("pallet_qty div 2 gt 1", "(`pallet_qty` / %(p1)s) > %(p2)s"),
    ("task_id mod 2 eq 0", "modulo(`task_id`, %(p1)s) = %(p2)s"),
    ("task_id add 1 mul 2 eq 5", "(`task_id` + (%(p1)s * %(p2)s)) = %(p3)s"),
])
def test_arithmetic_and_precedence(text, expected):
    assert sql(text)[0] == expected


def test_logic_precedence_and_parentheses():
    assert sql("task_id eq 1 or task_id eq 2 and is_ok")[0] == \
        "(`task_id` = %(p1)s) OR ((`task_id` = %(p2)s) AND (`is_ok`))"
    assert sql("(task_id eq 1 or task_id eq 2) and is_ok")[0] == \
        "((`task_id` = %(p1)s) OR (`task_id` = %(p2)s)) AND (`is_ok`)"
    assert sql("not (task_id eq 1 and ((is_ok)))")[0] == \
        "NOT ((`task_id` = %(p1)s) AND (`is_ok`))"


def test_kv_bucket_is_wall_clock():
    # the offset is dropped, not converted: 08:00+02:00 means 08:00 on the tenant's clock
    assert sql("bucket ge 2026-10-01T08:00:00+02:00", kv(), wallclock=True) == \
        ("`bucket` >= toDateTime64(%(p1)s, 6)", {"p1": "2026-10-01 08:00:00.000000"})
    assert sql("bucket lt now()", kv(), wallclock=True, tenant_tz="Africa/Johannesburg") == \
        ("`bucket` < toDateTime64(toString(now64(6, %(p1)s)), 6)", {"p1": "Africa/Johannesburg"})


@pytest.mark.parametrize("text,fragment", [
    ("nope eq 1", "no property 'nope'"),
    ("task_id eq 'x'", "cannot compare int with string"),
    ("frobnicate(task_id)", "unknown function 'frobnicate'"),
    ("task_id eq", "expected a value"),
    ("task_id eq 1 extra", "unexpected 'extra'"),
    ("(task_id eq 1", "expected ')'"),
    ("employee_code gt null", "null can only be compared"),
    ("task_id", "must be a true/false condition"),
    ("contains(task_id, 'x')", "cannot take a int argument"),
    ("employee_code add 1 eq 2", "works on numbers"),
    ("task_id in (1, task_id)", "literal values only"),
    ("employee_code eq 'x'); DROP TABLE t; --", "unexpected"),
    ("employee_code eq 'unterminated", "unexpected"),
    ("task_id eq 1; drop", "unexpected"),
    ("task_id eq 0x1F", "unexpected"),
    ("created_date ge 2026-13-45", "is not a date"),
    ("employee_code eq `x`", "unexpected"),
    ("tenant_id eq 1 or 1 eq 1 or " * 3 + "is_ok", None),        # fine: long but valid
])
def test_rejections(text, fragment):
    if fragment is None:
        compile_filter(task(), text)
        return
    with pytest.raises(ODataError) as e:
        compile_filter(task(), text)
    assert e.value.status == 400 and e.value.code == "bad_filter"
    assert fragment in e.value.message and "position" in e.value.message


def test_injection_text_stays_in_a_bind():
    c = compile_filter(task(), "employee_code eq '''); DROP TABLE x; --'")
    assert c.sql == "`employee_code` = %(p1)s" and c.params == {"p1": "'); DROP TABLE x; --"}


def test_too_deep_and_too_long():
    with pytest.raises(ODataError):
        compile_filter(task(), "(" * 100 + "is_ok" + ")" * 100)
    with pytest.raises(ODataError):
        compile_filter(task(), "is_ok or " * 2000 + "is_ok")


# --------------------------------------------------------------------------- window (spec test 5)

@pytest.mark.parametrize("text,days", [
    ("created_date ge 2026-10-01 and created_date lt 2026-11-01", 31),
    ("created_date ge 2026-10-01 and created_date le 2026-10-31", 31),        # le covers the day
    ("created_date eq 2026-10-01", 1),
    ("2026-10-01 le created_date and 2026-10-03 gt created_date", 2),          # flipped sides
    ("created_date ge 2026-01-01 and created_date le 2026-04-02", 92),
    ("created_date ge 2026-01-01 and created_date le 2026-04-03", 93),
    ("created_date ge 2026-10-01 and created_date ge 2026-10-20 and created_date lt 2026-11-01", 12),
    ("employee_code eq 'x' and (created_date ge 2026-10-01 and created_date lt 2026-10-08)", 7),
    ("created_date ge 2026-10-01", None),                                      # one-sided
    ("created_date ge 2026-10-01 or created_date lt 2026-10-08", None),        # under or
    ("not (created_date lt 2026-10-01) and created_date lt 2026-10-08", None), # under not
    ("year(created_date) eq 2026", None),
    ("created_date ge 2026-10-01T00:00:00Z and created_date lt 2026-10-02T12:00:00Z", 1.5),
])
def test_window_days(text, days):
    assert compile_filter(task(), text).window_days == days


def test_window_on_a_datetime_column():
    es = task()
    es.date_column = "completed_ts"
    c = compile_filter(es, "completed_ts ge 2026-10-01T00:00:00Z and completed_ts lt 2026-10-01T12:00:00Z")
    assert c.window_days == 0.5
    assert compile_filter(es, "completed_ts eq 2026-10-01T00:00:00Z").window_days == 0
    assert date(2026, 10, 1)            # (keeps the import honest)
