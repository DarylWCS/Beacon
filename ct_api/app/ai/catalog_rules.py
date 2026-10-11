"""Pure rules that turn a ClickHouse schema into catalogue metadata.

Extracted from scripts/ai_catalog_bootstrap.py so they can be unit-tested: these
decide what the assistant is told about every one of ~10,000 columns, and a wrong
rule is repeated confidently across the whole catalogue rather than failing loudly.

The CSnx-specific judgements live here, each with the evidence behind it.
"""
from __future__ import annotations

import fnmatch
import re

# Plumbing, not business data. The assistant should know these exist but never group
# by them or offer them as a dimension.
META_COLUMNS = frozenset({
    "event_id", "data", "ingested_at", "source", "version",
    "_commitseq", "_intentseq", "is_deleted", "_captured_at", "_commit_ts", "_op",
    "update_serial", "maint_date", "maint_time", "maint_user", "maint_tran",
    # every replica row is tenant 1 today, so grouping or filtering by it says nothing
    "tenant_id",
})

# Name endings that mean "a number you would aggregate".
#
# `_time` is deliberately NOT here. In CSnx a String `*_time` is a clock time --
# scwt_task.complete_time is '08:46:59' -- while genuine durations
# (total_act_time, total_std_time, total_tvl_time) are Decimal(18,4) and are caught
# by the numeric-type test below. Treating `_time` as a measure produced
# `toFloat64OrNull(complete_time)`, which silently returns NULL on every row.
MEASURE_RE = re.compile(
    r"(_qty|_quantity|_count|_weight|_cube|_cost|_price|_secs|_seconds|_pallets"
    r"|_lines|_amount|_value|_total|_score)$", re.I
)

_NUMERIC_TYPE_RE = re.compile(r"^(Nullable\()?(U?Int|Float|Decimal)")
_TIME_OF_DAY_RE = re.compile(r"^(?P<stem>.+)_time$", re.I)

# Ordered: the first one a table has becomes its `time_column`. `_commit_ts` (when DB2
# committed) beats `_captured_at` (when the poller read the row) on a replica table --
# it is what `_raw` partitions by, so it is also the cheapest column to filter on.
TIME_NAMES = ("timestamp", "_commit_ts", "_captured_at", "create_date", "maint_date")


def base_name(name: str) -> str:
    """`v_scwt_task` / `vh_scwt_task` -> `scwt_task`.

    A view inherits its base table's domain rather than needing its own pattern, and
    views are the *preferred* read path so they must never fall through to `other`.
    """
    return re.sub(r"^(v_|vh_)", "", name)


def table_kind(database: str, name: str, engine: str) -> str:
    if database == "ct_reporting":
        return "measure_view" if name.startswith("kv_") else "reporting_view"
    if name.startswith(("v_", "vh_")):
        return "master_view"
    if database == "ct_events":
        if name.endswith("_raw"):
            return "event_raw"
        if name.endswith("_current"):
            return "event_current"
    if database == "ct_master":
        if name.endswith("_raw"):
            return "master_raw"
        if name.endswith("_current"):
            return "master_current"
    if database == "ct":
        return "batch"
    return "other"


def pick_domain(name: str, patterns: list) -> str:
    candidates = (name.lower(), base_name(name).lower())
    for pattern, domain in patterns:
        pat = pattern.lower()
        if any(fnmatch.fnmatch(c, pat) for c in candidates):
            return domain
    return "other"


def is_hidden(name: str, patterns: list) -> bool:
    """Legacy or duplicate tables the assistant should not see at all."""
    low = name.lower()
    return any(fnmatch.fnmatch(low, p.lower()) for p in patterns)


def is_time_of_day(name: str, ch_type: str, sibling_columns: set[str]) -> bool:
    """A String `X_time` alongside an `X_date` is a clock time, not a duration.

    Evidence: ct_master.scwt_task.complete_time holds '08:46:59' next to
    complete_date '2026-06-29'. Used to keep these out of the measure bucket and to
    build a cast hint that actually works.
    """
    if "String" not in ch_type:
        return False
    m = _TIME_OF_DAY_RE.match(name)
    if not m:
        return False
    return f"{m.group('stem')}_date".lower() in {c.lower() for c in sibling_columns}


def column_role(name: str, ch_type: str, entity_key: set[str],
                time_column: str | None, sibling_columns: set[str] = frozenset()) -> str:
    low = name.lower()
    if low in META_COLUMNS:
        return "meta"
    if low in entity_key:
        return "key"
    if is_time_of_day(name, ch_type, sibling_columns):
        return "time"
    if low == (time_column or "") or low in TIME_NAMES or ch_type.startswith(("Date", "Nullable(Date")):
        return "time"
    if MEASURE_RE.search(low) or _NUMERIC_TYPE_RE.match(ch_type):
        return "measure"
    return "dimension"


def cast_hint_for(name: str, ch_type: str, role: str,
                  sibling_columns: set[str] = frozenset()) -> str | None:
    """How to turn a text column into something ClickHouse can compute with.

    Two cases, both real in this schema:

    * A measure stored as text -- `toFloat64OrNull(...)`. This generalises the
      `pick_qty` defect: the writer types unmapped event fields as String, so any
      future mistyped quantity is covered without anyone spotting it by hand.
    * A clock time stored as text beside its date -- combine the two, because a
      question about "tasks completed after 14:00" needs a timestamp, and a naive
      numeric cast of '08:46:59' yields NULL.
    """
    m = _TIME_OF_DAY_RE.match(name)
    if m and is_time_of_day(name, ch_type, sibling_columns):
        date_col = f"{m.group('stem')}_date"
        return f"parseDateTimeBestEffortOrNull(concat(toString({date_col}), ' ', {name}))"
    if role == "measure" and "String" in ch_type:
        return f"toFloat64OrNull({name})"
    return None


def preferred_view_for(database: str, name: str, all_names: set[str]) -> str | None:
    if name.endswith("_current"):
        cand = f"v_{name[: -len('_current')]}"
    elif name.endswith("_raw"):
        cand = f"vh_{name[: -len('_raw')]}"
    else:
        return None
    return f"{database}.{cand}" if cand in all_names else None


def build_search_text(*parts) -> str:
    joined = " ".join(str(p) for p in parts if p)
    # split identifiers so `perform_a_pick_raw` also matches a question about "pick"
    return re.sub(r"[_.]+", " ", joined).lower()


GRAIN_BY_KIND = {
    "event_raw": "one row per event (append-only history)",
    "event_current": "latest row per entity key",
    "master_raw": "one row per change (append-only history)",
    "master_current": "latest row per primary key",
    "master_view": "read-optimised view; dedup and is_deleted already applied",
    "batch": "one row per source record, refreshed on a schedule",
}
