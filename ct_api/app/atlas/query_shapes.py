"""Shape a stored-query result into the data a card renders.

A query card holds SQL plus an optional `shape` that names which result columns are the
label, the values and (for a KPI) the comparison. When the shape is missing or partial
the result is read by convention -- the first non-numeric column is the label, every
numeric column is a series -- so a model or a person can write plain

    SELECT toDate(complete_date) AS day, count() AS tasks FROM ... GROUP BY day ORDER BY day

and get a line card without describing it. The output dicts are exactly the KpiData /
LineData / BarData / DonutData / TableData shapes the UI's static cards already draw, so
a query card and a metric card render through the same components.

Targets (chart-types plan): `shape.target` names a column holding the target per row,
`shape.target_value` is a fixed one. A KPI shows the variance to it, a line draws the
target column as a `role: "target"` series, a bar draws a target line, and a bullet
draws a tick per row.

Pure functions, no I/O: the route and the assistant tool both call `shape_result`, and
the tests exercise it directly.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

CHART_TYPES = ("kpi", "line", "bar", "donut", "bullet", "heatmap", "stacked_bar", "waterfall")
# Offered to people and the assistant; donut still renders for cards that have it.
OFFERED_CHART_TYPES = ("kpi", "line", "bar", "bullet", "heatmap", "stacked_bar", "waterfall")
# A stacked bar draws this many named segments; later columns fold into "Other" (plan C13).
STACK_TOP = 5
RAG_ORDER = {"red": 0, "amber": 1, "green": 2}
BREACHED = ("red", "amber")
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


def _target_column(shape: dict, columns: list[str]) -> str | None:
    col = shape.get("target")
    if col and col not in columns:
        raise ShapeError(f"Shape names target column {col!r} but the query returns: {', '.join(columns)}.")
    return col


def _row_target(shape: dict, col: str | None, row: dict | None) -> float | None:
    if col and row is not None and row.get(col) is not None:
        return _num(row.get(col))
    v = shape.get("target_value")
    return None if v is None else float(v)


def _variance(value: float, target: float | None) -> dict:
    if target is None:
        return {}
    pct = None if target == 0 else round((value - target) / abs(target) * 100, 1)
    return {"target": target, "variance": value - target, "variancePct": pct}


def _spark(v) -> list[float]:
    """A spark column's cell: the array the query returned, as numbers (oldest first)."""
    if isinstance(v, (list, tuple)):
        return [_num(x) for x in v]
    return []


def _rag_of(v) -> str | None:
    t = _text(v).strip().lower()
    return t if t in RAG_ORDER else None


def _table(columns: list[str], rows: list[dict], shape: dict, columns_meta: list[dict] | None,
           only: str | None) -> dict:
    """A table; with shape.rag an exception table: that column drawn as a RAG dot, red
    first, and with only='breached' just the red and amber rows (the rest counted)."""
    cols = [dict(c) for c in (columns_meta or [{"k": c, "label": c} for c in columns])]
    rag = shape.get("rag")
    if rag and rag not in columns:
        raise ShapeError(f"Shape names rag column {rag!r} but the query returns: {', '.join(columns)}.")
    out: dict = {}
    if rag:
        for c in cols:
            if c["k"] == rag:
                c["type"] = "rag"
        rows = sorted(rows, key=lambda r: RAG_ORDER.get(_rag_of(r.get(rag)) or "", 3))
        out["only"] = only or "all"
        if only == "breached":
            shown = [r for r in rows if _rag_of(r.get(rag)) in BREACHED]
            out["hiddenCount"] = len(rows) - len(shown)
            rows = shown
    out.update(cols=cols, rows=[{c["k"]: _spark(r.get(c["k"])) if c.get("type") == "spark" else _text(r.get(c["k"]))
                                 for c in cols} for r in rows])
    return out


def shape_result(card_type: str, columns: list[str], rows: list[dict],
                 shape: dict | None = None, columns_meta: list[dict] | None = None,
                 only: str | None = None) -> dict:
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
        return _table(columns, rows, shape, columns_meta, only)

    if card_type == "heatmap":
        return _heatmap(columns, rows, shape)

    target_col = _target_column(shape, columns)
    label, values = resolve_shape(columns, rows, shape, card_type)
    # The target column is drawn as the target, not as one more series.
    if target_col and not shape.get("values"):
        values = [c for c in values if c != target_col]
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
        out = {
            "value": _fmt_value(current),
            "unit": shape.get("unit", ""),
            "delta": _pct_change(current, previous),
            "deltaLabel": shape.get("delta_label") or delta_label,
            "spark": series if len(series) > 1 else [],
            "good": shape.get("good", "up"),
            "foot": shape.get("foot") or names.get(first, first),
        }
        target = _row_target(shape, target_col, rows[-1])
        if target is not None:
            out.update(_variance(current, target))
            out["target"] = target
            out["targetLabel"] = names.get(target_col, "Target") if target_col else "Target"
            if target_col and len(rows) > 1:
                out["targetSpark"] = [_num(r.get(target_col)) for r in rows]
        if shape.get("variant") == "value":
            # The progress card (KPI value card spec): no sparkline; colour from the
            # query's own RAG column when it has one, as an exception table's.
            out.update(variant="value", show=shape.get("show") or "percent", spark=[], raw=current)
            rag_col = shape.get("rag")
            rag = str(rows[-1].get(rag_col) or "").lower() if rag_col else ""
            out["rag"] = rag if rag in ("red", "amber", "green") else None
        return out

    labels = [_text(r.get(label)) if label else str(i + 1) for i, r in enumerate(rows)]

    if card_type == "line":
        out: dict = {
            "labels": labels,
            "series": [{"name": names.get(c, c), "values": [_num(r.get(c)) for r in rows],
                        **({"accent": True} if i == 0 else {})}
                       for i, c in enumerate(values)],
        }
        if target_col:
            out["series"].append({"name": names.get(target_col, "Target"), "role": "target", "dashed": True,
                                  "values": [_num(r.get(target_col)) for r in rows]})
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        return out

    if card_type == "bar":
        out = {"labels": labels, "values": [_num(r.get(first)) for r in rows]}
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        for k in ("horizontal", "sort"):
            if shape.get(k) is not None:
                out[k] = shape[k]
        if shape.get("target_value") is not None:
            out["target"] = float(shape["target_value"])
        return out

    if card_type == "waterfall":
        # Each row a step; the rows named in shape.total_rows (default: the last) are totals
        # drawn from zero, the others deltas floating from the running total.
        totals = set(shape.get("total_rows") or ([labels[-1]] if labels else []))
        missing = totals - set(labels)
        if shape.get("total_rows") and missing:
            raise ShapeError(f"total_rows names {', '.join(sorted(missing))}, which the query does not return.")
        out = {"unit": shape.get("unit", ""),
               "steps": [{"name": labels[i], "value": _num(r.get(first)),
                          "kind": "total" if labels[i] in totals else "delta"} for i, r in enumerate(rows)]}
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        return out

    if card_type == "stacked_bar":
        named, rest = values[:STACK_TOP], values[STACK_TOP:]
        series = [{"name": names.get(c, c), "values": [_num(r.get(c)) for r in rows]} for c in named]
        if rest:
            series.append({"name": "Other", "other": True,
                           "values": [sum(_num(r.get(c)) for c in rest) for r in rows]})
        out = {"labels": labels, "series": series, "unit": shape.get("unit", "")}
        if shape.get("horizontal"):
            out["horizontal"] = True
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        return out

    if card_type == "bullet":
        bands = sorted(float(b) for b in (shape.get("bands") or []))[:2]
        out = {"unit": shape.get("unit", ""), "lowerIsBetter": shape.get("good") == "down",
               "rows": [{"label": labels[i], "value": _num(r.get(first)),
                         "target": _row_target(shape, target_col, r),
                         **({"bands": bands} if bands else {})}
                        for i, r in enumerate(rows)]}
        if shape.get("yfmt"):
            out["yfmt"] = shape["yfmt"]
        return out

    # donut
    return {"segments": [{"name": labels[i], "value": _num(r.get(first))} for i, r in enumerate(rows)]}


def _heatmap(columns: list[str], rows: list[dict], shape: dict) -> dict:
    """shape.label is the row axis, shape.column the column axis, the first other numeric
    column the value. Axes are in order of first appearance: the SQL's ORDER BY decides.
    A missing (row, column) pair is null, drawn hatched."""
    row_col, col_col = shape.get("label"), shape.get("column")
    if not row_col or not col_col:
        raise ShapeError("A heatmap needs shape.label (rows) and shape.column (columns).")
    for c in (row_col, col_col):
        if c not in columns:
            raise ShapeError(f"Shape names column {c!r} but the query returns: {', '.join(columns)}.")
    values = [c for c in (shape.get("values") or _numeric_columns(columns, rows)) if c not in (row_col, col_col)]
    if not values and rows:
        raise ShapeError(f"A heatmap needs a numeric value column; the query returns: {', '.join(columns)}.")
    ys: list[str] = []
    xs: list[str] = []
    cells: dict[tuple[str, str], float] = {}
    for r in rows:
        y, x = _text(r.get(row_col)), _text(r.get(col_col))
        if y not in ys:
            ys.append(y)
        if x not in xs:
            xs.append(x)
        if values and r.get(values[0]) is not None:
            cells[(y, x)] = _num(r.get(values[0]))
    out = {"rows": ys, "cols": xs, "values": [[cells.get((y, x)) for x in xs] for y in ys],
           "unit": shape.get("unit", ""), "lowerIsBetter": shape.get("good") == "down"}
    if shape.get("target_value") is not None:
        out["target"] = float(shape["target_value"])
    if shape.get("yfmt"):
        out["yfmt"] = shape["yfmt"]
    return out
