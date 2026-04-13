"""Loads accumulator configs from the CT Config API and builds an event_type index."""

import logging
import time
import threading
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)


@dataclass
class AccumulatorMapping:
    accumulator_id: str
    accumulator_type: str  # COUNT, SUM, AVG, MIN, MAX, LAST, DISTINCT
    field: str  # which field to extract from the event data
    filter_expr: str = ""
    group_by: list[str] = field(default_factory=list)


# event_type -> list of AccumulatorMapping
AccumulatorIndex = dict[str, list[AccumulatorMapping]]


def _build_index(accumulators: list[dict]) -> AccumulatorIndex:
    """Build an index from event_type to accumulator mappings."""
    index: AccumulatorIndex = {}
    for acc in accumulators:
        for source in acc.get("event_sources", []):
            event_type = source["event_type"]
            mapping = AccumulatorMapping(
                accumulator_id=acc["id"],
                accumulator_type=acc["type"],
                field=source["field"],
                filter_expr=acc.get("filter", ""),
                group_by=acc.get("group_by", []),
            )
            index.setdefault(event_type, []).append(mapping)
    return index


class AccumulatorLoader:
    """Fetches accumulator configs from the API and maintains an event_type index."""

    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._index: AccumulatorIndex = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def refresh(self) -> None:
        """Fetch accumulators from the API and rebuild the index."""
        url = f"{self._api_url}/accumulators"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            index = _build_index(data)

            with self._lock:
                self._index = index
                self._last_refresh = time.monotonic()

            total_mappings = sum(len(v) for v in index.values())
            logger.info(
                "Loaded %d accumulators (%d event_type mappings)",
                len(data), total_mappings,
            )
        except Exception:
            logger.exception("Failed to refresh accumulators from %s", url)

    def refresh_if_stale(self) -> None:
        """Refresh if the configured interval has elapsed."""
        if time.monotonic() - self._last_refresh >= self._refresh_interval_s:
            self.refresh()

    def lookup(self, event_type: str) -> list[AccumulatorMapping]:
        """Look up accumulator mappings for a given event_type."""
        self.refresh_if_stale()
        with self._lock:
            return self._index.get(event_type, [])
