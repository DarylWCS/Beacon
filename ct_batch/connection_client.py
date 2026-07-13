"""Fetches decrypted connections from ct-api's internal /resolved endpoint,
with a short TTL cache so per-run resolution doesn't hammer the API."""
import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)


class ConnectionClient:
    def __init__(self, api_url: str, internal_token: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._token = internal_token
        self._ttl = refresh_interval_s
        self._cache: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def _headers(self) -> dict:
        return {"X-Internal-Token": self._token}

    def _fetch(self, path: str) -> dict | None:
        try:
            resp = requests.get(f"{self._api_url}{path}", headers=self._headers(), timeout=10)
            resp.raise_for_status()
            return resp.json()
        except Exception:
            logger.exception("Failed to resolve connection at %s", path)
            return None

    def resolve(self, conn_id: str) -> dict | None:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(conn_id)
            if hit and now - hit[0] < self._ttl:
                return hit[1]
        data = self._fetch(f"/connections/{conn_id}/resolved")
        if data is not None:
            with self._lock:
                self._cache[conn_id] = (now, data)
        elif hit:
            return hit[1]  # serve stale on failure
        return data

    def resolve_by_name(self, name: str) -> dict | None:
        return self._fetch(f"/connections/by-name/{name}/resolved")
