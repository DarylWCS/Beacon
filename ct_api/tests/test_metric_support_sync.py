"""ct_plan.metric_thresholds / metric_definitions / metric_sync_log (7 Dec 2026).

The cases in docs/superpowers/specs/2026-12-07-table-backed-kv-threshold-views-design.md.
`fake.live_rows(table)` is what the kv__ view over that table returns: the newest set,
without its sync_version.
"""
from datetime import date, datetime, timezone

import pytest

from app.metrics import catalog, support_ddl as sddl, support_sync
from app.models.accumulator import Accumulator
from app.models.metric import Metric
from tests.metric_fakes import (
    CATALOG_TABLE, DEFINITIONS_TABLE, LOG_TABLE, THRESHOLDS_TABLE, FakeClickHouse,
)


def acc(**kw):
    base = dict(id="a", display_name="A", type="SUM", source_kind="view", event_sources=[],
                source_view="dv_shipment_line", time_column="header_ship_date", detail_level="1d",
                filter="", definition_version=1, build_status="live", built_mode="view")
    return Accumulator(**{**base, **kw})


def metric(mid="fill", **kw):
    base = dict(id=mid, display_name=mid.title(), formula="a", unit="%")
    return Metric(**{**base, **kw})


async def _push(db, fake, metrics, measures=None):
    """What catalog.regenerate() does, without the view statements."""
    for obj in list(metrics) + list(measures or []):
        db.add(obj)
    await db.commit()
    return await support_sync.push_from_db(db, fake.builder)


# ------------------------------------------------------------------ a first update

@pytest.mark.asyncio
async def test_first_update_fills_every_table_and_logs_one_row(db_session):
    fake = FakeClickHouse()
    result = await _push(db_session, fake, [metric(thresholds={"red": "< 95"})], [acc()])

    assert result["written"] is True and result["error"] is None
    assert (result["threshold_rows"], result["metric_rows"], result["catalog_rows"]) == (1, 1, 1)
    assert len(fake.rows[LOG_TABLE]) == 1
    version = fake.rows[LOG_TABLE][0][0]
    assert result["sync_version"] == version

    (threshold,) = fake.live_rows(THRESHOLDS_TABLE)
    assert threshold[:7] == ("fill", 0, "", "", date(1970, 1, 1), "<", 95.0)
    (definition,) = fake.live_rows(DEFINITIONS_TABLE)
    assert definition[0] == "fill" and definition[7] == "< 95"       # metric_id, red
    (measure,) = fake.live_rows(CATALOG_TABLE)
    assert measure[0] == "a" and measure[3] == "dv_shipment_line"    # measure_id, source


@pytest.mark.asyncio
async def test_before_the_first_update_the_views_are_empty(db_session):
    """max() over an empty log is 0, which matches no row: empty, never wrong."""
    fake = FakeClickHouse()
    assert fake.live_rows(THRESHOLDS_TABLE) == [] and fake.live_rows(DEFINITIONS_TABLE) == []
    assert fake.live_rows(CATALOG_TABLE) == []
    assert support_sync._last_update(fake.builder) == (0, "", {})


@pytest.mark.asyncio
async def test_the_log_row_is_written_last(db_session):
    """Until it lands the views still show the previous set, so a reader never sees half
    an update and the rows a failed update left behind are never shown."""
    fake = FakeClickHouse()
    order = []
    plain_insert = fake.builder.insert

    def watching(table, rows, columns):
        order.append(table)
        plain_insert(table, rows, columns)

    fake.builder.insert = watching
    await _push(db_session, fake, [metric(thresholds={"red": "< 95"})], [acc()])
    assert order == [THRESHOLDS_TABLE, DEFINITIONS_TABLE, CATALOG_TABLE, LOG_TABLE]


# ------------------------------------------------------------------ no change

@pytest.mark.asyncio
async def test_an_update_with_no_change_writes_nothing(db_session):
    fake = FakeClickHouse()
    await _push(db_session, fake, [metric(thresholds={"red": "< 95"})], [acc()])
    before = dict(fake.rows)

    again = await support_sync.push_from_db(db_session, fake.builder)
    assert again["written"] is False and again["unchanged"] is True
    assert {k: len(v) for k, v in fake.rows.items()} == {k: len(v) for k, v in before.items()}

    resync = await support_sync.resync(db_session, fake.builder)
    assert resync["unchanged"] is True and len(fake.rows[LOG_TABLE]) == 1


# ------------------------------------------------------------------ changes

@pytest.mark.asyncio
async def test_a_changed_threshold_writes_a_new_set_and_keeps_the_old(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m], [acc()])
    first = fake.rows[LOG_TABLE][0][0]

    m.thresholds = {"red": "< 90"}
    await db_session.commit()
    result = await support_sync.push_from_db(db_session, fake.builder)

    assert result["written"] is True and result["sync_version"] > first
    assert [r[6] for r in fake.live_rows(THRESHOLDS_TABLE)] == [90.0]       # the view: new only
    assert len(fake.rows[THRESHOLDS_TABLE]) == 2                           # the table: history
    assert sorted(r[0] for r in fake.rows[LOG_TABLE]) == [first, result["sync_version"]]


@pytest.mark.asyncio
async def test_a_removed_threshold_leaves_the_metric_in_kv__metrics_only(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m], [acc()])

    m.thresholds = None
    await db_session.commit()
    await support_sync.push_from_db(db_session, fake.builder)

    assert fake.live_rows(THRESHOLDS_TABLE) == []
    assert [r[0] for r in fake.live_rows(DEFINITIONS_TABLE)] == ["fill"]


@pytest.mark.asyncio
async def test_a_deleted_metric_is_in_neither_view(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m, metric("other")], [acc()])

    await db_session.delete(m)
    await db_session.commit()
    await support_sync.push_from_db(db_session, fake.builder)

    assert [r[0] for r in fake.live_rows(THRESHOLDS_TABLE)] == []
    assert [r[0] for r in fake.live_rows(DEFINITIONS_TABLE)] == ["other"]


@pytest.mark.asyncio
async def test_a_company_override_adds_a_row_for_that_tenant(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m], [acc()])

    m.company_thresholds = [{"tenant_id": 1, "company_code": "CLICK", "red": "< 97",
                             "amber": "", "green": ""}]
    await db_session.commit()
    await support_sync.push_from_db(db_session, fake.builder)

    rows = fake.live_rows(THRESHOLDS_TABLE)
    assert [(r[0], r[1], r[2], r[6]) for r in rows] == [
        ("fill", 0, "", 95.0),            # the metric's default, every company
        ("fill", 1, "CLICK", 97.0),       # the override
    ]


@pytest.mark.asyncio
async def test_no_metric_has_thresholds(db_session):
    fake = FakeClickHouse()
    await _push(db_session, fake, [metric(), metric("other")], [acc()])
    assert fake.live_rows(THRESHOLDS_TABLE) == []
    assert [r[0] for r in fake.live_rows(DEFINITIONS_TABLE)] == ["fill", "other"]


@pytest.mark.asyncio
async def test_a_threshold_that_does_not_parse_is_left_out(db_session):
    """As before this change: the row is skipped and logged, the rest of the set lands."""
    fake = FakeClickHouse()
    await _push(db_session, fake, [metric(thresholds={"red": "below target"}),
                                   metric("ok", thresholds={"red": "< 1"})], [acc()])
    assert [r[0] for r in fake.live_rows(THRESHOLDS_TABLE)] == ["ok"]
    assert [r[0] for r in fake.live_rows(DEFINITIONS_TABLE)] == ["fill", "ok"]


# ------------------------------------------------------------------ versions

@pytest.mark.asyncio
async def test_a_version_is_never_reused_even_within_one_millisecond(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m], [acc()])
    seen = []
    for value in ("< 94", "< 93", "< 92"):
        m.thresholds = {"red": value}
        await db_session.commit()
        seen.append((await support_sync.push_from_db(db_session, fake.builder))["sync_version"])
    assert seen == sorted(seen) and len(set(seen)) == 3


# ------------------------------------------------------------------ failure and retry

@pytest.mark.asyncio
async def test_a_failed_insert_leaves_the_previous_set_showing(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m], [acc()])
    good = fake.rows[LOG_TABLE][0][0]

    fake.fail_on = "metric_definitions"
    m.thresholds = {"red": "< 90"}
    await db_session.commit()
    result = await support_sync.push_from_db(db_session, fake.builder)

    assert result["written"] is False and result["error"]
    assert [r[0] for r in fake.rows[LOG_TABLE]] == [good]           # no log row for the failure
    assert [r[6] for r in fake.live_rows(THRESHOLDS_TABLE)] == [95.0]
    stored = await support_sync.last_result(db_session)
    assert stored["error"] and stored["written"] is False


@pytest.mark.asyncio
async def test_the_failure_raises_the_alert_and_the_next_update_clears_it(client, db_session):
    from app.models.atlas import Alert
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    db_session.add_all([m, acc()])
    await db_session.commit()

    fake.fail_on = "metric_thresholds"
    await support_sync.push_from_db(db_session, fake.builder)
    alert = await db_session.get(Alert, support_sync.ALERT_ID)
    assert alert is not None and "ClickHouse" in alert.detail["summary"]

    fake.fail_on = None
    assert (await support_sync.push_from_db(db_session, fake.builder))["written"] is True
    assert await db_session.get(Alert, support_sync.ALERT_ID) is None


# ------------------------------------------------------------------ the nightly compare

@pytest.mark.asyncio
async def test_compare_passes_when_clickhouse_holds_the_set(db_session):
    fake = FakeClickHouse()
    await _push(db_session, fake, [metric(thresholds={"red": "< 95"})], [acc()])
    result = await support_sync.compare(db_session, fake.builder)
    assert result["ok"] is True and result["problems"] == []


@pytest.mark.asyncio
async def test_compare_reports_clickhouse_behind_postgres(db_session):
    fake = FakeClickHouse()
    m = metric(thresholds={"red": "< 95"})
    await _push(db_session, fake, [m], [acc()])

    m.thresholds = {"red": "< 90"}          # saved, but never pushed
    await db_session.commit()
    result = await support_sync.compare(db_session, fake.builder)
    assert result["ok"] is False
    assert "behind ct_config" in result["problems"][0]


@pytest.mark.asyncio
async def test_compare_reports_a_table_emptied_by_hand(db_session):
    fake = FakeClickHouse()
    await _push(db_session, fake, [metric(thresholds={"red": "< 95"})], [acc()])
    fake.rows[THRESHOLDS_TABLE] = []
    result = await support_sync.compare(db_session, fake.builder)
    assert result["ok"] is False
    assert "holds 0 rows for the live set, not the 1" in result["problems"][0]


@pytest.mark.asyncio
async def test_compare_reports_an_empty_log(db_session):
    fake = FakeClickHouse()
    db_session.add_all([metric(thresholds={"red": "< 95"}), acc()])
    await db_session.commit()
    result = await support_sync.compare(db_session, fake.builder)
    assert result["ok"] is False and "nothing has been written" in result["problems"][0]


# ------------------------------------------------------------------ typing

def test_rows_are_coerced_to_the_column_types():
    """threshold_rows() and metric_rows() were written for SQL literals: a Date arrives as
    text and a timestamp with its Postgres offset. The client inserts typed values."""
    rows = catalog.threshold_rows([metric(thresholds={"red": "< 95"})])
    assert rows[0][4] == "1970-01-01"
    assert support_sync._coerce(rows, sddl.THRESHOLD_COLUMNS)[0][4] == date(1970, 1, 1)

    at = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)
    coerced = support_sync._coerce(
        catalog.metric_rows([metric(compare_last_year=True, created_at=at)], [acc()]),
        sddl.METRIC_COLUMNS)[0]
    assert coerced[11] == 1 and not isinstance(coerced[11], bool)
    assert coerced[15] == datetime(2026, 12, 7, 8, 0)      # UTC, without the offset


def test_the_insert_columns_lead_with_the_version():
    assert sddl.THRESHOLD_INSERT_COLUMNS[0] == "sync_version"
    assert sddl.THRESHOLD_INSERT_COLUMNS[1:] == tuple(n for n, _ in sddl.THRESHOLD_COLUMNS)
    assert sddl.METRIC_INSERT_COLUMNS[1:] == tuple(n for n, _ in sddl.METRIC_COLUMNS)
