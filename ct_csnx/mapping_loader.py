"""Loads CDC mappings from the CT Config API and builds a lookup index."""

import logging
import time
import threading
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)


@dataclass
class FieldMapping:
    source_column: str
    target_field: str
    transform: str | None = None


@dataclass
class CDCMapping:
    id: str
    name: str
    source_table: str
    source_schema: str
    operations: list[str]
    event_type: str
    field_mappings: list[FieldMapping]
    active: bool = True


# Lookup key: (schema, table, operation) -> list of matching mappings
LookupIndex = dict[tuple[str, str, str], list[CDCMapping]]


def _build_index(mappings: list[CDCMapping]) -> LookupIndex:
    """Build a lookup index from (schema, table, operation) to mappings."""
    index: LookupIndex = {}
    for m in mappings:
        for op in m.operations:
            key = (m.source_schema.upper(), m.source_table.upper(), op.upper())
            index.setdefault(key, []).append(m)
    return index


def _parse_mappings(data: list[dict]) -> list[CDCMapping]:
    """Parse API response into CDCMapping objects."""
    mappings = []
    for item in data:
        fms = [
            FieldMapping(
                source_column=fm["source_column"],
                target_field=fm["target_field"],
                transform=fm.get("transform"),
            )
            for fm in item.get("field_mappings", [])
        ]
        mappings.append(CDCMapping(
            id=item["id"],
            name=item["name"],
            source_table=item["source_table"],
            source_schema=item["source_schema"],
            operations=item["operations"],
            event_type=item["event_type"],
            field_mappings=fms,
            active=item.get("active", True),
        ))
    return mappings


class MappingLoader:
    """Fetches active CDC mappings from the API and maintains a lookup index."""

    def __init__(self, api_url: str, refresh_interval_s: int = 60):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._index: LookupIndex = {}
        self._mappings: list[CDCMapping] = []
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def refresh(self) -> None:
        """Fetch mappings from the API and rebuild the index."""
        url = f"{self._api_url}/cdc-mappings?active=true"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            mappings = _parse_mappings(data)
            index = _build_index(mappings)

            with self._lock:
                self._mappings = mappings
                self._index = index
                self._last_refresh = time.monotonic()

            logger.info("Loaded %d active CDC mappings (%d index entries)", len(mappings), len(index))
        except Exception:
            logger.exception("Failed to refresh CDC mappings from %s", url)

    def refresh_if_stale(self) -> None:
        """Refresh if the configured interval has elapsed."""
        if time.monotonic() - self._last_refresh >= self._refresh_interval_s:
            self.refresh()

    def lookup(self, schema: str, table: str, operation: str) -> list[CDCMapping]:
        """Look up mappings for a given schema, table, and operation."""
        self.refresh_if_stale()
        with self._lock:
            key = (schema.upper(), table.upper(), operation.upper())
            return self._index.get(key, [])

    @property
    def mappings(self) -> list[CDCMapping]:
        with self._lock:
            return list(self._mappings)
