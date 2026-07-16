"""ClickHouse target resolution and query wrapper for ct-query.

Resolution order (once, at startup): ct-api /connections/for-query/resolved
(the UI-designated read-only query connection, falling back server-side to the
event connection) -> CLICKHOUSE_* env values. Mirrors ct_writer/event_conn.py.
"""

import logging

import requests

logger = logging.getLogger(__name__)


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
        "database": p.get("database", "ct_events"),
        "secure": _as_bool(p.get("secure"), True),
    }


class ChClient:
    def __init__(self, cfg):
        self._cfg = cfg
        self._params: dict | None = None
        self._client = None

    def resolve(self) -> None:
        url = f"{self._cfg.ct_api_url.rstrip('/')}/connections/for-query/resolved"
        try:
            resp = requests.get(url, headers={"X-Internal-Token": self._cfg.internal_token},
                                timeout=10)
            if resp.status_code == 200:
                params = params_from_resolved(resp.json())
                if params:
                    self._params = params
                    logger.info("Resolved query ClickHouse connection host=%s db=%s",
                                params["host"], params["database"])
                    return
            logger.info("No designated query connection (status %s); using env config",
                        resp.status_code)
        except Exception:
            logger.warning("Could not resolve query connection at %s; using env config",
                           url, exc_info=True)
        self._params = {
            "host": self._cfg.clickhouse_host, "port": self._cfg.clickhouse_port,
            "username": self._cfg.clickhouse_user, "password": self._cfg.clickhouse_password,
            "database": self._cfg.clickhouse_database, "secure": self._cfg.clickhouse_secure,
        }

    def _get(self):
        if self._client is None:
            import clickhouse_connect
            if self._params is None:
                self.resolve()
            self._client = clickhouse_connect.get_client(
                **self._params,
                settings={"max_execution_time": self._cfg.query_timeout_s},
            )
        return self._client

    @property
    def database(self) -> str:
        if self._params is None:
            self.resolve()
        return self._params["database"]

    def query(self, sql: str, params: dict | None = None):
        return self._get().query(sql, parameters=params or {})

    def raw_stream(self, sql: str, params: dict | None = None, fmt: str = "CSVWithNames"):
        return self._get().raw_stream(sql, parameters=params or {}, fmt=fmt)

    def command(self, sql: str):
        return self._get().command(sql)

    def insert(self, table: str, rows: list, column_names: list):
        return self._get().insert(table, rows, column_names=column_names)

    def ping(self) -> bool:
        try:
            return self._get().ping()
        except Exception:
            return False

    def describe_target(self) -> dict:
        if self._params is None:
            self.resolve()
        return {"host": self._params["host"], "database": self._params["database"],
                "username": self._params["username"], "secure": self._params["secure"]}
