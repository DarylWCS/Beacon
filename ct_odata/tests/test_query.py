from decimal import Decimal

import pytest

from catalog import EntitySet, Prop
from errors import ODataError
from query import Options, build_count, build_select, json_value, parse_options


def es():
    return EntitySet("dv_task", "fact", [
        Prop("tenant_id", "UInt16", "Edm.Int32", False),
        Prop("task_id", "Int32", "Edm.Int32", False),
        Prop("employee_code", "Nullable(String)", "Edm.String", True),
        Prop("created_date", "Date", "Edm.Date", False),
        Prop("completed_ts", "Nullable(DateTime)", "Edm.DateTimeOffset", True, 0),
    ], key=["tenant_id", "task_id"], date_column="created_date")


def test_parse_options():
    o = parse_options([("$select", "task_id, created_date"), ("$orderby", "created_date desc,task_id"),
                       ("$top", "50"), ("$skip", "10"), ("$count", "true"), ("foo", "bar")])
    assert o.select == ["task_id", "created_date"]
    assert o.orderby == [("created_date", True), ("task_id", False)]
    assert (o.top, o.skip, o.count) == (50, 10, True)
    assert parse_options([("top", "5")]).top == 5                     # 4.01: $ optional
    assert parse_options([("$select", "*")]).select is None
    assert parse_options([("$format", "application/json;IEEE754Compatible=true")]).ieee754


@pytest.mark.parametrize("params,status", [
    ([("$expand", "x")], 501), ([("$apply", "groupby((a))")], 501), ([("$search", "x")], 501),
    ([("$format", "xml")], 501), ([("$top", "-1")], 400), ([("$top", "x")], 400),
    ([("$orderby", "a; drop")], 400), ([("$count", "yes")], 400), ([("$unknown", "1")], 400),
    ([("$top", "1"), ("$top", "2")], 400),
])
def test_bad_options(params, status):
    with pytest.raises(ODataError) as e:
        parse_options(params)
    assert e.value.status == status


def test_preview_rule():
    assert Options(top=100).is_preview
    assert Options(top=100, skiptoken="t").is_preview                 # continuing a preview
    assert not Options(top=1001).is_preview
    assert not Options(top=100, skip=100).is_preview
    assert not Options().is_preview


def test_select_sql():
    plan = build_select(es(), Options(select=["task_id", "completed_ts"]), db="ct_reporting",
                        tenant=1, page=100)
    assert plan.sql == (
        "SELECT `task_id`, if(isNull(`completed_ts`), NULL, concat(replaceOne(toString(`completed_ts`),"
        " ' ', 'T'), 'Z')) AS `__o1`, toString(`tenant_id`) AS `__k0`, toString(`task_id`) AS `__k1`"
        " FROM `ct_reporting`.`dv_task` WHERE `tenant_id` = %(tenant)s"
        " ORDER BY `tenant_id` ASC, `task_id` ASC LIMIT 101")
    assert plan.params == {"tenant": 1}


def test_orderby_then_key_and_nulls_last():
    plan = build_select(es(), Options(orderby=[("employee_code", True)], skip=20), db="ct_reporting",
                        tenant=1, page=10)
    assert "ORDER BY `employee_code` DESC NULLS LAST, `tenant_id` ASC, `task_id` ASC LIMIT 11 OFFSET 20" in plan.sql
    assert plan.order_cols == [("employee_code", True), ("tenant_id", False), ("task_id", False)]


def test_keyset_chain():
    plan = build_select(es(), Options(orderby=[("employee_code", False)]), db="ct_reporting",
                        tenant=1, page=10, after=["DJF", "1", "110249212"])
    where = plan.sql.split(" WHERE ")[1].split(" ORDER BY ")[0]
    assert where == (
        "`tenant_id` = %(tenant)s AND "
        "((ifNull(`employee_code` > CAST(%(k0)s AS String), 0) OR isNull(`employee_code`)) OR "
        "((ifNull(`employee_code` = CAST(%(k0)s AS String), 0)) AND "
        "((ifNull(`tenant_id` > CAST(%(k1)s AS UInt16), 0)) OR "
        "((ifNull(`tenant_id` = CAST(%(k1)s AS UInt16), 0)) AND "
        "((ifNull(`task_id` > CAST(%(k2)s AS Int32), 0)))))))")
    assert plan.params == {"tenant": 1, "k0": "DJF", "k1": "1", "k2": "110249212"}
    assert "OFFSET" not in plan.sql                                     # $skip only on page 1


def test_keyset_after_a_null():
    plan = build_select(es(), Options(orderby=[("employee_code", False)]), db="ct_reporting",
                        tenant=1, page=10, after=[None, "1", "5"])
    assert "(0) OR ((isNull(`employee_code`)) AND" in plan.sql          # only later NULL rows


def test_unknown_columns_refused():
    for opts in (Options(select=["nope"]), Options(orderby=[("nope", False)])):
        with pytest.raises(ODataError) as e:
            build_select(es(), opts, db="ct_reporting", tenant=1, page=10)
        assert e.value.status == 400


def test_count_sql():
    assert build_count(es(), db="ct_reporting", tenant=1) == (
        "SELECT count() FROM `ct_reporting`.`dv_task` WHERE `tenant_id` = %(tenant)s", {"tenant": 1})


def test_no_tenant_guard_without_tenant_column():
    cal = EntitySet("dv_calendar", "dimension", [Prop("calendar_date", "Date", "Edm.Date", False)],
                    key=["calendar_date"])
    assert "WHERE" not in build_select(cal, Options(), db="ct_reporting", tenant=1, page=10).sql


def test_json_values():
    assert json_value(Decimal("12.50000"), "Edm.Decimal", False) == 12.5
    assert json_value(Decimal("18446744073709551615"), "Edm.Decimal", False) == 18446744073709551615
    assert json_value(Decimal("12.50000"), "Edm.Decimal", True) == "12.50000"
    assert json_value(2 ** 62, "Edm.Int64", True) == str(2 ** 62)
    assert json_value(float("nan"), "Edm.Double", False) == "NaN"
    assert json_value(float("-inf"), "Edm.Double", False) == "-INF"
    from datetime import date
    assert json_value(date(2026, 10, 1), "Edm.Date", False) == "2026-10-01"
    assert json_value(None, "Edm.String", False) is None
    assert json_value(1, "Edm.Boolean", False) is True


def test_keyset_is_bracketed_beside_a_filter():
    """The chain is an OR: unbracketed, `tenant AND filter AND a OR (...)` would let every
    later row through whatever the filter says (found live, 19 Oct 2026)."""
    plan = build_select(es(), Options(), db="ct_reporting", tenant=1, page=10,
                        filter_sql="`created_date` >= toDate(%(p1)s)", filter_params={"p1": "2026-09-01"},
                        after=["1", "5"])
    where = plan.sql.split(" WHERE ")[1].split(" ORDER BY ")[0]
    assert where.startswith("`tenant_id` = %(tenant)s AND (`created_date` >= toDate(%(p1)s)) AND ((")
    assert where.endswith("))")
    depth = 0
    for i, ch in enumerate(where):                     # no top-level OR anywhere
        depth += (ch == "(") - (ch == ")")
        assert not (depth == 0 and where[i:i + 4] == " OR ")
