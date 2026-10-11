"""Reports: a stored SELECT plus typed selection criteria, shown on a Beacon table card.

Pure: no database, no ClickHouse. service.py does the I/O.

A report runs as

    SELECT * FROM (
    <the report's SQL, with {name:Type} placeholders bound>
    ) AS report
    WHERE <one predicate per criterion that names an output column>
    ORDER BY `<column>` <dir>
    LIMIT <limit + 1> OFFSET <offset>

and the whole statement goes through app/ai/sql_guard.validate_sql before it runs as
the read-only `ct_ai` user, exactly like every other query a card makes. Every value is
a ClickHouse bind parameter; the only text interpolated is a column name checked
against the report's own output columns, and integers.

Two kinds of criterion (ReportParam):
  * with `column`: filters the output, so the SQL author writes nothing. Right for
    row-level reports and for the grouping columns of an aggregate.
  * without: the SQL uses the value itself, {name:Type} (date range: {name_from:...}
    and {name_to:...}). Needed when the filter must apply before a GROUP BY.

Dates are tenant-local wall-clock, which is what the ct_reporting views hold.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

_PLACEHOLDER_RE = re.compile(r"\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*[^{}]+\}")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# Bind names the engine makes for column filters; a report's own placeholders may not use it.
_FILTER_PREFIX = "fc_"

DATE_PRESETS = ("today", "yesterday", "last_7_days", "last_30_days", "this_week",
                "last_week", "this_month", "last_month")


class ReportError(ValueError):
    """A definition that cannot run, or criteria it cannot accept. Message is for people."""


@dataclass
class Built:
    sql: str
    params: dict[str, Any]
    applied: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- dates

def _month_start(d: date, back: int = 0) -> date:
    y, m = d.year, d.month - back
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def resolve_date_range(value: Any, today: date) -> tuple[date, date]:
    """A preset or {"from", "to"} (both inclusive dates) -> [from, to) as dates."""
    if isinstance(value, str):
        if value == "today":
            return today, today + timedelta(days=1)
        if value == "yesterday":
            return today - timedelta(days=1), today
        if value == "last_7_days":
            return today - timedelta(days=6), today + timedelta(days=1)
        if value == "last_30_days":
            return today - timedelta(days=29), today + timedelta(days=1)
        if value == "this_week":
            start = today - timedelta(days=today.weekday())
            return start, today + timedelta(days=1)
        if value == "last_week":
            start = today - timedelta(days=today.weekday() + 7)
            return start, start + timedelta(days=7)
        if value == "this_month":
            return _month_start(today), today + timedelta(days=1)
        if value == "last_month":
            return _month_start(today, 1), _month_start(today)
        raise ReportError(f"unknown date range {value!r}; use one of {', '.join(DATE_PRESETS)} "
                          f"or from/to dates")
    if isinstance(value, dict) and value.get("from") and value.get("to"):
        start, end = _as_date(value["from"]), _as_date(value["to"])
        if end < start:
            raise ReportError("the date range ends before it starts")
        return start, end + timedelta(days=1)
    raise ReportError("a date range needs a preset or both a from and a to date")


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ReportError(f"{value!r} is not a date (YYYY-MM-DD)") from None


def describe_range(start: date, end: date) -> str:
    last = end - timedelta(days=1)
    return start.isoformat() if last == start else f"{start.isoformat()} to {last.isoformat()}"


# --------------------------------------------------------------------------- definition

def placeholders(sql: str) -> set[str]:
    return {m.group(1) for m in _PLACEHOLDER_RE.finditer(sql)}


def _expected_placeholders(p: dict) -> set[str]:
    if p.get("column"):
        return set()
    if p["type"] == "date_range":
        return {f"{p['name']}_from", f"{p['name']}_to"}
    return {p["name"]}


def check_definition(sql: str, params: list[dict], columns: list[dict] | None = None) -> None:
    """Raise ReportError for a definition that could never run. `columns` (the output
    columns, once known) lets column criteria and the sort be checked too."""
    names = [p["name"] for p in params]
    if len(set(names)) != len(names):
        raise ReportError("two criteria have the same name")
    used = placeholders(sql)
    expected: set[str] = set()
    for p in params:
        if p["name"].startswith(_FILTER_PREFIX):
            raise ReportError(f"criterion names may not start with {_FILTER_PREFIX!r}")
        exp = _expected_placeholders(p)
        missing = exp - used
        if missing:
            raise ReportError(
                f"criterion {p['name']!r} has no column, so the SQL must use "
                + " and ".join(f"{{{m}:...}}" for m in sorted(missing))
                + " (or give it a column to filter on)")
        if exp and not p.get("required") and p.get("default") in (None, ""):
            raise ReportError(f"criterion {p['name']!r} is used inside the SQL, so it needs a "
                              f"default or must be required")
        if p.get("column"):
            if not _IDENT_RE.match(p["column"]):
                raise ReportError(f"{p['column']!r} is not a column name")
            if columns is not None and p["column"] not in {c["k"] for c in columns}:
                raise ReportError(f"criterion {p['name']!r} filters on {p['column']!r}, which the "
                                  f"query does not return")
        if p["type"] == "select" and p.get("options") and p.get("options_sql"):
            raise ReportError(f"criterion {p['name']!r}: give fixed options or an options query, "
                              f"not both")
        expected |= exp
    stray = used - expected
    if stray:
        raise ReportError("the SQL uses " + ", ".join(f"{{{s}:...}}" for s in sorted(stray))
                          + " but no criterion provides it")


# --------------------------------------------------------------------------- values

def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or v == {}


def resolve_values(params: list[dict], supplied: dict[str, Any], today: date,
                   *, for_describe: bool = False) -> dict[str, Any]:
    """{criterion: value} after defaults, typing and required checks. A criterion left
    empty and optional is absent. `for_describe` fills required gaps with a stand-in so
    the column list can be learned before anyone has chosen values."""
    unknown = set(supplied) - {p["name"] for p in params}
    if unknown:
        raise ReportError(f"unknown criteria: {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {}
    for p in params:
        name, kind = p["name"], p["type"]
        value = supplied[name] if name in supplied else p.get("default")
        if _empty(value):
            if p.get("required") or not p.get("column"):
                if not for_describe:
                    raise ReportError(f"{p['label']} is required")
                value = {"date": today.isoformat(), "date_range": "today",
                         "number": 0}.get(kind, "")
            else:
                continue
        if kind == "number":
            try:
                num = float(value)
            except (TypeError, ValueError):
                raise ReportError(f"{p['label']}: {value!r} is not a number") from None
            out[name] = int(num) if num.is_integer() else num
        elif kind == "date":
            out[name] = _as_date(value)
        elif kind == "date_range":
            out[name] = resolve_date_range(value, today)
        else:
            out[name] = str(value).strip()
    return out


# --------------------------------------------------------------------------- SQL

def _q(column: str) -> str:
    if not _IDENT_RE.match(column):
        raise ReportError(f"{column!r} is not a column name")
    return f"`{column}`"


def _inner(sql: str) -> str:
    text = sql.strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    return text


def build(sql: str, params: list[dict], values: dict[str, Any], *, columns: list[dict] | None,
          sort: dict | None, limit: int, offset: int = 0,
          skip_filters: bool = False) -> Built:
    """The statement to run and its bind parameters. `limit` is what the caller wants
    back; one more row is fetched so it can tell whether there are more."""
    known_cols = {c["k"] for c in columns} if columns is not None else None
    binds: dict[str, Any] = {}
    where: list[str] = []
    applied: dict[str, Any] = {}
    for p in params:
        name = p["name"]
        if name not in values:
            continue
        v = values[name]
        col = p.get("column")
        shown = describe_range(*v) if p["type"] == "date_range" else (
            v.isoformat() if isinstance(v, date) else v)
        applied[name] = shown
        if not col:
            if p["type"] == "date_range":
                binds[f"{name}_from"] = datetime.combine(v[0], datetime.min.time())
                binds[f"{name}_to"] = datetime.combine(v[1], datetime.min.time())
            else:
                binds[name] = v
            continue
        if skip_filters:
            continue
        if known_cols is not None and col not in known_cols:
            raise ReportError(f"{p['label']} filters on {col!r}, which the query no longer returns")
        b = f"{_FILTER_PREFIX}{name}"
        if p["type"] == "date_range":
            where.append(f"{_q(col)} >= {{{b}_from:DateTime}} AND {_q(col)} < {{{b}_to:DateTime}}")
            binds[f"{b}_from"] = datetime.combine(v[0], datetime.min.time())
            binds[f"{b}_to"] = datetime.combine(v[1], datetime.min.time())
        elif p["type"] == "date":
            where.append(f"toDate({_q(col)}) = {{{b}:Date}}")
            binds[b] = v
        elif p["type"] == "number":
            where.append(f"{_q(col)} = {{{b}:Float64}}")
            binds[b] = v
        elif p["type"] == "select":
            where.append(f"toString({_q(col)}) = {{{b}:String}}")
            binds[b] = v
        else:                                   # text: contains, any case
            where.append(f"positionCaseInsensitiveUTF8(toString({_q(col)}), {{{b}:String}}) > 0")
            binds[b] = v

    text = f"SELECT * FROM (\n{_inner(sql)}\n) AS report"
    if where:
        text += "\nWHERE " + "\n  AND ".join(where)
    if sort:
        column = sort.get("column")
        if known_cols is not None and column not in known_cols:
            raise ReportError(f"cannot sort by {column!r}; the report has no such column")
        text += f"\nORDER BY {_q(column)} {'DESC' if sort.get('dir') == 'desc' else 'ASC'}"
    text += f"\nLIMIT {int(limit) + 1} OFFSET {int(offset)}"
    return Built(sql=text, params=binds, applied=applied)


def build_options(sql: str, params: list[dict], values: dict[str, Any], column: str,
                  limit: int = 500) -> Built:
    """Distinct values of one output column, for a select criterion with no list."""
    base = build(sql, params, values, columns=None, sort=None, limit=0, skip_filters=True)
    text = (f"SELECT DISTINCT toString({_q(column)}) AS v FROM (\n{_inner(sql)}\n) AS report"
            f"\nWHERE {_q(column)} IS NOT NULL ORDER BY v LIMIT {int(limit)}")
    return Built(sql=text, params=base.params)


# --------------------------------------------------------------------------- results

def infer_columns(names: tuple[str, ...], types: tuple[str, ...],
                  existing: list[dict] | None = None) -> list[dict]:
    """Columns from a result's names and ClickHouse types, keeping any label, format and
    alignment someone already chose for a column that is still there."""
    kept = {c["k"]: c for c in (existing or [])}
    out = []
    for name, ch_type in zip(names, types):
        if name in kept:
            out.append(kept[name])
            continue
        t = ch_type.replace("Nullable(", "").replace("LowCardinality(", "")
        if t.startswith("Date32") or (t.startswith("Date") and not t.startswith("DateTime")):
            fmt = "date"
        elif t.startswith("DateTime"):
            fmt = "datetime"
        elif t.startswith(("Int", "UInt")):
            fmt = "integer"
        elif t.startswith(("Float", "Decimal")):
            fmt = "decimal"
        else:
            fmt = "text"
        label = name.replace("_", " ").strip().capitalize()
        out.append({"k": name, "label": label, "format": fmt,
                    "align": "right" if fmt in ("integer", "decimal", "percent") else "left"})
    return out


def cell(value: Any) -> Any:
    """A JSON-safe cell: dates as ISO text, decimals as numbers."""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return str(value)
