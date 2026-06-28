"""Loads event types (with fields and current-table config) from the CT Config API."""

import logging
import threading

import requests

logger = logging.getLogger(__name__)


def parse_event_types(data: list[dict]) -> dict[str, dict]:
    """Index the /event-types response by name -> per-type config."""
    out: dict[str, dict] = {}
    for et in data:
        out[et["name"]] = {
            "fields": et.get("fields", []),
            "enable_current_table": et.get("enable_current_table", False),
            "current_entity_key": et.get("current_entity_key", []),
            "current_version_field": et.get("current_version_field"),
        }
    return out


class EventTypeLoader:
    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._types: dict[str, dict] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, dict]:
        url = f"{self._api_url}/event-types"
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        return parse_event_types(resp.json())

    def refresh(self) -> None:
        try:
            types = self.fetch()
            with self._lock:
                self._types = types
            logger.info("Loaded %d event types", len(types))
        except Exception:
            logger.exception("Failed to refresh event types from %s", self._api_url)

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return dict(self._types)
