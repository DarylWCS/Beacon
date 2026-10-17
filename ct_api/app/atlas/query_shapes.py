"""Shape a stored-query result into the data a card renders.

A query card holds SQL plus an optional `shape` that names which result columns are the
label, the values and (for a KPI) the comparison. When the shape is missing or partial
the result is read by convention -- the first non-numeric column is the label, every
numeric column is a series -- so a model or a person can write plain

    SELECT toDate(complete_date) AS day, count() AS tasks FROM ... GROUP BY day ORDER BY day

and get a line card without describing it. The output dicts are exactly the KpiData /
LineData / BarData / DonutData / TableData shapes the UI's static cards already draw, so
a query card and a metric card render through the same components.

Pure functions, no I/O: the route and the assistant tool both call `shape_result`, and
the tests exercise it directly.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

CHART_TYPES = ("kpi", "line", "bar", "donut")
CARD_TYPES = CHART_TYPES + ("table",)

_NUMERIC = (int, float, Decimal)


class ShapeError(ValueError):
    """The result cannot be drawn as the requested card type; the message says why."""


def _is_num(v) -> bool:
    return isinstance(v, _NUMERIC) and not isinstance(v, bool)


def _num(v) -> float:
    if v is None or isinstance(v, bool):
        return 0.0
    if isinstance(v, _NUMERIC):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return 0.0


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.replace(microsecond=0).isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def _numeric_columns(columns: list[str], rows: list[dict]) -> list[str]:
    """Columns whose every non-null value is a number. Empty results decide nothing."""
    out = []
    for c in columns:
        vals = [r.get(c) for r in rows if r.get(c) is not None]
        if vals and all(_is_num(v) for v in vals):
            out.append(c)
    return out


def resolve_shape(columns: list[str], rows: list[dict], shape: dict | None,
                  card_type: str = "line") -> tuple[str | None, list[str]]:
    """Return (label_column, value_columns) from an explicit shape or by convention.

    Convention: the first non-numeric column is the label; failing that the first column
    is -- except for a kpi, where an all-numeric result is values only (`SELECT n, n_prev`).
    An empty result cannot reveal types, so it falls back to "first column is the label".
    """
    shape = shape or {}
    numeric = _numeric_columns(columns, rows)

    label = shape.get("label")
    if label and label not in columns:
        raise ShapeError(f"Shape names label column {label!r} but the query returns: {', '.join(columns)}.")
    if not label and len(columns) > 1:
        non_numeric = [c for c in columns if c not in numeric] if rows else []
        if non_numeric:
            label = non_numeric[0]
        elif card_type != "kpi" or not rows:
            label = columns[0]

    values = [c for c in (shape.get("values") or []) if c]
    missing = [c for c in values if c not in columns]
    if missing:
        raise ShapeError(f"Shape names value column(s) {', '.join(missing)} but the query returns: "
                         f"{', '.join(columns)}.")
    if not values:
        values = [c for c in numeric if c != label]
    if not values and rows == []:
        # Nothing to infer types from; assume everything after the label is a value.
        values = [c for c in columns if c != label]
    return label, values


def _labels_for(columns_meta: list[dict] | None) -> dict[str, str]:
    return {c["k"]: c.get("label") or c["k"] for c in (columns_meta or []) if c.get("k")}


def _fmt_value(x: float) -> str:
    if float(x).is_integer():
        return f"{int(x):,}"
    return f"{x:,.1f}"     # a KPI shows one decimal place, like a metric KPI


def _pct_change(cur: float, prev: float | None) -> float:
    if prev is None or prev == 0:
        return 0.0
    return round((cur - prev) / abs(prev) * 100.0, 1)


def shape_result(card_type: str, columns: list[str], rows: list[dict],
                 shape: dict | None = None, columns_meta: list[dict] | None = None) -> dict:
    """Turn (columns, rows) into the data dict for `card_type`.

    `rows` are dicts keyed by result column name with native values (numbers, dates,
    strings). `columns_meta` is the binding's TableCol list, used for headings and
    series names when present.
    """
    if card_type not in CARD_TYPES:
        raise ShapeError(f"Unknown card type {card_type!r}.")
    shape = shape or {}
    names = _labels_for(columns_meta)

    if card_type == "table":
        cols = columns_meta or [{"k": c, "label": c} for c in columns]
        return {"cols": cols,
                "rows": [{c["k"]: _text(r.get(c["k"])) for c in cols} for r in rows]}

    label, values = resolve_shape(columns, rows, shape, card_type)
    if not values:
        raise ShapeError(f"A {card_type} card needs at least one numeric column; the query returns: "
                         f"{', '.join(columns)}.")
    first = values[0]

    if card_type == "kpi":
        series = [_num(r.get(first)) for r in rows]
        if not series:
            return {"value": "–", "unit": shape.get("unit", ""), "delta": 0.0, "deltaLabel": "",
                    "spark": [], "good": shape.get("good", "up"), "foot": names.get(first, first)}
        current = series[-1]
        previous_col = shape.get("previous")
        if previous_col and previous_col not in columns:
            raise ShapeError(f"Shape names previous column {previous_col!r} but the query returns: "
                             f"{', '.join(columns)}.")
        if previous_col:
            previous = _num(rows[-1].get(previous_col))
            delta_label = f"vs {names.get(previous_col, previous_col)}"
        elif len(series) > 1:
            previous = series[-2]
            delta_label = "vs previous"
        else:
            previous, delta_label = None, ""
        return {
            "value": _fmt_value(current),
            "unit": shape.get("unit", ""),
            "delta": _pct_change(current, previous),
            "deltaLabel": shape.get("delta_label") or delta_label,
            "spark": series if len(series) > 1 else [],
            "good": shape.get("good", "up"),
            "foot": shape.get("foot") or names.get(first, first),
        }

    labels = [_text(r.get(label)) if label else str(i + 1) for i, r in enumerate(rows)]

    if card_type == "line":
        out: dict = {
            "labels": labels,
            "series": [{"name": names.get(c, c), "values": [_num(r.get(c)) for r in rows],
                        **({"accent": True} if i == 0 else {})}
                       for i, c in enumerate(values)],
        }
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        return out

    if card_type == "bar":
        out = {"labels": labels, "values": [_num(r.get(first)) for r in rows]}
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        return out

    # donut
    return {"segments": [{"name": labels[i], "value": _num(r.get(first))} for i, r in enumerate(rows)]}
