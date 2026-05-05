"""Loads entity_trackers from the CT Config API and builds an event_type routing index.

The index maps event_type → list of TrackerBinding, where each binding contains
everything the rule engine needs to apply that event to one tracker's entity row.
"""

import logging
import time
import threading
from dataclasses import dataclass, field
from typing import Any

import requests

logger = logging.getLogger(__name__)


@dataclass
class ColumnRuleSource:
    kind: str  # "literal" | "event_field" | "event_timestamp"
    field: str | None = None
    value: Any = None


@dataclass
class ColumnRule:
    event_type: str
    op: str  # "set" | "set_first" | "increment" | "max" | "min"
    source: ColumnRuleSource


@dataclass
class EntityColumn:
    name: str
    type: str  # "string" | "integer" | "decimal" | "timestamp" | "boolean"
    description: str = ""
    rules: list[ColumnRule] = field(default_factory=list)


@dataclass
class TrackerBinding:
    """Everything needed to dispatch one event to one tracker."""
    tracker_id: str
    # Composite key configuration. Backwards-compatible: if the API returns
    # a non-empty key_fields, use that; otherwise wrap the legacy key_field.
    key_fields: list[str]
    key_separator: str
    columns_by_name: dict[str, EntityColumn]
    # The (column_name, rule) pairs that fire on a particular event_type.
    # Built per event_type at index time.
    rules_for_event: list[tuple[str, ColumnRule]] = field(default_factory=list)


# event_type -> list of TrackerBinding
TrackerIndex = dict[str, list[TrackerBinding]]


def _parse_column(c: dict) -> EntityColumn:
    rules = [
        ColumnRule(
            event_type=r["event_type"],
            op=r["op"],
            source=ColumnRuleSource(
                kind=r["source"]["kind"],
                field=r["source"].get("field"),
                value=r["source"].get("value"),
            ),
        )
        for r in c.get("rules", [])
    ]
    return EntityColumn(
        name=c["name"],
        type=c["type"],
        description=c.get("description", ""),
        rules=rules,
    )


def _build_index(trackers: list[dict]) -> TrackerIndex:
    index: TrackerIndex = {}
    for t in trackers:
        if not t.get("active", True):
            continue
        columns = [_parse_column(c) for c in t.get("columns", [])]
        if not columns:
            continue  # tracker has no columns => nothing to do
        columns_by_name = {c.name: c for c in columns}

        # Build per-event-type rule lists for this tracker
        rules_by_event: dict[str, list[tuple[str, ColumnRule]]] = {}
        for col in columns:
            for rule in col.rules:
                rules_by_event.setdefault(rule.event_type, []).append((col.name, rule))

        # Resolve key_fields with backwards-compat fallback to legacy single key_field
        api_key_fields = t.get("key_fields") or []
        if not api_key_fields and t.get("key_field"):
            api_key_fields = [t["key_field"]]
        key_separator = t.get("key_separator") or ":"

        for event_type, pairs in rules_by_event.items():
            binding = TrackerBinding(
                tracker_id=t["id"],
                key_fields=list(api_key_fields),
                key_separator=key_separator,
                columns_by_name=columns_by_name,
                rules_for_event=pairs,
            )
            index.setdefault(event_type, []).append(binding)
    return index


class TrackerLoader:
    """Fetches entity_trackers from the API and maintains a routing index."""

    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._index: TrackerIndex = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def refresh(self) -> None:
        url = f"{self._api_url}/entity-trackers?active=true"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            index = _build_index(data)
            with self._lock:
                self._index = index
                self._last_refresh = time.monotonic()
            total_bindings = sum(len(v) for v in index.values())
            logger.info(
                "Loaded %d active trackers (%d event_type bindings)",
                len(data), total_bindings,
            )
        except Exception:
            logger.exception("Failed to refresh trackers from %s", url)

    def refresh_if_stale(self) -> None:
        if time.monotonic() - self._last_refresh >= self._refresh_interval_s:
            self.refresh()

    def lookup(self, event_type: str) -> list[TrackerBinding]:
        self.refresh_if_stale()
        with self._lock:
            return self._index.get(event_type, [])
