"""Which ct_reporting views are materialised into ct_metric.src_<view>, and for whom.

Spec: docs/superpowers/specs/2026-12-09-shared-measure-source-tables-design.md

A pre-aggregated measure refreshes by re-running its whole SELECT against its source
view, join and all. Where several measures read one view, that join is computed once per
measure per cycle from the same rows. A shared source table computes it once and lets the
measures aggregate over the result.

Nothing here reaches ClickHouse. This module decides *which* views qualify and *at what
cadence*; app/metrics/ddl.py turns that into SQL and app/metrics/builder.py runs it.

Two rules matter, and the second is the one the measurements added:

  * A view needs at least two pre-aggregated consumers, or there is nothing to share.
  * The source must be rebuilt at the *finest* cadence of any consumer, or some measure
    becomes staler than it is today. So a view read by six cheap measures every two
    minutes costs far more to materialise than to re-read, however shared it is.
    `pays_off` is that arithmetic.

Rollout gate. The spec has the source set derived from the measures alone, and it is
derived that way here. What is *switched on* is held back by the app setting
`measure_source_views` until each view has been timed on the server:

    unset / empty    nothing is materialised (Phase 1: no behaviour change)
    dv_a,dv_b        exactly these views, and only if they are eligible
    auto             every view the rule admits (Phase 4)

The gate decides how much of the design is live. It never makes a view eligible that the
rules above reject, and it never changes a measure's cadence or its consumers.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.metrics import ddl

# The app setting that gates the rollout (app/models/app_setting.py keeps the well-known
# keys for settings the UI designates; this one is set by hand per phase).
SOURCE_VIEWS_KEY = "measure_source_views"
AUTO = "auto"

MIN_CONSUMERS = 2
# How much cheaper the materialised cycle has to be before it is worth the extra table.
# 30% absorbs the run-to-run variance in refresh durations (spec R5: the same four
# measures measured 474 and 696 MV-seconds/hour an hour apart).
MARGIN = 0.30


@dataclass(frozen=True)
class Consumer:
    """One pre-aggregated measure that reads `view`."""
    view: str
    measure_id: str
    refresh_minutes: int
    time_column: str


@dataclass(frozen=True)
class SourcePlan:
    """One view to materialise, and the measures that will read the result."""
    view: str
    cadence_minutes: int
    time_column: str | None          # shared by every consumer, else None
    consumers: tuple[str, ...]

    @property
    def table(self) -> str:
        return ddl.source_table_name(self.view)

    @property
    def mv(self) -> str:
        return ddl.source_mv_name(self.view)


def parse_enabled(value: str | None) -> frozenset[str] | None:
    """The `measure_source_views` setting. None means automatic (every eligible view);
    an empty set means nothing is materialised, which is the default."""
    text = (value or "").strip()
    if not text:
        return frozenset()
    if text.lower() == AUTO:
        return None
    return frozenset(v.strip() for v in text.split(",") if v.strip())


def eligible(consumers: list[Consumer], *, min_consumers: int = MIN_CONSUMERS) -> dict[str, SourcePlan]:
    """Every view with enough pre-aggregated consumers to be worth sharing, keyed by view.

    The cadence is the finest of its consumers', so no measure reads staler data than it
    does today. The time column is carried only when every consumer uses the same one:
    it goes into the source table's sorting key, and a column only some measures filter
    on would order the table for them at the others' expense.
    """
    by_view: dict[str, list[Consumer]] = {}
    for c in consumers:
        if c.view:
            by_view.setdefault(c.view, []).append(c)
    out: dict[str, SourcePlan] = {}
    for view, group in by_view.items():
        if len(group) < min_consumers:
            continue
        times = {c.time_column for c in group}
        out[view] = SourcePlan(
            view=view,
            cadence_minutes=min(c.refresh_minutes for c in group),
            time_column=times.pop() if len(times) == 1 else None,
            consumers=tuple(sorted(c.measure_id for c in group)),
        )
    return out


def plan(consumers: list[Consumer], enabled: str | None) -> dict[str, SourcePlan]:
    """The views to materialise now: eligible, and allowed by the rollout gate."""
    allowed = parse_enabled(enabled)
    everything = eligible(consumers)
    if allowed is None:
        return everything
    return {v: p for v, p in everything.items() if v in allowed}


def cost_per_hour(seconds_per_pass: float, refresh_minutes: int) -> float:
    """Refresh seconds an hour: a pass of `seconds_per_pass` run every `refresh_minutes`."""
    if refresh_minutes <= 0:
        raise ValueError("refresh_minutes must be positive")
    return seconds_per_pass * 60.0 / refresh_minutes


def pays_off(source: SourcePlan, *, build_seconds: float, view_seconds: dict[str, float],
             table_seconds: dict[str, float], refresh_minutes: dict[str, int],
             margin: float = MARGIN) -> bool:
    """Is materialising `source` cheaper than leaving its measures on the view?

        build × 60/finest  +  SUM(table_i × 60/p_i)   <   SUM(view_i × 60/p_i) × (1 − margin)

    Every measured number is seconds for one pass. A consumer with no measurement makes
    this False: an unmeasured view is never materialised on a guess (spec Q3).
    """
    if not 0.0 <= margin < 1.0:
        raise ValueError("margin must be in [0, 1)")
    if any(m not in view_seconds or m not in table_seconds or m not in refresh_minutes
           for m in source.consumers):
        return False
    before = sum(cost_per_hour(view_seconds[m], refresh_minutes[m]) for m in source.consumers)
    after = cost_per_hour(build_seconds, source.cadence_minutes) + sum(
        cost_per_hour(table_seconds[m], refresh_minutes[m]) for m in source.consumers)
    return after < before * (1.0 - margin)
