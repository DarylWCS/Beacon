"""Beacon board variables (Date, Facility, ...) as values for a query card's SQL.

A query card reads them as {name:Type} placeholders. The card route binds the values
the viewer has on screen; the assistant binds the board's saved ones when it tests a
query, so a query written for the board runs the same way in both places.
"""
from __future__ import annotations

from datetime import date, datetime, time

from app.reports.engine import placeholders

DATE_VARIABLE = "date"
# Placeholders a query card's SQL may use for the board's Date.
DATE_PLACEHOLDERS = (DATE_VARIABLE, "as_of")
# {tenant:UInt16}: the reader's tenant, never a board variable. An AI question card's SQL
# steps must filter on it (ClickHouse row policies do not apply to ct_ai).
TENANT_PLACEHOLDER = "tenant"
# {now:DateTime}: tenant-local wall clock -- or the end of the board's Date when the board
# looks at a past day, so "late by now" reads the same for a replayed day.
NOW_PLACEHOLDER = "now"


def as_of_now(as_of: date | None, now: datetime | None, today: date) -> datetime:
    end_of_day = datetime.combine(as_of or today, time(23, 59, 59))
    if now is None:
        return end_of_day
    return min(now.replace(tzinfo=None), end_of_day) if as_of else now.replace(tzinfo=None)


def board_query_params(sql: str, as_of: date | None, variables: dict[str, str], today: date,
                       tenant: int | None = None, now: datetime | None = None) -> dict:
    """Bind values for a query card's {name:Type} placeholders from its board: `date` /
    `as_of` take the board's Date (today when it is not set), `tenant` the reader's
    tenant (0, which matches nothing, when it is not known), any other name the board
    variable of that name, '' when it has no value -- so a query reads "every value"
    with `({facility:String} = '' OR facility = {facility:String})`."""
    out: dict = {}
    for name in placeholders(sql):
        if name in DATE_PLACEHOLDERS:
            out[name] = min(as_of, today) if as_of else today
        elif name == TENANT_PLACEHOLDER:
            out[name] = tenant if tenant is not None else 0
        elif name == NOW_PLACEHOLDER:
            out[name] = as_of_now(as_of, now, today)
        else:
            out[name] = variables.get(name, "")
    return out


def saved_values(variables: list | None) -> tuple[date | None, dict[str, str]]:
    """(the Date, the other set values) of a board's stored variables."""
    as_of, values = None, {}
    for v in variables or []:
        value = (v.get("value") or "").strip()
        if not value:
            continue
        if v.get("key") == DATE_VARIABLE:
            try:
                as_of = date.fromisoformat(value)
            except ValueError:
                continue
        else:
            values[v["key"]] = value
    return as_of, values
