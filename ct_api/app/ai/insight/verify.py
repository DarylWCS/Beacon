"""Checking the analyst's answer against the data.

Two rules from the spec, enforced here rather than trusted to the prompt:

* every figure is looked up in the step rows it cites; one that is not there is kept
  but marked unverified, and the card draws it dimmed (decision 6);
* the status is the one the step results support -- a red RAG or a breach flag above
  zero is red, an amber RAG amber, a met target or threshold green, and nothing to
  judge by is unknown -- whatever the model said (decision 7). The model's text can
  explain a status; it cannot choose one.
"""
from __future__ import annotations

import logging
import math
import re

log = logging.getLogger(__name__)

_NUMBER = re.compile(r"[-+−]?\d[\d,  ]*(?:\.\d+)?|[-+−]?\.\d+")
_RANK = {"unknown": 0, "green": 1, "amber": 2, "red": 3}


def parse_number(text) -> tuple[float, int] | None:
    """The first number in a figure or a cell, and the decimals it was printed with:
    '1,234' -> (1234, 0), '95.2%' -> (95.2, 1), '-0.8pp' -> (-0.8, 1)."""
    if text is None:
        return None
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        if isinstance(text, float) and not math.isfinite(text):
            return None
        s = repr(text)
    else:
        s = str(text)
    m = _NUMBER.search(s)
    if not m:
        return None
    raw = m.group(0).replace(",", "").replace(" ", "").replace(" ", "").replace("−", "-")
    try:
        value = float(raw)
    except ValueError:
        return None
    decimals = len(raw.split(".", 1)[1]) if "." in raw else 0
    return value, decimals


def _matches(figure: tuple[float, int], cell) -> bool:
    parsed = parse_number(cell)
    if parsed is None:
        return False
    value, decimals = figure
    # The cell, rounded to the figure's printed precision, is the figure.
    return round(parsed[0], decimals) == round(value, decimals) or \
        math.isclose(parsed[0], value, rel_tol=0, abs_tol=0.5 * 10 ** -decimals)


def _cells(step: dict, rows: list[int] | None):
    data = step.get("rows") or []
    picked = data if not rows else [data[i] for i in rows if 0 <= i < len(data)]
    for row in picked:
        yield from (row.values() if isinstance(row, dict) else row)


def verify_figures(answer: dict, steps: list[dict], *, card_id: str = "") -> dict:
    """Mark each figure `verified`. A finding with no verified figure is logged."""
    by_id = {s["id"]: s for s in steps}
    for finding in answer.get("findings") or []:
        cited = [(by_id.get(e.get("step")), e.get("rows"))
                 for e in finding.get("evidence") or []]
        cited = [(s, r) for s, r in cited if s is not None]
        any_ok = False
        for fig in finding.get("figures") or []:
            num = parse_number(fig.get("value"))
            ok = num is not None and any(
                _matches(num, cell) for step, rows in cited for cell in _cells(step, rows))
            fig["verified"] = bool(ok)
            any_ok = any_ok or ok
        if finding.get("figures") and not any_ok:
            log.warning("insight card %s: no figure of a finding was found in the data: %r",
                        card_id, finding.get("text", "")[:120])
    return answer


# ----------------------------------------------------------------- status

_RAG_WORDS = {"red", "amber", "green"}


def _is_breach_column(name: str) -> bool:
    n = name.lower()
    return ("breach" in n or n.endswith("_flag") or n in ("late", "at_risk", "is_late",
            "is_at_risk", "overdue", "is_overdue") or n.endswith("_late")
            or n.endswith("_at_risk") or n.endswith("_overdue"))


def _is_rag_column(name: str) -> bool:
    n = name.lower()
    return n in ("rag", "status_rag", "rag_status") or n.endswith("_rag")


def supported_status(steps: list[dict]) -> str:
    """The strongest status the results show (see the module docstring)."""
    best = "unknown"
    judged = False

    def take(s: str) -> None:
        nonlocal best
        if _RANK[s] > _RANK[best]:
            best = s

    for step in steps:
        if step.get("error"):
            continue
        columns = step.get("columns") or []
        for row in step.get("rows") or []:
            get = row.get if isinstance(row, dict) else (lambda k, r=row: r[columns.index(k)])
            for col in columns:
                value = get(col)
                if _is_rag_column(col) and str(value).lower() in _RAG_WORDS:
                    judged = True
                    take(str(value).lower())
                elif _is_breach_column(col):
                    parsed = parse_number(value)
                    if parsed is not None:
                        judged = True
                        if parsed[0] > 0:
                            take("red")
            # A metric step's target: met or missed in the direction that is good.
            if "target" in columns and "value" in columns:
                v, t = parse_number(get("value")), parse_number(get("target"))
                if v is not None and t is not None:
                    judged = True
                    good_down = str(get("good") if "good" in columns else "up") == "down"
                    met = v[0] <= t[0] if good_down else v[0] >= t[0]
                    if not met:
                        take("red")
    if best == "unknown" and judged:
        return "green"
    return best


def clamp_status(model_status: str, steps: list[dict]) -> tuple[str, str | None]:
    """(the status shown, a note when it differs from the model's)."""
    supported = supported_status(steps)
    if model_status == supported:
        return supported, None
    if supported == "unknown":
        return "unknown", "No step has a target or threshold to judge by."
    return supported, f"Set from the data ({supported}); the analyst said {model_status}."
