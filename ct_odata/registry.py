"""Fetches enabled API clients from ct-api and indexes them by key hash.

Copied from ct_query/registry.py (each service builds from its own folder); keep
the two in step.

Mirrors ct_writer/loader.py: thread-safe snapshot semantics, refresh failures
keep the last good set (so a ct-api blip never locks every client out).
"""

import logging
import threading

import requests

logger = logging.getLogger(__name__)


def parse_clients(data: list[dict]) -> dict[str, dict]:
    return {c["key_hash"]: c for c in data}


class ClientRegistry:
    def __init__(self, cfg):
        self._cfg = cfg
        self._by_hash: dict[str, dict] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, dict]:
        url = f"{self._cfg.ct_api_url.rstrip('/')}/api-clients/resolved"
        resp = requests.get(url, headers={"X-Internal-Token": self._cfg.internal_token},
                            timeout=10)
        resp.raise_for_status()
        return parse_clients(resp.json())

    def refresh(self) -> None:
        try:
            clients = self.fetch()
            with self._lock:
                self._by_hash = clients
            logger.info("Loaded %d API clients", len(clients))
        except Exception:
            logger.exception("Failed to refresh API clients; keeping last good set")

    def lookup(self, key_hash: str) -> dict | None:
        with self._lock:
            return self._by_hash.get(key_hash)

    def all(self) -> list[dict]:
        with self._lock:
            return list(self._by_hash.values())

    def count(self) -> int:
        with self._lock:
            return len(self._by_hash)

    def start(self) -> None:
        self.refresh()
        def loop():
            import time
            while True:
                time.sleep(self._cfg.client_refresh_interval_s)
                self.refresh()
        threading.Thread(target=loop, daemon=True, name="client-registry").start()
