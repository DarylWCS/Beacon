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

Sparkline columns (format "spark"). An Array of numbers the SQL returns is drawn as a
sparkline as it is. A column with a `series` instead has its own query, run once per
page for the keys on that page rather than once per row, or for every key before the
LIMIT:

    SELECT toString(key) AS key, toDate(bucket) AS bucket, toFloat64(value) AS value
    FROM (<series SQL, {keys:Array(String)}, {from:Date}, {to:Date} bound>) AS series

The window is `points` buckets (day / week from Monday / month) ending with the one in
progress -- today's, or a board Date's -- and a bucket with no row is 0 (assemble_series).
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
# Placeholders the engine binds in a series query.
SERIES_PLACEHOLDERS = frozenset({"keys", "from", "to"})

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
    _check_series(params, expected, columns)


def _check_series(params: list[dict], criteria_placeholders: set[str],
                  columns: list[dict] | None) -> None:
    """Sparkline columns: a known key, a series query that binds only what the engine
    supplies, and no criterion that filters on one."""
    if columns is None:
        return
    sparks = {c["k"] for c in columns if c.get("format") == "spark"}
    for p in params:
        if p.get("column") in sparks:
            raise ReportError(f"criterion {p['name']!r} cannot filter on a sparkline column")
    series = [c for c in columns if c.get("series")]
    if not series:
        return
    clash = SERIES_PLACEHOLDERS & {p["name"] for p in params}
    if clash:
        raise ReportError(f"a report with a sparkline column cannot have a criterion named "
                          f"{', '.join(sorted(clash))}: the sparkline query uses that name")
    returned = {c["k"] for c in columns if not c.get("series")}
    for c in series:
        spec = c["series"]
        if c["k"] in returned:
            raise ReportError(f"sparkline column {c['k']!r} has the name of a column the query "
                              f"returns; give it another")
        if spec["key"] not in returned:
            raise ReportError(f"sparkline column {c['label']!r} is keyed on {spec['key']!r}, which "
                              f"the query does not return")
        used = placeholders(spec["sql"])
        if "keys" not in used:
            raise ReportError(f"sparkline column {c['label']!r}: its query must filter on "
                              f"{{keys:Array(String)}}, or it reads every key")
        stray = used - SERIES_PLACEHOLDERS - criteria_placeholders
        if stray:
            raise ReportError(f"sparkline column {c['label']!r}: its query uses "
                              + ", ".join(f"{{{x}:...}}" for x in sorted(stray))
                              + "; it may use {keys}, {from}, {to} and the report's own placeholders")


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


def _placeholder_binds(p: dict, v: Any) -> dict[str, Any]:
    """The binds for a criterion the SQL uses itself, as {name:Type}."""
    if p["type"] == "date_range":
        return {f"{p['name']}_from": datetime.combine(v[0], datetime.min.time()),
                f"{p['name']}_to": datetime.combine(v[1], datetime.min.time())}
    return {p["name"]: v}


_BREACHED = "('red', 'amber')"


def rag_expr(column: str) -> str:
    return f"lower(trimBoth(toString({_q(column)})))"


def build(sql: str, params: list[dict], values: dict[str, Any], *, columns: list[dict] | None,
          sort: dict | None, limit: int, offset: int = 0,
          skip_filters: bool = False, rag_column: str | None = None, only: str | None = None,
          rag_first: bool = False, count_hidden: bool = False) -> Built:
    """The statement to run and its bind parameters. `limit` is what the caller wants
    back; one more row is fetched so it can tell whether there are more.

    An exception table: `rag_column` holds red / amber / green. `only='breached'` keeps
    the red and amber rows, `rag_first` orders red, amber, green before the sort, and
    `count_hidden` instead counts the rows that only='breached' leaves out."""
    known_cols = ({c["k"] for c in columns if not c.get("series")}
                  if columns is not None else None)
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
            binds.update(_placeholder_binds(p, v))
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

    if rag_column is not None:
        if known_cols is not None and rag_column not in known_cols:
            raise ReportError(f"the RAG column {rag_column!r} is not a column of the report")
        rag = rag_expr(rag_column)
        if count_hidden:
            where.append(f"{rag} NOT IN {_BREACHED}")
        elif only == "breached":
            where.append(f"{rag} IN {_BREACHED}")
    if count_hidden:
        text = f"SELECT count() FROM (\n{_inner(sql)}\n) AS report"
        if where:
            text += "\nWHERE " + "\n  AND ".join(where)
        return Built(sql=text, params=binds, applied=applied)
    text = f"SELECT * FROM (\n{_inner(sql)}\n) AS report"
    if where:
        text += "\nWHERE " + "\n  AND ".join(where)
    if sort:
        column = sort.get("column")
        if any(c["k"] == column and c.get("format") == "spark" for c in columns or []):
            raise ReportError("cannot sort by a sparkline column")
        if known_cols is not None and column not in known_cols:
            raise ReportError(f"cannot sort by {column!r}; the report has no such column")
        first = (f"multiIf({rag_expr(rag_column)} = 'red', 0, {rag_expr(rag_column)} = 'amber', 1, "
                 f"{rag_expr(rag_column)} = 'green', 2, 3), ") if rag_column and rag_first else ""
        text += f"\nORDER BY {first}{_q(column)} {'DESC' if sort.get('dir') == 'desc' else 'ASC'}"
    elif rag_column and rag_first:
        r = rag_expr(rag_column)
        text += f"\nORDER BY multiIf({r} = 'red', 0, {r} = 'amber', 1, {r} = 'green', 2, 3)"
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
    kept = {c["k"]: c for c in (existing or []) if not c.get("series")}
    out = []
    for name, ch_type in zip(names, types):
        if name in kept:
            out.append(kept[name])
            continue
        t = ch_type.replace("Nullable(", "").replace("LowCardinality(", "")
        if t.startswith("Array(") and t[6:].startswith(("Int", "UInt", "Float", "Decimal")):
            fmt = "spark"
        elif t.startswith("Date32") or (t.startswith("Date") and not t.startswith("DateTime")):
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
    # A sparkline column with its own query is never in the result: keep it as it was.
    out += [c for c in (existing or []) if c.get("series")]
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
    if isinstance(value, (list, tuple)):          # an Array column: a sparkline's points
        return [0.0 if v is None else float(v) for v in value]
    return str(value)


# --------------------------------------------------------------------------- sparklines

def _bucket_start(d: date, bucket: str) -> date:
    if bucket == "week":
        return d - timedelta(days=d.weekday())
    if bucket == "month":
        return d.replace(day=1)
    return d


def _bucket_next(d: date, bucket: str) -> date:
    if bucket == "week":
        return d + timedelta(days=7)
    if bucket == "month":
        return date(d.year + d.month // 12, d.month % 12 + 1, 1)
    return d + timedelta(days=1)


def series_window(bucket: str, points: int, today: date) -> tuple[date, date, list[date]]:
    """(from, to exclusive, each point's start) for `points` buckets ending with the one
    that holds `today` -- the bucket in progress is the last point."""
    last = _bucket_start(today, bucket)
    starts = [last]
    for _ in range(points - 1):
        starts.append(_bucket_start(starts[-1] - timedelta(days=1), bucket))
    starts.reverse()
    return starts[0], _bucket_next(last, bucket), starts


def build_series(spec: dict, keys: list[str], window: tuple[date, date, list[date]],
                 params: list[dict], values: dict[str, Any], *, limit: int | None = None) -> Built:
    """The statement for one sparkline column over a page's keys. Its own placeholder
    criteria come from the report's values, as in the main query."""
    binds: dict[str, Any] = {"keys": list(keys), "from": window[0], "to": window[1]}
    for p in params:
        if not p.get("column") and p["name"] in values:
            binds.update(_placeholder_binds(p, values[p["name"]]))
    used = placeholders(spec["sql"])
    text = ("SELECT toString(key) AS key, toDate(bucket) AS bucket, toFloat64(value) AS value"
            f"\nFROM (\n{_inner(spec['sql'])}\n) AS series")
    if limit is not None:
        text += f"\nLIMIT {int(limit)}"
    return Built(sql=text, params={k: v for k, v in binds.items() if k in used})


def assemble_series(rows: list[tuple], starts: list[date]) -> dict[str, list[float]]:
    """{key: one value per point, oldest first}; a point with no row is 0. Rows are
    (key, bucket, value); a bucket outside the window is ignored."""
    index = {d: i for i, d in enumerate(starts)}
    out: dict[str, list[float]] = {}
    for key, bucket, value in rows:
        b = bucket.date() if isinstance(bucket, datetime) else bucket
        i = index.get(b)
        if i is None or key is None:
            continue
        points = out.setdefault(str(key), [0.0] * len(starts))
        points[i] += 0.0 if value is None else float(value)
    return out


def series_heading(label: str, starts: list[date]) -> str:
    """A CSV heading that says which dates the space-separated points are."""
    return f"{label} ({starts[0].isoformat()} … {starts[-1].isoformat()})"
