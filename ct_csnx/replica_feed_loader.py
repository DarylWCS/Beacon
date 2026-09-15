"""Loads batch feeds with load_mode=cdc from the CT Config API.

The poller only needs to know which source tables are replica feeds and which feed
id to stamp on each message; the subscribers own the column mapping.
"""

import logging
import threading
import time
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReplicaFeed:
    id: str
    source_schema: str
    source_table: str


def _parse(items: list[dict]) -> dict[tuple[str, str], ReplicaFeed]:
    out: dict[tuple[str, str], ReplicaFeed] = {}
    for item in items:
        cfg = item.get("source_config") or {}
        schema = str(cfg.get("schema", "")).upper()
        table = str(cfg.get("table", "")).upper()
        if not schema or not table:
            logger.warning("cdc feed %s has no source schema/table; skipping", item.get("id"))
            continue
        key = (schema, table)
        if key in out:
            logger.warning("Two cdc feeds target %s.%s (%s, %s); using the first", schema, table, out[key].id, item["id"])
            continue
        out[key] = ReplicaFeed(id=item["id"], source_schema=schema, source_table=table)
    return out


class ReplicaFeedLoader:
    def __init__(self, api_url: str, refresh_interval_s: int = 60):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._feeds: dict[tuple[str, str], ReplicaFeed] = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def refresh(self) -> None:
        url = f"{self._api_url}/batch-feeds?enabled=true&load_mode=cdc"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            feeds = _parse(resp.json())
            with self._lock:
                self._feeds = feeds
                self._last_refresh = time.monotonic()
            logger.info("Loaded %d enabled cdc replica feeds", len(feeds))
        except Exception:
            logger.exception("Failed to refresh cdc replica feeds from %s", url)

    def refresh_if_stale(self) -> None:
        if time.monotonic() - self._last_refresh >= self._refresh_interval_s:
            self.refresh()

    def lookup(self, schema: str, table: str) -> ReplicaFeed | None:
        with self._lock:
            return self._feeds.get((schema.upper(), table.upper()))

    def tables(self) -> set[tuple[str, str]]:
        with self._lock:
            return set(self._feeds.keys())
