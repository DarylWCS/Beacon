from datetime import datetime, timezone

import pytest

from app.metrics import catalog
from app.models.accumulator import Accumulator
from app.models.metric import Metric
from tests.metric_fakes import FakeClickHouse


def acc(**kw):
    base = dict(id="shipped_qty", display_name="Shipped Qty", type="SUM", source_kind="view",
                event_sources=[], source_view="dv_shipment_line", time_column="header_ship_date",
                detail_level="1d", filter="", definition_version=1, build_status="live",
                built_mode="view", built_at=datetime(2026, 10, 3, 7, 0, tzinfo=timezone.utc))
    return Accumulator(**{**base, **kw})


def test_literals_escape_quotes_and_backslashes():
    assert catalog.lit("it's a \\ path") == "'it\\'s a \\\\ path'"
    assert catalog.lit(None) == "NULL"
    assert catalog.lit(3) == "3" and catalog.lit(True) == "1"
    assert catalog.lit(datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc)) == "'2026-10-03 09:00:00'"


def test_catalog_rows():
    rows = catalog.catalog_rows([
        acc(owner="Daryl", definition="Units shipped, by ship date", standard_ref="M-073",
            built_mode="preagg", definition_version=3),
        acc(id="pick_qty", display_name="Pick Qty", source_kind="event", source_view=None,
            event_sources=[{"event_type": "Perform a Pick", "field": "Pick Qty"}],
            time_column="timestamp", detail_level="1h", built_mode=None, build_status="error"),
    ])
    assert [r[0] for r in rows] == ["pick_qty", "shipped_qty"]
    pick, ship = rows
    assert pick[3] == "Perform a Pick" and pick[11] == "" and pick[12] is None
    assert ship[3] == "dv_shipment_line" and ship[8:12] == ("Daryl", "M-073", 3, "preagg")
    assert ship[12] == 60                                      # daily, pre-aggregated


def test_catalog_sql_is_a_values_view():
    sql = catalog.build_catalog_sql([acc(definition="Daryl's measure")])
    assert sql.startswith("CREATE OR REPLACE VIEW ct_reporting.kv__catalog\nDEFINER = CURRENT_USER")
    assert "SELECT * FROM VALUES('measure_id String, display_name String" in sql
    assert "'Daryl\\'s measure'" in sql


def test_empty_catalog_still_has_its_columns():
    sql = catalog.build_catalog_sql([])
    assert sql.endswith("WHERE 0")
    assert "(NULL" not in sql.split("VALUES(")[1][:5]            # first column is a String
    assert "built_at Nullable(DateTime)" in sql


def test_threshold_rows_are_parsed():
    rows = catalog.threshold_rows([
        Metric(id="fill", display_name="Fill", formula="a", definition_version=2,
               thresholds={"red": "< 95", "amber": "< 98", "green": ">= 98"}),
        Metric(id="none", display_name="None", formula="a", thresholds=None),
        Metric(id="partial", display_name="P", formula="a", thresholds={"red": "> 10", "amber": "", "green": ""}),
        Metric(id="bad", display_name="B", formula="a", thresholds={"red": "below target"}),
    ])
    assert rows == [
        ("fill", 0, "", "", "1970-01-01", "<", 95.0, "<", 98.0, ">=", 98.0, 2),
        ("partial", 0, "", "", "1970-01-01", ">", 10.0, "", None, "", None, 1),
    ]


def test_company_threshold_rows_follow_the_metric_row():
    rows = catalog.threshold_rows([
        Metric(id="fill", display_name="Fill", formula="a", thresholds={"red": "< 95"},
               company_thresholds=[{"tenant_id": 1, "company_code": "ZED", "red": "< 90", "amber": "", "green": ""},
                                   {"tenant_id": 1, "company_code": "CLICK", "red": "< 97", "amber": "", "green": ">= 99"}]),
        # a company override without a metric default still publishes
        Metric(id="only", display_name="Only", formula="a", thresholds=None,
               company_thresholds=[{"tenant_id": 2, "company_code": "01", "red": "> 5", "amber": "", "green": ""}]),
    ])
    assert [(r[0], r[1], r[2], r[5], r[6]) for r in rows] == [
        ("fill", 0, "", "<", 95.0), ("fill", 1, "CLICK", "<", 97.0), ("fill", 1, "ZED", "<", 90.0),
        ("only", 2, "01", ">", 5.0),
    ]


def test_status_view_joins_refreshes_onto_every_measure():
    sql = catalog.build_status_sql()
    assert "FROM ct_reporting.kv__catalog AS c\nLEFT JOIN" in sql
    assert "replaceRegexpOne(view, '^agg_(.+?)(_hot|_cold)?_mv$', '\\\\1')" in sql
    assert "WHERE database = 'ct_metric'" in sql
    assert "age_seconds > 2 * c.refresh_minutes * 60" in sql


@pytest.mark.asyncio
async def test_regenerate_writes_three_views(db_session):
    fake = FakeClickHouse()
    db_session.add(acc())
    await db_session.commit()
    assert await catalog.regenerate(db_session, fake.builder) is True
    names = [s.split("\n")[0] for s in fake.support]
    assert names == ["CREATE OR REPLACE VIEW ct_reporting.kv__catalog",
                     "CREATE OR REPLACE VIEW ct_reporting.kv__status",
                     "CREATE OR REPLACE VIEW ct_reporting.kv__thresholds"]


@pytest.mark.asyncio
async def test_regenerate_failure_is_reported_not_raised(db_session):
    fake = FakeClickHouse()
    fake.fail_on = "kv__catalog"
    assert await catalog.regenerate(db_session, fake.builder) is False
