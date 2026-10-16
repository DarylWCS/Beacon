from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.budget import BudgetCreate, BudgetResponse, BudgetUpdate

BASE = dict(company_code="CLICK", facility_code="1", warehouse_code="01", activity_code="picks",
            period_type="month", period_start="2026-10-01", budget_value="1000")


def test_valid_month():
    b = BudgetCreate(**BASE)
    assert b.section_code == "" and b.budget_value == Decimal("1000")


@pytest.mark.parametrize("ptype,start", [
    ("month", "2026-10-02"), ("week", "2026-10-18"), ("week", "2026-10-13")])
def test_period_must_start_on_its_first_day(ptype, start):
    with pytest.raises(ValidationError, match="did you mean"):
        BudgetCreate(**{**BASE, "period_type": ptype, "period_start": start})


def test_leap_february_and_any_day():
    BudgetCreate(**{**BASE, "period_start": "2028-02-01"})
    BudgetCreate(**{**BASE, "period_type": "day", "period_start": "2028-02-29"})


@pytest.mark.parametrize("value,msg", [
    ("-1", "negative"), ("100000000000000", "below"), ("1.23456", "4 decimal"),
    ("NaN", "finite")])
def test_value_limits(value, msg):
    with pytest.raises(ValidationError, match=msg):
        BudgetCreate(**{**BASE, "budget_value": value})


def test_trailing_zeros_are_not_extra_places():
    assert BudgetCreate(**{**BASE, "budget_value": "1.50000"}).budget_value == Decimal("1.5")


def test_codes_are_stripped():
    b = BudgetCreate(**{**BASE, "warehouse_code": " 01 ", "section_code": " 03"})
    assert (b.warehouse_code, b.section_code) == ("01", "03")


def test_unknown_period_type():
    with pytest.raises(ValidationError):
        BudgetCreate(**{**BASE, "period_type": "quarter"})


def test_update_refuses_key_fields():
    with pytest.raises(ValidationError, match="delete the budget and create it again"):
        BudgetUpdate(**{"budget_value": "5", "warehouse_code": "02"})
    assert BudgetUpdate(budget_value="5").budget_value == Decimal("5")


def test_response_computes_period_fields():
    r = BudgetResponse(id="x", tenant_id=1, company_code="CLICK", facility_code="1",
                       warehouse_code="01", section_code="", activity_code="picks",
                       period_type="month", period_start=date(2026, 10, 1),
                       budget_value=Decimal("1000"), source="manual")
    assert r.period_end == date(2026, 11, 1)
    assert r.period_label == "Oct 2026"
    assert r.daily_value == Decimal("32.2580")
