"""Power BI (DAX) measures generated from the same definitions Beacon uses.

One base measure per measure, read from its kv_<id> table the way /values re-aggregates
it (plan Task 16), and one measure per metric, translated from the formula.py syntax
tree, so Power BI and Beacon apply the same arithmetic. Optional last-year measures,
a status measure per metric that reads kv__thresholds (so a threshold change needs no
re-paste), and one "Data As Of" measure over kv__status.

Paste the file into a model, or load it with Tabular Editor. Relate kv_*[bucket_date]
to dv_calendar[calendar_date] and kv_*[warehouse_key] to dv_warehouse[warehouse_key].
"""
from __future__ import annotations

import ast
import re
from datetime import datetime, timezone

from app.metrics.formula import FormulaError, _parse, referenced_accumulator_ids
from app.models.accumulator import Accumulator
from app.models.metric import Metric


class DaxError(ValueError):
    pass


def dax_name(display_name: str) -> str:
    return re.sub(r"\s+", " ", display_name.replace("[", "").replace("]", "")).strip()


def _str(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def _num(v: float | int) -> str:
    return repr(int(v)) if float(v).is_integer() else repr(float(v))


def base_expression(acc: Accumulator) -> str:
    t = f"kv_{acc.id}"
    exprs = {
        "COUNT": f"SUM ( {t}[n] )",
        "SUM": f"SUM ( {t}[total] )",
        "AVG": f"DIVIDE ( SUM ( {t}[total] ), SUM ( {t}[n] ) )",
        "MIN": f"MIN ( {t}[lo] )",
        "MAX": f"MAX ( {t}[hi] )",
        "DISTINCT": f"DISTINCTCOUNT ( {t}[distinct_key] )",
        "LAST": f"VAR t = MAX ( {t}[last_at] ) RETURN CALCULATE ( MAX ( {t}[last_value] ), {t}[last_at] = t )",
    }
    if acc.type not in exprs:
        raise DaxError(f"no DAX form for measure type {acc.type}")
    expr = exprs[acc.type]
    if acc.is_snapshot:
        # Stock-type sources: the latest date in the filter context, never a sum across dates.
        expr = f"VAR d = MAX ( {t}[bucket_date] ) RETURN CALCULATE ( {expr}, {t}[bucket_date] = d )"
    return expr


_CMP = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "=", ast.NotEq: "<>"}


def translate(formula: str, names: dict[str, str]) -> str:
    """formula.py syntax -> DAX. `names` maps measure id -> DAX measure name."""
    try:
        tree = _parse(formula)
    except FormulaError as e:
        raise DaxError(str(e)) from e

    def go(node) -> str:
        if isinstance(node, ast.Expression):
            return go(node.body)
        if isinstance(node, ast.Constant):
            return _num(node.value)
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise DaxError(f"measure {node.id!r} is not exported")
            return f"[{names[node.id]}]"
        if isinstance(node, ast.UnaryOp):
            inner = go(node.operand)
            if isinstance(node.op, ast.USub):
                return f"- ( {inner} )"
            if isinstance(node.op, ast.Not):
                return f"NOT ( {inner} )"
            return inner
        if isinstance(node, ast.BinOp):
            a, b = go(node.left), go(node.right)
            if isinstance(node.op, ast.Div):
                return f"DIVIDE ( {a}, {b} )"
            op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*"}[type(node.op)]
            return f"( {a} {op} {b} )"
        if isinstance(node, ast.Compare):
            parts, left = [], go(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = go(comp)
                parts.append(f"{left} {_CMP[type(op)]} {right}")
                left = right
            return parts[0] if len(parts) == 1 else "( " + " && ".join(parts) + " )"
        if isinstance(node, ast.BoolOp):
            joiner = " && " if isinstance(node.op, ast.And) else " || "
            return "( " + joiner.join(go(v) for v in node.values) + " )"
        if isinstance(node, ast.Call):
            fn = node.func.id.upper()
            args = [go(a) for a in node.args]
            if fn == "IF":
                return f"IF ( {args[0]}, {args[1]}, {args[2]} )"
            if fn == "ABS":
                return f"ABS ( {args[0]} )"
            if fn == "CLAMP":
                return f"MIN ( MAX ( {args[0]}, {args[1]} ), {args[2]} )"
            if fn in ("MIN", "MAX"):
                if len(args) == 1:
                    return args[0]
                out = args[0]
                for a in args[1:]:                       # DAX MIN/MAX take two arguments
                    out = f"{fn} ( {out}, {a} )"
                return out
        raise DaxError(f"no DAX form for {type(node).__name__}")

    return go(tree)


def _status_measure(name: str, metric_id: str) -> str:
    """Colour from kv__thresholds, so a threshold change in the Config UI reaches Power BI
    without a new paste. When one company is in context (dv_warehouse), its own row if it
    has one, else the metric's row (tenant_id 0, company_code ""). Uses the all-warehouse
    rows (warehouse_key = ""); per-warehouse, dated targets arrive with the targets spec."""
    mid = _str(metric_id)

    def look(col: str) -> str:
        return (f"LOOKUPVALUE ( kv__thresholds[{col}], kv__thresholds[metric_id], {mid}, "
                f"kv__thresholds[tenant_id], tt, kv__thresholds[company_code], cc, "
                f"kv__thresholds[warehouse_key], \"\" )")

    def holds(band: str) -> str:
        op, val = f"{band[0]}o", f"{band[0]}v"
        return (f"SWITCH ( {op}, \"<\", v < {val}, \"<=\", v <= {val}, \">\", v > {val}, "
                f"\">=\", v >= {val}, \"=\", v = {val}, FALSE () )")

    own = (f"NOT ISBLANK ( LOOKUPVALUE ( kv__thresholds[metric_id], kv__thresholds[metric_id], {mid}, "
           f"kv__thresholds[tenant_id], t, kv__thresholds[company_code], co, "
           f"kv__thresholds[warehouse_key], \"\" ) )")
    lines = [f"{name} Status =", f"VAR v = [{name}]",
             "VAR t = SELECTEDVALUE ( dv_warehouse[tenant_id], 0 )",
             "VAR co = SELECTEDVALUE ( dv_warehouse[company_code], \"\" )",
             f"VAR own = {own}",
             "VAR tt = IF ( own, t, 0 )",
             "VAR cc = IF ( own, co, \"\" )"]
    for band in ("red", "amber", "green"):
        lines += [f"VAR {band[0]}o = {look(band + '_op')}", f"VAR {band[0]}v = {look(band + '_value')}"]
    lines.append("RETURN IF ( ISBLANK ( v ), BLANK (), "
                 f"IF ( {holds('red')}, \"red\", IF ( {holds('amber')}, \"amber\", "
                 f"IF ( {holds('green')}, \"green\", BLANK () ) ) ) )")
    return "\n".join(lines)


def export_dax(metrics: list[Metric], measures: list[Accumulator], tz: str,
               now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    exported = [a for a in measures if a.built_mode in ("view", "preagg")]
    skipped_measures = sorted(a.id for a in measures if a not in exported)
    metric_names = {dax_name(m.display_name).lower() for m in metrics}

    names: dict[str, str] = {}
    taken: set[str] = set()
    for a in sorted(exported, key=lambda x: x.id):
        n = dax_name(a.display_name)
        if n.lower() in metric_names:
            n = f"{n} (base)"
        if n.lower() in taken:
            n = f"{n} ({a.id})"
        names[a.id] = n
        taken.add(n.lower())

    out = [
        f"// Control Tower metric definitions — generated {now.strftime('%Y-%m-%dT%H:%MZ')} from ct-api",
        f"// Buckets are warehouse-local wall-clock ({tz}). Relate kv_*[bucket_date] to dv_calendar[calendar_date]",
        "// and kv_*[warehouse_key] to dv_warehouse[warehouse_key]. Freshness: kv__status. Thresholds: kv__thresholds.",
        "// Paste into a Power BI model, or load with Tabular Editor.",
        "",
        "Data As Of = MIN ( kv__status[last_success_time] )",
        "",
    ]
    from app.metrics.builder import effective_refresh_minutes
    for a in sorted(exported, key=lambda x: x.id):
        mode = ("pre-aggregated, every " f"{effective_refresh_minutes(a)} min" if a.built_mode == "preagg"
                else "live view")
        meta = [f"kv_{a.id}", names[a.id], f"v{a.definition_version or 1}"]
        if a.owner:
            meta.append(f"owner {a.owner}")
        if a.standard_ref:
            meta.append(a.standard_ref)
        meta.append(mode)
        out += [f"// ---- {' · '.join(meta)}", f"{names[a.id]} = {base_expression(a)}", ""]

    skipped_metrics = []
    for m in sorted(metrics, key=lambda x: x.id):
        try:
            if not referenced_accumulator_ids(m.formula) <= names.keys():
                raise DaxError("a measure it uses is not exported")
            body = translate(m.formula, names)
        except (DaxError, FormulaError) as e:
            skipped_metrics.append(f"{m.id} ({e})")
            continue
        name = dax_name(m.display_name)
        meta = [f"Metric {m.id}", f"v{m.definition_version or 1}"]
        if m.owner:
            meta.append(f"owner {m.owner}")
        if m.standard_ref:
            meta.append(m.standard_ref)
        out += [f"// ---- {' · '.join(meta)}", f"{name} = {body}"]
        if m.compare_last_year:
            out += [f"{name} LY = CALCULATE ( [{name}], SAMEPERIODLASTYEAR ( dv_calendar[calendar_date] ) )",
                    f"{name} YoY % = DIVIDE ( [{name}] - [{name} LY], [{name} LY] )"]
        if m.thresholds and any((m.thresholds or {}).get(b) for b in ("red", "amber", "green")):
            out.append(_status_measure(name, m.id))
        out.append("")

    if skipped_measures or skipped_metrics:
        out.append("// ---- Not exported")
        out += [f"// measure {i}: no live view" for i in skipped_measures]
        out += [f"// metric {s}" for s in skipped_metrics]
    return "\n".join(out).rstrip() + "\n"
