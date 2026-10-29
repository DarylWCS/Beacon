import pytest
from pydantic import ValidationError

from app.metrics.definition import (
    MEASURE_NUMBER_FIELDS, bump_version, normalise_breakdowns,
)
from app.schemas.accumulator import AccumulatorCreate, AccumulatorDefinition
from app.schemas.metric import MetricCreate, MetricUpdate

EVENT = {"id": "pick_qty", "display_name": "Pick Qty", "type": "SUM",
         "event_sources": [{"event_type": "Perform a Pick", "field": "Pick Qty"}]}
VIEW = {"id": "shipped_qty", "display_name": "Shipped Qty", "type": "SUM", "source_kind": "view",
        "source_view": "dv_shipment_line", "value_column": "shipped_qty",
        "time_column": "header_ship_date"}


def test_event_measure_defaults():
    m = AccumulatorCreate(**EVENT)
    assert (m.source_kind, m.time_column, m.detail_level, m.preaggregate) == ("event", "timestamp", "1h", None)


def test_view_measure_ok():
    m = AccumulatorCreate(**VIEW, group_by=[{"field": "warehouse_code"}])
    assert m.group_by[0].field == "warehouse_code"


def test_group_by_accepts_strings_and_objects():
    m = AccumulatorCreate(**EVENT, group_by=["Warehouse", {"field": "Section", "as": "section_code"}])
    assert [(b.field, b.as_) for b in m.group_by] == [("Warehouse", None), ("Section", "section_code")]
    dumped = m.model_dump(by_alias=True)["group_by"]
    assert dumped[1] == {"field": "Section", "as": "section_code"}


def test_company_code_breakdown_is_dropped_not_refused():
    # every measure carries company_code already (tenancy phase 2)
    m = AccumulatorCreate(**EVENT, group_by=["Warehouse", {"field": "Company", "as": "company_code"}])
    assert [(b.field, b.as_) for b in m.group_by] == [("Warehouse", None)]


@pytest.mark.parametrize("change,message", [
    ({"type": "RATE"}, "type"),
    ({"id": "Bad-Id"}, "id"),
    ({"display_name": "Pick [qty]"}, "Power BI"),
    ({"event_sources": []}, "at least one event source"),
    ({"event_sources": [{"event_type": "Perform a Pick", "field": ""}]}, "only COUNT"),
    ({"detail_level": "5m"}, "detail_level"),
    ({"group_by": [{"field": "x", "as": "bucket"}]}, "reserved"),
    ({"group_by": ["Warehouse", {"field": "whse", "as": "warehouse"}]}, "both called"),
    ({"standard_ref": "m73"}, "standard_ref"),
    ({"refresh_minutes": 0}, "refresh_minutes"),
])
def test_event_measure_rejects(change, message):
    with pytest.raises(ValidationError) as e:
        AccumulatorCreate(**{**EVENT, **change})
    assert message in str(e.value)


@pytest.mark.parametrize("ref", ["M-073", "M-001/M-044", "M-001/M-044/M-045"])
def test_standard_ref_takes_one_or_several(ref):
    assert AccumulatorCreate(**EVENT, standard_ref=ref).standard_ref == ref
    assert MetricCreate(id="m", display_name="M", formula="a", standard_ref=ref).standard_ref == ref
    assert MetricUpdate(standard_ref=ref).standard_ref == ref


@pytest.mark.parametrize("ref", ["M-001/", "M-001, M-044", "M-001/M-044/M-045/M-047", "m-001"])
def test_standard_ref_rejects(ref):
    for build in (lambda: AccumulatorCreate(**EVENT, standard_ref=ref),
                  lambda: MetricCreate(id="m", display_name="M", formula="a", standard_ref=ref),
                  lambda: MetricUpdate(standard_ref=ref)):
        with pytest.raises(ValidationError):
            build()


@pytest.mark.parametrize("change,message", [
    ({"source_view": "kv_other"}, "dv_ or rv_"),
    ({"source_view": None}, "dv_ or rv_"),
    ({"value_column": None}, "needs a value column"),
    ({"detail_level": "1m"}, "event sources only"),
    ({"event_sources": [{"event_type": "x", "field": "y"}]}, "no event sources"),
    ({"time_column": "1; DROP"}, "not a column name"),
])
def test_view_measure_rejects(change, message):
    with pytest.raises(ValidationError) as e:
        AccumulatorCreate(**{**VIEW, **change})
    assert message in str(e.value)


def test_view_count_needs_no_value_column():
    AccumulatorDefinition(**{**VIEW, "type": "COUNT", "value_column": None})


def test_normalise_breakdowns():
    event = normalise_breakdowns(["Pick Date", {"field": "Warehouse", "as": "warehouse_code"}], slug_fields=True)
    assert [(b.field, b.as_) for b in event] == [("pick_date", "pick_date"), ("warehouse", "warehouse_code")]
    view = normalise_breakdowns([{"field": "warehouse_code"}], slug_fields=False)
    assert [(b.field, b.as_) for b in view] == [("warehouse_code", "warehouse_code")]


class _Row:
    definition_version = 1
    changed_at = None


def test_bump_version_only_for_number_fields():
    r = _Row()
    bump_version(r, {"display_name", "owner"}, MEASURE_NUMBER_FIELDS)
    assert r.definition_version == 1 and r.changed_at is None
    bump_version(r, {"filter"}, MEASURE_NUMBER_FIELDS)
    assert r.definition_version == 2 and r.changed_at is not None
