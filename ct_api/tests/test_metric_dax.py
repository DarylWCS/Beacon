from datetime import datetime, timezone

import pytest

from app.metrics.dax import DaxError, base_expression, dax_name, export_dax, translate
from app.models.accumulator import Accumulator
from app.models.metric import Metric

NAMES = {"a": "Shipped", "b": "Ordered", "c": "Hours"}


def acc(acc_id, name, **kw):
    base = dict(id=acc_id, display_name=name, type="SUM", source_kind="view", is_snapshot=False,
                built_mode="view", build_status="live", definition_version=1, detail_level="1d")
    return Accumulator(**{**base, **kw})


@pytest.mark.parametrize("formula,dax", [
    ("a", "[Shipped]"),
    ("a / b", "DIVIDE ( [Shipped], [Ordered] )"),
    ("a / b * 100", "( DIVIDE ( [Shipped], [Ordered] ) * 100 )"),
    ("a + b - c", "( ( [Shipped] + [Ordered] ) - [Hours] )"),
    ("-a", "- ( [Shipped] )"),
    ("IF(b > 0, a / b * 100, 0)", "IF ( [Ordered] > 0, ( DIVIDE ( [Shipped], [Ordered] ) * 100 ), 0 )"),
    ("IF(a == b, 1, 0)", "IF ( [Shipped] = [Ordered], 1, 0 )"),
    ("IF(a != b, 1, 0)", "IF ( [Shipped] <> [Ordered], 1, 0 )"),
    ("IF(a > 0 and b > 0, 1, 0)", "IF ( ( [Shipped] > 0 && [Ordered] > 0 ), 1, 0 )"),
    ("IF(not a > 0, 1, 0)", "IF ( NOT ( [Shipped] > 0 ), 1, 0 )"),
    ("CLAMP(100 - a, 0, 100)", "MIN ( MAX ( ( 100 - [Shipped] ), 0 ), 100 )"),
    ("MAX(a, b, c)", "MAX ( MAX ( [Shipped], [Ordered] ), [Hours] )"),
    ("ABS(a - b)", "ABS ( ( [Shipped] - [Ordered] ) )"),
    ("a / (c / 60)", "DIVIDE ( [Shipped], DIVIDE ( [Hours], 60 ) )"),
    ("a * 1.5", "( [Shipped] * 1.5 )"),
])
def test_translate(formula, dax):
    assert translate(formula, NAMES) == dax


def test_every_division_is_divide():
    assert "/" not in translate("a / b / c + a / (b + c)", NAMES)


def test_unknown_measure():
    with pytest.raises(DaxError):
        translate("a / zz", NAMES)


@pytest.mark.parametrize("acc_type,expr", [
    ("COUNT", "SUM ( kv_x[n] )"), ("SUM", "SUM ( kv_x[total] )"),
    ("AVG", "DIVIDE ( SUM ( kv_x[total] ), SUM ( kv_x[n] ) )"),
    ("MIN", "MIN ( kv_x[lo] )"), ("MAX", "MAX ( kv_x[hi] )"),
    ("DISTINCT", "DISTINCTCOUNT ( kv_x[distinct_key] )"),
])
def test_base_expressions(acc_type, expr):
    assert base_expression(acc("x", "X", type=acc_type)) == expr


def test_last_and_snapshot():
    assert "CALCULATE ( MAX ( kv_x[last_value] ), kv_x[last_at] = t )" in base_expression(acc("x", "X", type="LAST"))
    snap = base_expression(acc("x", "X", is_snapshot=True))
    assert snap == "VAR d = MAX ( kv_x[bucket_date] ) RETURN CALCULATE ( SUM ( kv_x[total] ), kv_x[bucket_date] = d )"


def test_dax_name():
    assert dax_name("  Fill  [rate]  ") == "Fill rate"


def test_export_file():
    measures = [
        acc("shipped_qty", "Shipped Qty", owner="Daryl", standard_ref="M-073", built_mode="preagg",
            definition_version=2),
        acc("order_qty", "Order Qty"),
        acc("draft_one", "Draft", built_mode=None, build_status="error"),
    ]
    metrics = [
        Metric(id="fill_rate_qty", display_name="Fill Rate by Qty", definition_version=3, owner="Daryl",
               standard_ref="M-073", compare_last_year=True,
               formula="IF(order_qty > 0, shipped_qty / order_qty * 100, 0)",
               thresholds={"red": "< 95", "amber": "< 98", "green": ">= 98"}),
        Metric(id="order_total", display_name="Order Qty", formula="order_qty"),       # shares a measure's name
        Metric(id="broken", display_name="Broken", formula="draft_one * 2"),
    ]
    out = export_dax(metrics, measures, "Africa/Johannesburg", now=datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc))
    assert out.startswith("// Control Tower metric definitions — generated 2026-10-03T09:00Z from ct-api")
    assert "Data As Of = MIN ( kv__status[last_success_time] )" in out
    assert "// ---- kv_shipped_qty · Shipped Qty · v2 · owner Daryl · M-073 · pre-aggregated, every 60 min" in out
    assert "Shipped Qty = SUM ( kv_shipped_qty[total] )" in out
    assert "Order Qty (base) = SUM ( kv_order_qty[total] )" in out          # metric took the plain name
    assert "Order Qty = [Order Qty (base)]" in out
    assert ("Fill Rate by Qty = IF ( [Order Qty (base)] > 0, ( DIVIDE ( [Shipped Qty], [Order Qty (base)] ) "
            "* 100 ), 0 )") in out
    assert "// ---- Metric fill_rate_qty · v3 · owner Daryl · M-073" in out
    assert "Fill Rate by Qty LY = CALCULATE ( [Fill Rate by Qty], SAMEPERIODLASTYEAR ( dv_calendar[calendar_date] ) )" in out
    assert "Fill Rate by Qty YoY % = DIVIDE ( [Fill Rate by Qty] - [Fill Rate by Qty LY], [Fill Rate by Qty LY] )" in out
    assert "Fill Rate by Qty Status =" in out and 'kv__thresholds[metric_id], "fill_rate_qty"' in out
    assert "Order Qty Status" not in out
    assert "// measure draft_one: no live view" in out
    assert "// metric broken (a measure it uses is not exported)" in out
    assert "Draft =" not in out


@pytest.mark.asyncio
async def test_export_routes(client, db_session):
    db_session.add_all([acc("s", "S"), Metric(id="m", display_name="M", formula="s / 2")])
    await db_session.commit()
    r = await client.get("/api/v1/metrics/export/powerbi.dax")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert "M = DIVIDE ( [S], 2 )" in r.text
    one = await client.get("/api/v1/metrics/m/dax")
    assert one.status_code == 200 and "S = SUM ( kv_s[total] )" in one.text
    assert (await client.get("/api/v1/metrics/nope/dax")).status_code == 404


def test_status_uses_the_company_row_when_one_company_is_in_context():
    from app.metrics.dax import _status_measure
    out = _status_measure("Fill Rate", "fill_rate_qty")
    assert "VAR co = SELECTEDVALUE ( dv_warehouse[company_code], \"\" )" in out
    assert "VAR t = SELECTEDVALUE ( dv_warehouse[tenant_id], 0 )" in out
    assert "VAR cc = IF ( own, co, \"\" )" in out          # else the metric's own row
    assert "kv__thresholds[tenant_id], tt, kv__thresholds[company_code], cc" in out
