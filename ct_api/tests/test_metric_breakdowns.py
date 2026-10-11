from types import SimpleNamespace as NS

import pytest
from fastapi import HTTPException

from app.metrics.definition import breakdown_names, normalise_breakdowns
from app.metrics.service import resolve_breakdown, resolve_filters


def acc(group_by, kind="view", id="m"):
    return NS(id=id, group_by=group_by, source_kind=kind)


def test_company_code_is_offered_by_every_measure():
    a, b = acc([{"field": "warehouse_code"}]), acc(["Warehouse"], kind="event", id="e")
    assert resolve_breakdown("company_code", [a, b]) == "company_code"
    assert resolve_filters({"company_code": "CLICK"}, [a, b]) == [("company_code", "CLICK")]
    assert breakdown_names(a.group_by, slug_fields=False) == {"warehouse_code", "company_code"}


def test_stored_company_breakdown_is_ignored():
    stored = [{"field": "company_code"}, {"field": "facility_code"}]
    assert [b.as_ for b in normalise_breakdowns(stored, slug_fields=False)] == ["facility_code"]


def test_other_breakdowns_still_have_to_be_shared():
    with pytest.raises(HTTPException):
        resolve_breakdown("customer_code", [acc([{"field": "warehouse_code"}])])
