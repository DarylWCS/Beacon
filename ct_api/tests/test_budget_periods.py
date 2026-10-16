from datetime import date
from decimal import Decimal

import pytest

from app.budgets import periods


@pytest.mark.parametrize("ptype,start,n", [
    ("month", date(2026, 2, 1), 28), ("month", date(2028, 2, 1), 29),
    ("month", date(2026, 10, 1), 31), ("month", date(2026, 11, 1), 30),
    ("week", date(2026, 10, 12), 7), ("day", date(2026, 10, 15), 1)])
def test_days_in(ptype, start, n):
    assert periods.days_in(ptype, start) == n


def test_period_end_is_exclusive():
    assert periods.period_end("month", date(2026, 12, 1)) == date(2027, 1, 1)
    assert periods.period_end("week", date(2026, 12, 28)) == date(2027, 1, 4)
    assert periods.period_end("day", date(2026, 10, 15)) == date(2026, 10, 16)


@pytest.mark.parametrize("ptype,d,problem", [
    ("month", date(2026, 10, 1), None),
    ("month", date(2026, 10, 2), "month budgets start on the 1st: did you mean 2026-10-01?"),
    ("week", date(2026, 10, 12), None),                     # Monday
    ("week", date(2026, 10, 18), "week budgets start on a Monday: did you mean 2026-10-12?"),  # Sunday
    ("day", date(2026, 10, 18), None)])
def test_start_problem(ptype, d, problem):
    assert periods.start_problem(ptype, d) == problem


@pytest.mark.parametrize("value,ptype,start", [
    ("1000", "month", date(2026, 10, 1)),   # 31 days: 1000/31 truncates (plan B1)
    ("1000", "month", date(2026, 2, 1)),
    ("100", "week", date(2026, 10, 12)),
    ("7.5", "day", date(2026, 10, 15)),
    ("0.0001", "month", date(2026, 10, 1)),  # smaller than one slice: all on the last day
    ("99999999999999.9999", "month", date(2026, 10, 1))])
def test_spread_sums_back_exactly(value, ptype, start):
    days = periods.spread(Decimal(value), ptype, start)
    assert len(days) == periods.days_in(ptype, start)
    assert sum(v for _, v in days) == Decimal(value)
    assert days[0][0] == start
    assert all(v >= 0 for _, v in days)


def test_spread_matches_dv_budget_rule():
    """Every day the truncated slice, the last day the remainder; as the SQL view."""
    days = periods.spread(Decimal("1000"), "month", date(2026, 10, 1))
    assert days[0][1] == Decimal("32.2580")
    assert days[-1][1] == Decimal("1000") - Decimal("32.2580") * 30


def test_overlaps():
    month = ("month", date(2026, 10, 1))
    assert periods.overlaps(*month, "day", date(2026, 10, 31))
    assert not periods.overlaps(*month, "day", date(2026, 11, 1))
    assert periods.overlaps(*month, "week", date(2026, 9, 28))   # week runs into October
    assert not periods.overlaps(*month, "week", date(2026, 9, 21))


def test_labels():
    assert periods.label("month", date(2026, 10, 1)) == "Oct 2026"
    assert periods.label("week", date(2026, 10, 12)) == "w/c 12 Oct 2026"
    assert periods.label("day", date(2026, 10, 5)) == "5 Oct 2026"
