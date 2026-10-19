"""ct-odata's settings from ct-api's internal /odata/resolved, polled every minute.

Holds the tenant (the one the data connection's user is registered to read), the
exposed views (odata_views) and every measure's key. A failed poll keeps the last good
answer, as the client registry does; before the first answer the tenant is unset, so
no data is served.
"""

import logging
import threading

import requests

logger = logging.getLogger(__name__)

NOT_LOADED = "settings not loaded from ct-api yet"


class Settings:
    def __init__(self, cfg, data_ch=None):
        self._cfg = cfg
        self._data_ch = data_ch          # re-resolved with each refresh
        self._lock = threading.Lock()
        self._data: dict | None = None

    def fetch(self) -> dict:
        url = f"{self._cfg.ct_api_url.rstrip('/')}/odata/resolved"
        resp = requests.get(url, headers={"X-Internal-Token": self._cfg.internal_token}, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def refresh(self) -> None:
        if self._data_ch is not None:
            self._data_ch.resolve()
        try:
            data = self.fetch()
        except Exception:
            logger.exception("Failed to refresh OData settings; keeping the last good set")
            return
        with self._lock:
            self._data = data
        if data.get("tenant_problem"):
            logger.warning("OData serves no data: %s", data["tenant_problem"])

    def load(self, data: dict) -> None:
        """Set the answer directly (tests)."""
        with self._lock:
            self._data = data

    def _get(self, key, default=None):
        with self._lock:
            return (self._data or {}).get(key, default)

    @property
    def loaded(self) -> bool:
        with self._lock:
            return self._data is not None

    @property
    def tenant_id(self) -> int | None:
        return self._get("tenant_id")

    @property
    def tenant_problem(self) -> str | None:
        if not self.loaded:
            return NOT_LOADED
        tid, problem = self._get("tenant_id"), self._get("tenant_problem")
        if tid is None and not problem:
            return "ct-api reported no tenant"
        return problem

    @property
    def clickhouse_user(self) -> str | None:
        return self._get("clickhouse_user")

    @property
    def tenant_tz(self) -> str:
        return self._get("tenant_tz") or "UTC"

    @property
    def views(self) -> dict[str, dict]:
        """Enabled odata_views rows by view name."""
        return {v["view"]: v for v in self._get("views", []) if v.get("enabled")}

    @property
    def all_views(self) -> list[dict]:
        return list(self._get("views", []))

    @property
    def measures(self) -> dict[str, dict]:
        """Measures by kv_ view name."""
        return {m["view"]: m for m in self._get("measures", [])}

    def start(self) -> None:
        self.refresh()

        def loop():
            import time
            while True:
                time.sleep(self._cfg.settings_refresh_interval_s)
                self.refresh()
        threading.Thread(target=loop, daemon=True, name="odata-settings").start()
