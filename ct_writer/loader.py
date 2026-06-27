"""Loads event types (with fields) from the CT Config API."""

import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)


def parse_event_types(data: list[dict]) -> dict[str, list[dict]]:
    """Index the /event-types response by name -> fields."""
    return {et["name"]: et.get("fields", []) for et in data}


class EventTypeLoader:
    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._types: dict[str, list[dict]] = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, list[dict]]:
        url = f"{self._api_url}/event-types"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        return parse_event_types(resp.json())

    def refresh(self) -> None:
        try:
            types = self.fetch()
            with self._lock:
                self._types = types
                self._last_refresh = time.monotonic()
            logger.info("Loaded %d event types", len(types))
        except Exception:
            logger.exception("Failed to refresh event types from %s", self._api_url)

    def snapshot(self) -> dict[str, list[dict]]:
        with self._lock:
            return dict(self._types)
