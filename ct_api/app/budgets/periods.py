"""Budget periods: what a day, week or month covers, and how it spreads to days.

Pure date arithmetic, shared by the schemas (first-day rule), the overlap check and the
API's per-day figure. ct_reporting.dv_budget spreads the same way in SQL (spec D3, plan
B1): every day gets value / days truncated to 4 places and the last day the remainder,
so the days always sum to exactly what was keyed. Weeks are ISO weeks, starting Monday,
as dv_calendar.week_start_date.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

PERIOD_TYPES = ("day", "week", "month")
_FOUR_PLACES = Decimal("0.0001")


def days_in(period_type: str, start: date) -> int:
    if period_type == "month":
        return calendar.monthrange(start.year, start.month)[1]
    if period_type == "week":
        return 7
    return 1


def period_end(period_type: str, start: date) -> date:
    """The first day after the period (exclusive end)."""
    return start + timedelta(days=days_in(period_type, start))


def normalised_start(period_type: str, d: date) -> date:
    """The first day of the period that contains `d`."""
    if period_type == "month":
        return d.replace(day=1)
    if period_type == "week":
        return d - timedelta(days=d.weekday())
    return d


def start_problem(period_type: str, d: date) -> str | None:
    """Why `d` cannot start a `period_type` period, naming the date it should be; None if it can."""
    if period_type not in PERIOD_TYPES:
        return f"period_type must be one of {', '.join(PERIOD_TYPES)}"
    right = normalised_start(period_type, d)
    if right == d:
        return None
    rule = "month budgets start on the 1st" if period_type == "month" else "week budgets start on a Monday"
    return f"{rule}: did you mean {right.isoformat()}?"


def daily_slice(value: Decimal, period_type: str, start: date) -> Decimal:
    """What each day but the last gets: value / days, truncated to 4 places."""
    n = days_in(period_type, start)
    return (Decimal(value) / n).quantize(_FOUR_PLACES, rounding=ROUND_DOWN)


def spread(value: Decimal, period_type: str, start: date) -> list[tuple[date, Decimal]]:
    """(day, value) for every day of the period, exactly as dv_budget produces them."""
    n = days_in(period_type, start)
    s = daily_slice(value, period_type, start)
    days = [(start + timedelta(days=i), s) for i in range(n)]
    days[-1] = (days[-1][0], Decimal(value) - s * (n - 1))
    return days


def overlaps(a_type: str, a_start: date, b_type: str, b_start: date) -> bool:
    return a_start < period_end(b_type, b_start) and b_start < period_end(a_type, a_start)


def label(period_type: str, start: date) -> str:
    """How the UI and messages name a period: 'Oct 2026', 'w/c 12 Oct 2026', '15 Oct 2026'."""
    if period_type == "month":
        return start.strftime("%b %Y")
    if period_type == "week":
        return f"w/c {start.day} {start.strftime('%b %Y')}"
    return f"{start.day} {start.strftime('%b %Y')}"
