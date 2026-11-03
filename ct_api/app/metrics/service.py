"""Metric evaluation for GET /values and the assistant's preview_metric.

Each measure the metric's formula uses is read from its view, ct_reporting.kv_<id>
(plan Phase 2). The formula is applied here in Python (formula.py), the same way the
DAX export applies it in Power BI. Windows are tenant-local wall-clock (window.py).

Error mapping is deliberate: a measure that is not live, a bad stored formula or an
unsupported type is a configuration problem (500); a window, bucket or breakdown the
card asked for that the measures cannot serve is the request's fault (422); anything
else from ClickHouse is transport (503). Collapsing them would report a bad definition
as the database being down.

A card can narrow a metric with `filters` ({breakdown: value}, e.g. warehouse 01 and
section 03); every query of every measure then carries them. A line card with a
`group_by` asks for `group_series`: one line per group (the top TOP_SERIES by total)
instead of one total per group.
"""
from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import ddl, thresholds
from app.metrics.definition import IMPLIED_BREAKDOWNS, normalise_breakdowns
from app.metrics.formula import FormulaError, evaluate, referenced_accumulator_ids
from app.metrics.sql import (
    Filters, MetricSqlError, build_dimension_values_sql, build_grouped_series_sql,
    build_grouped_sql, build_latest_bucket_sql, build_series_sql, build_status_sql,
    build_total_sql, slug,
)
from app.tenancy import Scope
from app.metrics.window import (
    WindowError, bucket_count, check_grain, first_scalar, last_year_bounds, local_now,
    parse_bucket, parse_span, pct_change, to_labels, to_spark, to_has_data, window_bounds, anchor,
)
from app.models.accumulator import Accumulator
from app.models.metric import Metric

TOP_N = 12
# Lines get hard to tell apart well before bars do.
TOP_SERIES = 8
# A stacked bar: this many named segments, the rest folded into "Other" (plan C4, C13).
STACK_TOP = 5
# Measure types whose parts add up across groups, so "Other" = total - the named groups.
ADDITIVE_TYPES = ("COUNT", "SUM")
_SUM_OF_MEASURES = re.compile(r"^\s*[A-Za-z_]\w*(\s*\+\s*[A-Za-z_]\w*)*\s*$")
# How far back the filter picker looks for a breakdown's values.
DIMENSION_LOOKBACK_DAYS = 90


def view_of(acc: Accumulator) -> str:
    return f"{ddl.REPORTING_DB}.kv_{acc.id}"


def resolve_breakdown(group_by: str, accs: list[Accumulator]) -> str:
    """The conformed column every measure exposes for `group_by`. Accepts the conformed
    name (warehouse_code) or the source field (Warehouse), compared as slugs, so cards
    bound before measure views existed keep working."""
    wanted = slug(group_by)
    if wanted in IMPLIED_BREAKDOWNS:          # company_code: every kv_ view carries it
        return wanted
    names: set[str] = set()
    for a in accs:
        match = None
        for b in normalise_breakdowns(a.group_by, slug_fields=a.source_kind == "event"):
            if wanted in (slug(b.as_), slug(b.field)):
                match = b.as_
                break
        if match is None:
            raise HTTPException(422, f"breakdown {group_by!r} is not offered by measure {a.id!r}; "
                                     f"a metric can only be split by breakdowns all its measures share")
        names.add(match)
    if len(names) != 1:
        raise HTTPException(422, f"breakdown {group_by!r} means different columns in this metric's "
                                 f"measures ({', '.join(sorted(names))})")
    return names.pop()


def resolve_filters(filters: dict[str, str] | None, accs: list[Accumulator]) -> Filters:
    """{breakdown: value} -> [(conformed column, value)], each breakdown checked the same
    way as group_by."""
    out: Filters = []
    for name, value in (filters or {}).items():
        if not str(name).strip():
            raise HTTPException(422, "filter needs a breakdown name")
        if value is None or not str(value).strip():
            raise HTTPException(422, f"filter {name!r} needs a value")
        out.append((resolve_breakdown(name, accs), str(value)))
    if len({c for c, _ in out}) != len(out):
        raise HTTPException(422, "each breakdown can be filtered only once")
    return out


def board_filters_for(board: dict[str, str] | None, own: Filters, group_column: str | None,
                      accs: list[Accumulator]) -> tuple[Filters, list[str]]:
    """A board's variables as extra filters, and the breakdowns they came in on. Unlike a
    card's own filter, a board variable is a suggestion: it is skipped for a metric that
    does not offer the breakdown, for a breakdown the card already filters (the card
    wins) and for the one it groups by (the card asked to see every value)."""
    taken = {c for c, _ in own} | ({group_column} if group_column else set())
    out: Filters = []
    names: list[str] = []
    for name, value in (board or {}).items():
        if value is None or not str(value).strip():
            continue
        try:
            column = resolve_breakdown(name, accs)
        except HTTPException:
            continue
        if column in taken:
            continue
        taken.add(column)
        out.append((column, str(value).strip()))
        names.append(name)
    return out, names


def _local_from_utc(value, tz: str):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(ZoneInfo(tz)).replace(tzinfo=None)


async def _freshness(ch, accs: list[Accumulator], tz: str, now_local: datetime) -> dict:
    """as_of = the oldest last refresh among pre-aggregated measures (a card is only as
    fresh as its stalest part); plain views are read live, so they are as of now.
    A missing or unreadable kv__status never fails the card: freshness is then unknown."""
    sql, params = build_status_sql([a.id for a in accs], ddl.REPORTING_DB)
    try:
        rows = await asyncio.to_thread(ch, sql, params)
        rows = [r for r in rows if isinstance(r, (tuple, list)) and len(r) == 5]
    except Exception:  # noqa: BLE001
        return {"as_of": None, "age_seconds": None, "stale": False}
    preagg = [r for r in rows if r[1] == "preagg"]
    if not preagg:
        return {"as_of": now_local.isoformat(), "age_seconds": 0, "stale": False}
    times = [r[2] for r in preagg if r[2] is not None]
    ages = [int(r[3]) for r in preagg if r[3] is not None]
    as_of = _local_from_utc(min(times), tz) if times else None
    return {"as_of": as_of.isoformat() if as_of else None,
            "age_seconds": max(ages) if ages else None,
            "stale": any(bool(r[4]) for r in preagg)}


async def _metric_measures(db: AsyncSession, metric: str,
                           release_db: bool = False) -> tuple[Metric, list[Accumulator]]:
    """The metric and its measures. With `release_db` the session is closed afterwards,
    handing its Postgres connection back to the pool before any ClickHouse query: a card
    waiting on a slow or restarting ClickHouse must not hold one of the pool's few
    connections, or a board's worth of them starves every other endpoint. Only a caller
    that owns the session may ask for it (the HTTP routes); the assistant passes its own,
    which it keeps using."""
    try:
        return await _load_metric_measures(db, metric)
    finally:
        if release_db:
            await db.close()


async def _load_metric_measures(db: AsyncSession, metric: str) -> tuple[Metric, list[Accumulator]]:
    m = (await db.execute(select(Metric).where(Metric.id == metric))).scalar_one_or_none()
    if not m:
        raise HTTPException(404, "Metric not found")
    try:
        ids = referenced_accumulator_ids(m.formula)
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")
    accs = (await db.execute(select(Accumulator).where(Accumulator.id.in_(ids)))).scalars().all()
    missing = ids - {a.id for a in accs}
    if missing:
        raise HTTPException(500, f"Metric references unknown accumulators: {sorted(missing)}")
    return m, list(accs)


async def dimension_values(db: AsyncSession, ch, metric: str, breakdown: str,
                           cache: bool = True, *, scope: Scope, release_db: bool = False) -> dict:
    """The values a breakdown of `metric` has taken recently, for the card filter picker:
    the union across the metric's measures."""
    m, accs = await _metric_measures(db, metric, release_db)
    column = resolve_breakdown(breakdown, accs)
    since = local_now(scope.tz) - timedelta(days=DIMENSION_LOOKBACK_DAYS)
    values: set[str] = set()
    try:
        for a in accs:
            rows = await _run(ch, build_dimension_values_sql(view_of(a), column, since, cache=cache,
                                                                tenant=scope.tenant_id))
            values |= {str(r[0]) for r in rows if r and r[0] is not None and str(r[0]) != ""}
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")
    return {"metric": m.id, "breakdown": breakdown, "column": column, "values": sorted(values)}


async def compute_values(db: AsyncSession, ch, metric: str, window: str, bucket: str,
                         group_by: str | None = None, compare: str | None = None,
                         cache: bool = True, filters: dict[str, str] | None = None,
                         group_series: bool = False, *, scope: Scope,
                         release_db: bool = False, as_of: date | None = None,
                         board_filters: dict[str, str] | None = None,
                         target: str | None = None, stack: bool = False,
                         rag_basis: str = "value", elapsed_target: bool = False) -> dict:
    """Every query is limited to `scope.tenant_id`, and windows are in the tenant's zone.
    `cache` adds the query-cache SETTINGS clause; pass False for a read-only ClickHouse
    user (ct_ai), which may not change settings and gets them from its profile instead.
    `group_series` (with group_by) returns one series per group for a line card.
    `release_db` closes `db` once the definitions are loaded (see _metric_measures).
    `as_of` (a Beacon board's Date) ends the window at that day instead of now, and
    `board_filters` (its other variables) narrow it where the metric allows; see
    board_filters_for. `target` (`metric:<id>`, `threshold` or `value:<n>`) adds the
    card's target and its variance; see _with_target. A progress card (KPI value card)
    adds `elapsed_target` -- an additive plan metric is cut to the share of today's shift
    already gone (_elapsed) -- and `rag_basis='percent_of_target'`, which judges the
    thresholds on value / target * 100 instead of the value."""
    try:
        span, bkt = parse_span(window), parse_bucket(bucket)
        n = bucket_count(span, bkt)
    except WindowError as e:
        raise HTTPException(422, str(e))
    if group_by is not None and not group_by.strip():
        raise HTTPException(422, "group_by must be a non-empty field name")
    if compare not in (None, "", "none", "last_year", BASELINE_COMPARE):
        raise HTTPException(422, f"compare must be last_year, {BASELINE_COMPARE} or none")
    if compare == BASELINE_COMPARE and group_by is not None:
        raise HTTPException(422, f"compare={BASELINE_COMPARE} is for a metric read whole, "
                                 f"not split by {group_by}")
    if group_series and group_by is None:
        raise HTTPException(422, "group_series needs group_by")
    if stack and group_by is None:
        raise HTTPException(422, "stack needs group_by: the segments are its groups")
    want = parse_target(target)
    if rag_basis not in ("value", "percent_of_target"):
        raise HTTPException(422, "rag_basis must be value or percent_of_target")
    cut_to_elapsed = bool(elapsed_target and want and want[0] == "metric")
    # Read before the session is released: the shift is a Postgres parameter. None means
    # no shift is set, and the clock day is used.
    shift = await _shift_minutes(db, scope, filters, board_filters) if cut_to_elapsed else None

    # A target metric is loaded with the card's own, before the session is released.
    target_defs, target_note = None, None
    if want and want[0] == "metric":
        try:
            target_defs = await _load_metric_measures(db, want[1])
        except HTTPException as e:
            target_note = f"Target metric {want[1]!r}: {e.detail}"
    m, accs = await _metric_measures(db, metric, release_db)
    args = dict(span=span, bkt=bkt, n=n, window=window, group_by=group_by, compare=compare,
                cache=cache, filters=filters, group_series=group_series or stack, scope=scope,
                as_of=as_of, board_filters=board_filters, stack=stack)
    out = await _evaluate(m, accs, ch, **args)
    if want:
        out.update(await _with_target(want, m, out, target_defs, target_note, ch, args))
        if cut_to_elapsed and target_defs is not None and out.get("target") is not None:
            out.update(_elapsed(out, target_defs, shift, scope, as_of))
    if rag_basis == "percent_of_target" and "value" in out:
        out.update(_percent_rag(m, out, scope, filters))
    return out


async def _shift_minutes(db, scope: Scope, filters, board_filters) -> tuple[float, float] | None:
    """(start, end) of the working day in minutes after midnight, from the parameters
    shift_start / shift_end for the card's facility, else for every facility; None when
    either is unset (the clock day is used then)."""
    from sqlalchemy import select
    from app.models.parameter import Parameter
    from app.parameters.keys import normalise
    facility = next((v for k, v in {**(board_filters or {}), **(filters or {})}.items()
                     if k in ("facility", "facility_code")), "")
    today = local_now(scope.tz).date()
    rows = (await db.execute(select(Parameter).where(
        Parameter.tenant_id == scope.tenant_id, Parameter.key.in_(("shift_start", "shift_end")),
        Parameter.carrier_code == "", Parameter.deleted_at.is_(None),
        Parameter.effective_from <= today))).scalars().all()
    def pick(key):
        for fac in ([facility] if facility else []) + [""]:
            cands = [p for p in rows if p.key == key and p.facility_code == fac]
            if cands:
                return normalise(key, max(cands, key=lambda p: p.effective_from).value)[1]
        return None
    start, end = pick("shift_start"), pick("shift_end")
    if start is None or end is None or end <= start:
        return None
    return start, end


def _elapsed(out: dict, target_defs, shift, scope: Scope, as_of) -> dict:
    """The plan so far: the bucket in progress counts only the share of its working day
    already gone; finished buckets count whole. Only for an additive target (a plan or a
    budget measure), never a ratio."""
    tm, taccs = target_defs
    if not is_additive(tm, {a.id: a for a in taccs}):
        return {"target_note": f"{tm.display_name} is not a sum, so it is not cut to the time of day."}
    series = out.get("target_series") or []
    now = local_now(scope.tz)
    if (as_of and as_of < now.date()) or not out.get("partial_last_bucket") or not series:
        return {"target_full": out["target"], "elapsed_share": 1.0}
    minute = now.hour * 60 + now.minute
    if shift is None:
        start, end, note = 0.0, 1440.0, "No shift set in Parameters, so the plan is spread over the whole day."
    else:
        (start, end), note = shift, None
    share = min(max((minute - start) / (end - start), 0.0), 1.0)
    done = sum(v for v in series[:-1] if v is not None)
    current = series[-1] or 0.0
    full = out["target"]
    elapsed = done + current * share
    res = {"target": elapsed, "target_full": full, "elapsed_share": round(share, 4),
           **_variance(out.get("value"), elapsed)}
    if note:
        res["target_note"] = note
    return res


def _percent_rag(m: Metric, out: dict, scope: Scope, filters) -> dict:
    """The metric's rules on value / target * 100: one set of rules for every plan size."""
    value, target = out.get("value"), out.get("target")
    if value is None or not target:
        return {"rag": None, "pct_of_target": None}
    pct = value / target * 100
    flt = list((filters or {}).items())
    return {"rag": thresholds.evaluate(pct, thresholds.thresholds_for(m, scope.tenant_id, _company_of(flt))),
            "pct_of_target": round(pct, 1)}


async def _evaluate(m: Metric, accs: list[Accumulator], ch, *, span, bkt, n, window,
                    group_by, compare, cache, filters, group_series, scope: Scope,
                    as_of, board_filters, stack: bool = False) -> dict:
    """One metric's values over the window: the body of compute_values, shared with the
    target metric so both are read exactly the same way."""
    by_id = {a.id: a for a in accs}
    flt = resolve_filters(filters, accs)
    for a in accs:
        if a.build_status != "live" and a.built_mode is None:
            raise HTTPException(500, f"Measure {a.id!r} has no live view (status: {a.build_status}"
                                     f"{' — ' + a.build_error if a.build_error else ''}). "
                                     f"Rebuild it in the Config UI.")
        try:
            check_grain(bkt, a.detail_level)
        except WindowError as e:
            raise HTTPException(422, f"{e} ({a.id})")

    column = resolve_breakdown(group_by, list(accs)) if group_by is not None else None
    extra, from_board = board_filters_for(board_filters, flt, column, list(accs))
    flt = flt + extra

    tz, tenant = scope.tz, scope.tenant_id
    now = local_now(tz)
    end_at, complete = anchor(now, as_of)
    bounds = window_bounds(end_at, span, bkt, complete)
    window_info = {"start": bounds.cur_start.isoformat(), "end": bounds.cur_end.isoformat(),
                   "timezone": tz}
    if complete:
        window_info["as_of"] = as_of.isoformat()

    common = {"metric": m.id, "display_name": m.display_name, "unit": m.unit,
              "window": window_info, "definition_version": m.definition_version or 1}
    edges = thresholds.band_edges(thresholds.thresholds_for(m, tenant, _company_of(flt)))
    if edges:
        common["bands"] = edges
    common.update(await _freshness(ch, list(accs), tz, now))

    if flt:
        common["filters"] = {c: v for c, v in flt}
    if from_board:
        common["board_filters"] = from_board
    if column is not None:
        if stack:
            return {**common, **await _stacked(m, by_id, ch, bounds, bkt, n, column,
                                               cache, flt, tenant)}
        if group_series:
            return {**common, **await _grouped_series(m, by_id, ch, bounds, bkt, n, column,
                                                      cache, flt, tenant)}
        return {**common, **await _grouped(m, by_id, ch, bounds, column, cache, flt, tenant)}
    with_ly = compare == "last_year" or (compare in (None, "") and bool(m.compare_last_year))
    return {**common, **await _series(m, by_id, ch, bounds, bkt, n, window, with_ly, cache, flt,
                                      tenant, baseline=compare == BASELINE_COMPARE)}


def parse_target(raw: str | None) -> tuple | None:
    """`metric:<id>` | `threshold` | `value:<number>` -> a tuple, None for no target."""
    if raw is None or not raw.strip():
        return None
    kind, _, arg = raw.strip().partition(":")
    if kind == "threshold" and not arg:
        return ("threshold",)
    if kind == "metric" and arg.strip():
        return ("metric", arg.strip())
    if kind == "value":
        try:
            return ("value", float(arg))
        except ValueError:
            pass
    raise HTTPException(422, f"target must be metric:<id>, threshold or value:<number>, got {raw!r}")


def _variance(value, target) -> dict:
    """value - target, and that as a percentage of the target (None at 0)."""
    if value is None or target is None:
        return {"variance": None, "variance_pct": None}
    pct = None if target == 0 else round((value - target) / abs(target) * 100, 1)
    return {"variance": value - target, "variance_pct": pct}


async def _with_target(want: tuple, m: Metric, out: dict, target_defs, target_note, ch,
                       args: dict) -> dict:
    """The card's target: a fixed value, the number in the metric's green rule, or another
    metric read with the card's window, bucket, filters and board variables. A target
    that cannot be read is null with a note; it never fails the card (spec C2, C9)."""
    company = (out.get("filters") or {}).get("company_code")
    res: dict = {"target": None, "target_label": None, "target_note": target_note}
    if want[0] == "value":
        res.update(target=want[1], target_label="Target")
    elif want[0] == "threshold":
        rules = thresholds.thresholds_for(m, args["scope"].tenant_id, company)
        try:
            green = thresholds.parse_thresholds(rules).get("green")
        except thresholds.ThresholdError:
            green = None
        if green is None:
            res["target_note"] = "The metric has no green threshold to use as the target."
        else:
            res.update(target=green[1], target_label="Target")
    elif target_defs is not None:
        tm, taccs = target_defs
        res["target_label"] = tm.display_name
        if args["group_series"]:
            res["target_note"] = "A line split by group has no target."
        else:
            try:
                t = await _evaluate(tm, taccs, ch, **{**args, "compare": "none"})
            except HTTPException as e:
                res["target_note"] = f"Target {tm.display_name}: {e.detail}"
            else:
                if "groups" in t and "groups" in out:
                    by_label = dict(zip(t["groups"]["labels"], t["groups"]["values"]))
                    out["groups"]["target"] = [by_label.get(lbl) for lbl in out["groups"]["labels"]]
                else:
                    res.update(_target_from_rows(t, tm.display_name))
    res.update(_variance(out.get("value"), res["target"]))
    return res


def _target_from_rows(t: dict, label: str) -> dict:
    """A target metric's value and series, where 0 is a real target and None is none. A
    sum over no rows is 0, so the rows decide: no rows in the window is no target (nobody
    keyed a budget), a bucket without rows is a gap in the target line, and a window only
    partly covered is said so rather than compared as if whole."""
    spark = t.get("spark") or []
    has = t.get("has_data") or [True] * len(spark)
    covered = sum(1 for h in has if h)
    if spark and covered == 0:
        return {"target": None, "target_series": None,
                "target_note": f"No {label} for this period."}
    out = {"target": t.get("value"),
           "target_series": [v if h else None for v, h in zip(spark, has)]}
    if covered < len(has):
        out["target_note"] = f"{label} covers {covered} of {len(has)} buckets in the window."
    return out


def _company_of(flt) -> str | None:
    """The company a card is filtered to, if any: its thresholds apply."""
    return next((v for c, v in flt or [] if c == "company_code"), None)


async def _run(ch, sql_params):
    sql, params = sql_params
    return await asyncio.to_thread(ch, sql, params)


async def _group_totals(m, by_id, ch, bounds, column, cache, flt, tenant) -> list[tuple[str, float]]:
    """(group, metric value over the window) for every group, highest first."""
    per_acc: dict[str, dict[str, float | None]] = {}
    try:
        for aid, acc in by_id.items():
            rows = await _run(ch, build_grouped_sql(view_of(acc), acc.type, column, bounds.cur_start,
                                                    bounds.cur_end, is_snapshot=acc.is_snapshot,
                                                    cache=cache, filters=flt, tenant=tenant))
            per_acc[aid] = {str(r[0]): r[1] for r in rows if r[0] is not None}
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    categories: set[str] = set()
    for d in per_acc.values():
        categories |= d.keys()
    scored: list[tuple[str, float]] = []
    try:
        for cat in categories:
            r = evaluate(m.formula, {aid: per_acc[aid].get(cat) for aid in by_id})
            if r is not None:
                scored.append((cat, r))
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")
    scored.sort(key=lambda x: (-x[1], x[0]))      # ties by name, so the order is stable
    return scored


async def _grouped(m, by_id, ch, bounds, column, cache, flt, tenant):
    top = (await _group_totals(m, by_id, ch, bounds, column, cache, flt, tenant))[:TOP_N]
    def rules(label):
        # split by company: each bar in its own company's colours; otherwise the card's
        # company if it is filtered to one, else the metric's own thresholds
        company = label if column == "company_code" else _company_of(flt)
        return thresholds.thresholds_for(m, tenant, company)
    return {"group_by": column,
            "groups": {"labels": [c for c, _ in top], "values": [v for _, v in top],
                       "rag": [thresholds.evaluate(v, rules(c)) for c, v in top]}}


def is_additive(m: Metric, by_id: dict[str, Accumulator]) -> bool:
    """A metric whose value for all groups is the sum of its value per group: a measure, or
    a sum of measures, each a COUNT or SUM. A ratio or an average is not."""
    return bool(_SUM_OF_MEASURES.match(m.formula or "")) and all(
        (a.type or "").upper() in ADDITIVE_TYPES for a in by_id.values())


async def _stacked(m, by_id, ch, bounds, bkt, n, column, cache, flt, tenant):
    """A stacked bar: the top STACK_TOP groups per bucket plus "Other", the rest of the
    total, so the stack always adds up to the ungrouped metric."""
    if not is_additive(m, by_id):
        raise HTTPException(422, f"{m.display_name} is not a sum of counts, so its groups do not add "
                                 f"up to its total and cannot be stacked. Use a line split by "
                                 f"{column} instead.")
    out = await _grouped_series(m, by_id, ch, bounds, bkt, n, column, cache, flt, tenant,
                                top_n=STACK_TOP)
    totals: dict[str, list[float]] = {}
    try:
        for aid, acc in by_id.items():
            rows = await _run(ch, build_series_sql(view_of(acc), acc.type, bkt, bounds.cur_start,
                                                   bounds.cur_end, is_snapshot=acc.is_snapshot,
                                                   cache=cache, filters=flt, tenant=tenant))
            totals[aid] = to_spark(rows, n)
        total = [evaluate(m.formula, {aid: totals[aid][i] for aid in by_id}) or 0.0 for i in range(n)]
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")
    named = out["series"]
    other = [max(0.0, total[i] - sum(s["values"][i] for s in named)) for i in range(n)]
    if any(v > 1e-9 for v in other):
        named.append({"name": "Other", "values": other, "other": True})
    return out


async def _grouped_series(m, by_id, ch, bounds, bkt, n, column, cache, flt, tenant,
                          top_n: int = TOP_SERIES):
    """One line per group: the top TOP_SERIES groups by their total over the window, each
    lined up on the buckets of the (filled) ungrouped series; a bucket with no rows is 0."""
    top = [g for g, _ in (await _group_totals(m, by_id, ch, bounds, column, cache, flt, tenant))[:top_n]]
    keys: list = []
    labels: list[str] = []
    latest = None
    cells: dict[str, dict[tuple[str, object], float]] = {}
    try:
        for aid, acc in by_id.items():
            view, snap = view_of(acc), acc.is_snapshot
            if not keys:
                filled = await _run(ch, build_series_sql(view, acc.type, bkt, bounds.cur_start,
                                                         bounds.cur_end, is_snapshot=snap,
                                                         cache=cache, filters=flt, tenant=tenant))
                keys = ([None] * max(0, n - len(filled)) + [r[0] for r in filled])[-n:]
                labels = to_labels(filled, n)
            cells[aid] = {}
            if top:
                rows = await _run(ch, build_grouped_series_sql(
                    view, acc.type, column, bkt, bounds.cur_start, bounds.cur_end, top,
                    is_snapshot=snap, cache=cache, filters=flt, tenant=tenant))
                cells[aid] = {(str(r[0]), r[1]): float(r[2]) for r in rows if r[2] is not None}
            lb = await _run(ch, build_latest_bucket_sql(view, bounds.cur_end, cache=cache, filters=flt, tenant=tenant))
            if lb and lb[0] and isinstance(lb[0][0], datetime) and lb[0][0].year > 1970:
                latest = lb[0][0] if latest is None else max(latest, lb[0][0])
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    series = []
    try:
        for g in top:
            values = [evaluate(m.formula, {aid: cells[aid].get((g, k), 0.0) for aid in by_id})
                      for k in keys]
            series.append({"name": g, "values": [v if v is not None else 0.0 for v in values]})
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")
    return {"group_by": column, "series": series, "bucket_labels": labels,
            "partial_last_bucket": bounds.partial,
            "latest_bucket": latest.isoformat() if latest else None}


BASELINE_COMPARE = "same_weekday_4w"
BASELINE_WEEKS = 4


async def _baseline(m, by_id, ch, bounds, bkt, n, cache, flt, tenant) -> dict:
    """"Normal" for this point: the same window on the same weekday in each of the last
    four weeks -- shifted by whole weeks, so it ends at the same time of day and covers
    the same elapsed part of a partial bucket -- averaged over the weeks that have data.
    `baseline_series` is the same, bucket by bucket."""
    values: list[float] = []
    per_bucket: list[list[float]] = [[] for _ in range(n)]
    for k in range(1, BASELINE_WEEKS + 1):
        shift = timedelta(days=7 * k)
        start, end = bounds.cur_start - shift, bounds.cur_end - shift
        totals, series, any_rows = {}, {}, False
        for aid, acc in by_id.items():
            view, snap = view_of(acc), acc.is_snapshot
            totals[aid] = first_scalar(await _run(ch, build_total_sql(
                view, acc.type, start, end, is_snapshot=snap, cache=cache, filters=flt, tenant=tenant)))
            rows = await _run(ch, build_series_sql(view, acc.type, bkt, start, end, is_snapshot=snap,
                                                   cache=cache, filters=flt, tenant=tenant))
            series[aid] = to_spark(rows, n)
            any_rows = any_rows or any(to_has_data(rows, n))
        if not any_rows:
            continue                      # a week with no data is not a week of zeros
        v = evaluate(m.formula, totals)
        if v is not None:
            values.append(v)
        for i in range(n):
            b = evaluate(m.formula, {aid: series[aid][i] for aid in by_id})
            if b is not None:
                per_bucket[i].append(b)
    baseline = sum(values) / len(values) if values else None
    return {"baseline": baseline, "baseline_weeks": len(values),
            "baseline_series": [sum(b) / len(b) if b else None for b in per_bucket]}


async def _series(m, by_id, ch, bounds, bkt, n, window, with_ly, cache, flt, tenant,
                  baseline: bool = False):
    cur, prev, ly = {}, {}, {}
    series: dict[str, list[float]] = {}
    series_ly: dict[str, list[float]] = {}
    has_data = [False] * n
    has_ly = [False] * n
    series_rows = None
    latest = None
    try:
        for aid, acc in by_id.items():
            view, snap = view_of(acc), acc.is_snapshot
            cur[aid] = first_scalar(await _run(ch, build_total_sql(
                view, acc.type, bounds.cur_start, bounds.cur_end, is_snapshot=snap, cache=cache,
                filters=flt, tenant=tenant)))
            prev[aid] = first_scalar(await _run(ch, build_total_sql(
                view, acc.type, bounds.prev_start, bounds.prev_end, is_snapshot=snap, cache=cache,
                filters=flt, tenant=tenant)))
            if with_ly:
                ly_start, ly_end = last_year_bounds(bounds)
                ly[aid] = first_scalar(await _run(ch, build_total_sql(
                    view, acc.type, ly_start, ly_end, is_snapshot=snap, cache=cache, filters=flt, tenant=tenant)))
                # The whole window a year earlier, bucket by bucket, for a line's "Last year".
                ly_rows = await _run(ch, build_series_sql(
                    view, acc.type, bkt, ly_start, ly_start + (bounds.cur_end - bounds.cur_start),
                    is_snapshot=snap, cache=cache, filters=flt, tenant=tenant))
                series_ly[aid] = to_spark(ly_rows, n)
                has_ly = [x or y for x, y in zip(has_ly, to_has_data(ly_rows, n))]
            rows = await _run(ch, build_series_sql(view, acc.type, bkt, bounds.cur_start,
                                                   bounds.cur_end, is_snapshot=snap, cache=cache,
                                                   filters=flt, tenant=tenant))
            series[aid] = to_spark(rows, n)
            has_data = [a or b for a, b in zip(has_data, to_has_data(rows, n))]
            if series_rows is None:
                series_rows = rows
            lb = await _run(ch, build_latest_bucket_sql(view, bounds.cur_end, cache=cache,
                                                        filters=flt, tenant=tenant))
            if lb and lb[0] and isinstance(lb[0][0], datetime) and lb[0][0].year > 1970:
                latest = lb[0][0] if latest is None else max(latest, lb[0][0])
    except MetricSqlError as e:
        raise HTTPException(500, f"Invalid accumulator definition: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    try:
        value = evaluate(m.formula, cur)
        value_prev = evaluate(m.formula, prev)
        spark = [evaluate(m.formula, {aid: series[aid][i] for aid in by_id}) for i in range(n)]
        value_ly = evaluate(m.formula, ly) if with_ly else None
        spark_ly = ([evaluate(m.formula, {aid: series_ly[aid][i] for aid in by_id}) for i in range(n)]
                    if with_ly else None)
    except FormulaError as e:
        raise HTTPException(500, f"Invalid metric formula: {e}")

    delta = pct_change(value, value_prev)
    out = {
        "value": value,
        "delta": 0.0 if delta is None else delta,
        "delta_label": f"vs same point, prev {window}",
        "spark": [s if s is not None else 0.0 for s in spark],
        "has_data": has_data,
        "bucket_labels": to_labels(series_rows, n) if series_rows is not None else [],
        "partial_last_bucket": bounds.partial,
        "latest_bucket": latest.isoformat() if latest else None,
        "rag": thresholds.evaluate(value, thresholds.thresholds_for(m, tenant, _company_of(flt))),
    }
    if with_ly:
        # Nothing at all a year earlier (history starts this year) is no history, not a
        # year of zeros: no value, no YoY, and an empty series so a line draws no "Last
        # year". A bucket a year earlier without rows is a gap (null), not a zero.
        if not any(has_ly) and not any(ly.values()):
            out["value_ly"] = None
            out["delta_yoy"] = None
            out["series_ly"] = []
        else:
            out["value_ly"] = value_ly
            out["delta_yoy"] = pct_change(value, value_ly)
            out["series_ly"] = [s if h else None for s, h in zip(spark_ly, has_ly)]
    if baseline:
        try:
            base = await _baseline(m, by_id, ch, bounds, bkt, n, cache, flt, tenant)
        except FormulaError as e:
            raise HTTPException(500, f"Invalid metric formula: {e}")
        except MetricSqlError as e:
            raise HTTPException(500, f"Invalid accumulator definition: {e}")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, f"ClickHouse query failed: {e}")
        out.update(base)
        out["delta_baseline"] = pct_change(value, base["baseline"])
    return out
