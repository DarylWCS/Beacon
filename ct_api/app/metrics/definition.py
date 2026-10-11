"""Rules about a measure definition that more than one module needs.

The schemas validate with them, ddl.py generates SQL from them, the routes decide
version bumps with them. Keeping them here stops those three drifting apart.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from app.metrics.sql import slug

MEASURE_TYPES = ("COUNT", "SUM", "AVG", "MIN", "MAX", "LAST", "DISTINCT")
# Aggregates that need a numeric value column. DISTINCT takes any type; COUNT takes none.
NUMERIC_TYPES = ("SUM", "AVG", "MIN", "MAX", "LAST")
DETAIL_LEVELS = ("1m", "15m", "1h", "1d")
DETAIL_SECONDS = {"1m": 60, "15m": 900, "1h": 3600, "1d": 86400}

ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
CONFORMED_RE = re.compile(r"^[a-z][a-z0-9_]*$")

# Column names every kv_ view may carry for itself. A breakdown cannot take one.
RESERVED_COLUMNS = frozenset({
    "bucket", "bucket_date", "warehouse_key", "total", "n", "lo", "hi",
    "distinct_key", "last_value", "last_at", "tenant_id", "company_code", "_boundary",
})

# Every kv_ view carries these, taken from the source rows (tenancy spec D3). A card may
# group or filter by company_code on any metric; an explicit company_code breakdown is
# dropped as redundant.
IMPLIED_BREAKDOWNS = ("company_code",)

# warehouse_key = company|facility|warehouse. company_code is always there, so a measure
# needs only these two breakdowns to carry the key.
WAREHOUSE_PARTS = ("facility_code", "warehouse_code")

# A save that changes any of these changes the numbers, so it bumps definition_version.
MEASURE_NUMBER_FIELDS = frozenset({
    "type", "source_kind", "event_sources", "source_view", "value_column",
    "time_column", "filter", "is_snapshot",
})
METRIC_NUMBER_FIELDS = frozenset({"formula"})


@dataclass(frozen=True)
class Breakdown:
    field: str      # source column (slugged for event sources)
    as_: str        # conformed name in the kv_ view


def normalise_breakdowns(group_by: list | None, *, slug_fields: bool) -> list[Breakdown]:
    """Read the stored group_by list: entries are {"field", "as"} dicts or plain strings.

    Event fields are display names ("Pick Qty") and are slugged to the ClickHouse
    column; view columns are already column names and are kept as written.
    """
    out: list[Breakdown] = []
    for entry in group_by or []:
        if isinstance(entry, str):
            field, as_ = entry, None
        else:
            field, as_ = entry.get("field", ""), entry.get("as") or entry.get("as_")
        column = slug(field) if slug_fields else field
        name = as_ or slug(field)
        if name in IMPLIED_BREAKDOWNS:
            continue
        out.append(Breakdown(field=column, as_=name))
    return out


def breakdown_names(group_by: list | None, *, slug_fields: bool) -> set[str]:
    """Every name a card may group or filter a measure by: its breakdowns plus the
    implied company_code."""
    return {b.as_ for b in normalise_breakdowns(group_by, slug_fields=slug_fields)} | set(IMPLIED_BREAKDOWNS)


def bump_version(row, changed: set[str], number_fields: frozenset[str]) -> None:
    """Increment definition_version and stamp changed_at when a number-changing field moved."""
    if changed & number_fields:
        row.definition_version = (row.definition_version or 1) + 1
        row.changed_at = datetime.now(timezone.utc)
