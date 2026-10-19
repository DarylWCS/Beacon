"""ClickHouse connections for ct-odata. Adapted from ct_query/chclient.py.

Two instances, resolved from ct-api:
  data  -- /connections/for-odata/resolved: the reader account registered to one tenant.
           No fallback: without it ct-odata serves no data rather than read as anyone else.
  audit -- /connections/for-query/resolved: where ct_query also writes api_audit_log;
           falls back to the CLICKHOUSE_* env values, as ct_query does.
The data target is re-resolved on the settings refresh, so a newly designated
connection is picked up without a restart.
"""

import logging
import threading

import requests

logger = logging.getLogger(__name__)


class ChUnavailable(RuntimeError):
    """No usable ClickHouse target (no OData connection designated, or ct-api down)."""


def _as_int(value, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _as_bool(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def params_from_resolved(data: dict) -> dict | None:
    """clickhouse_connect.get_client kwargs from a resolved-connection payload,
    or None when it isn't a usable clickhouse connection."""
    if data.get("conn_type") != "clickhouse":
        return None
    p = data.get("params", {}) or {}
    s = data.get("secrets", {}) or {}
    return {
        "host": p.get("host", ""),
        "port": _as_int(p.get("port"), 8443),
        "username": p.get("user", ""),
        "password": s.get("password", ""),
        "database": p.get("database", "ct_reporting"),
        "secure": _as_bool(p.get("secure"), True),
    }


class ChClient:
    def __init__(self, cfg, endpoint: str, env_fallback: bool):
        self._cfg = cfg
        self._endpoint = endpoint          # "for-odata" | "for-query"
        self._env_fallback = env_fallback
        self._params: dict | None = None
        self._client = None
        self._lock = threading.Lock()

    def _env_params(self) -> dict:
        return {
            "host": self._cfg.clickhouse_host, "port": self._cfg.clickhouse_port,
            "username": self._cfg.clickhouse_user, "password": self._cfg.clickhouse_password,
            "database": self._cfg.clickhouse_database, "secure": self._cfg.clickhouse_secure,
        }

    def resolve(self) -> None:
        """Ask ct-api for the target; keep the current one if ct-api cannot answer."""
        url = f"{self._cfg.ct_api_url.rstrip('/')}/connections/{self._endpoint}/resolved"
        params = None
        try:
            resp = requests.get(url, headers={"X-Internal-Token": self._cfg.internal_token},
                                timeout=10)
            if resp.status_code == 200:
                params = params_from_resolved(resp.json())
            elif resp.status_code == 404:
                params = {}                 # definitely none designated
            else:
                logger.warning("%s: ct-api answered %s", url, resp.status_code)
        except Exception:
            logger.warning("Could not resolve %s; keeping the current target", url, exc_info=True)
        if params is None:
            if self._params is None and self._env_fallback:
                params = self._env_params()
            else:
                return
        if params == {}:
            params = self._env_params() if self._env_fallback else None
        with self._lock:
            if params != self._params:
                if params:
                    logger.info("ClickHouse %s target: host=%s db=%s user=%s", self._endpoint,
                                params["host"], params["database"], params["username"])
                else:
                    logger.warning("No ClickHouse %s target designated", self._endpoint)
                self._params, self._client = params, None

    def _get(self):
        with self._lock:
            if self._client is None:
                if not self._params:
                    raise ChUnavailable(f"no ClickHouse connection designated ({self._endpoint})")
                import clickhouse_connect
                self._client = clickhouse_connect.get_client(
                    **self._params,
                    settings={"max_execution_time": self._cfg.query_timeout_s},
                )
            return self._client

    @property
    def available(self) -> bool:
        return bool(self._params)

    @property
    def database(self) -> str:
        return (self._params or {}).get("database", "")

    @property
    def username(self) -> str | None:
        return (self._params or {}).get("username")

    def query(self, sql: str, params: dict | None = None):
        return self._get().query(sql, parameters=params or {})

    def command(self, sql: str):
        return self._get().command(sql)

    def insert(self, table: str, rows: list, column_names: list):
        return self._get().insert(table, rows, column_names=column_names)

    def ping(self) -> bool:
        try:
            return self._get().ping()
        except Exception:
            return False

    def describe_target(self) -> dict | None:
        if not self._params:
            return None
        return {"host": self._params["host"], "database": self._params["database"],
                "username": self._params["username"], "secure": self._params["secure"]}
