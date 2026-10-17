"""Metric thresholds: one rule per band, written `<op> <number>` (e.g. `< 95`).

Kept deliberately small so the same rule can be evaluated in three places and agree:
here for Beacon (GET /values returns `rag`), and in ClickHouse / Power BI from the
parsed rows published to ct_reporting.kv__thresholds (app/metrics/catalog.py).
Free text such as "below target" is refused at save time, because Power BI could
never evaluate it.
"""
from __future__ import annotations

import re

BANDS = ("red", "amber", "green")          # evaluation order: the first band that matches wins
OPS = ("<=", ">=", "<", ">", "=")

_RULE_RE = re.compile(r"^\s*(<=|>=|<|>|=)\s*(-?\d+(?:\.\d+)?)\s*$")


class ThresholdError(ValueError):
    """A threshold rule that is not `<op> <number>`."""


def parse_rule(text: str) -> tuple[str, float]:
    m = _RULE_RE.match(text or "")
    if not m:
        raise ThresholdError(
            f"{text!r} is not a threshold rule. Write an operator and a number, e.g. '< 95' or '>= 98'.")
    return m.group(1), float(m.group(2))


def parse_thresholds(thresholds: dict | None) -> dict[str, tuple[str, float]]:
    """Parsed rules for the bands that have one. Blank bands are skipped."""
    out: dict[str, tuple[str, float]] = {}
    for band in BANDS:
        text = (thresholds or {}).get(band) or ""
        if text.strip():
            out[band] = parse_rule(text)
    return out


def _holds(op: str, value: float, limit: float) -> bool:
    if op == "<":
        return value < limit
    if op == "<=":
        return value <= limit
    if op == ">":
        return value > limit
    if op == ">=":
        return value >= limit
    return value == limit


def thresholds_for(metric, tenant_id: int | None = None, company_code: str | None = None) -> dict | None:
    """The rules that apply to one company: its own row in `company_thresholds` if it has
    one, else the metric's `thresholds`. Without a company (a card over every company),
    the metric's own."""
    if tenant_id is not None and company_code:
        for row in getattr(metric, "company_thresholds", None) or []:
            if row.get("tenant_id") == tenant_id and row.get("company_code") == company_code:
                return {band: row.get(band, "") for band in BANDS}
    return metric.thresholds


def evaluate(value: float | None, thresholds: dict | None) -> str | None:
    """'red', 'amber' or 'green' for the first band whose rule holds, else None.

    A stored value that no longer parses yields None rather than an error: a card
    without a colour is better than a card that fails to render.
    """
    if value is None or not thresholds:
        return None
    try:
        rules = parse_thresholds(thresholds)
    except ThresholdError:
        return None
    for band in BANDS:
        if band in rules and _holds(rules[band][0], float(value), rules[band][1]):
            return band
    return None


def band_edges(thresholds: dict | None) -> list[float]:
    """The boundaries a bullet chart draws its bands at: the numbers in the red and amber
    rules, low to high. Empty when there are none or a rule no longer parses."""
    try:
        rules = parse_thresholds(thresholds)
    except ThresholdError:
        return []
    return sorted({rules[b][1] for b in ("red", "amber") if b in rules})
