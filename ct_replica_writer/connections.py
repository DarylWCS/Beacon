"""Resolve a feed's ClickHouse connection from ct-api.

A cdc feed names its target connection in the Config UI, the same field ct-batch
already honours when it seeds the table. Until this module existed the writers
ignored it and used their own CLICKHOUSE_* environment for every feed, so the
seed and the live change rows for one table could land in different servers.

Mirrors ct_batch/connection_client.py and ct_batch/conn_config.py -- each service is
its own Docker build context, so shared code is duplicated (cf. slug() in ct_router
and ct_writer). Keep them in step.
"""

import logging
import threading
import time

import requests

logger = logging.getLogger(__name__)


def _as_int(value, default: int) -> int:
    """A cleared UI field arrives as '' and must not raise."""
    if value is None or value == "":
        return default
    return int(value)


def _as_bool(value, default: bool) -> bool:
    """JSON booleans pass through; 'false'/'0' are honoured, which plain bool() is not."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class ClickHouseTarget:
    """The connection details a sink needs, from either source.

    Equality is by value so the sink can cache one client per distinct target and
    notice when a connection is edited in the UI.
    """

    __slots__ = ("host", "port", "user", "password", "secure")

    def __init__(self, host: str, port: int, user: str, password: str, secure: bool):
        self.host, self.port, self.user, self.password, self.secure = host, port, user, password, secure

    @classmethod
    def from_config(cls, cfg) -> "ClickHouseTarget":
        return cls(cfg.clickhouse_host, cfg.clickhouse_port, cfg.clickhouse_user,
                   cfg.clickhouse_password, cfg.clickhouse_secure)

    @classmethod
    def from_resolved(cls, resolved: dict, cfg) -> "ClickHouseTarget":
        """A resolved connection, falling back per field to the env config.

        The connection's `database` is deliberately ignored: a replica feed's database
        is its `target_schema`, which is what both writers and ct-batch already use.
        """
        p = resolved.get("params", {}) or {}
        s = resolved.get("secrets", {}) or {}
        return cls(
            host=p.get("host") or cfg.clickhouse_host,
            port=_as_int(p.get("port"), cfg.clickhouse_port),
            user=p.get("user") or cfg.clickhouse_user,
            password=s.get("password") or cfg.clickhouse_password,
            secure=_as_bool(p.get("secure"), cfg.clickhouse_secure),
        )

    @property
    def key(self) -> tuple:
        return (self.host, self.port, self.user, self.password, self.secure)

    def __eq__(self, other) -> bool:
        return isinstance(other, ClickHouseTarget) and self.key == other.key

    def __hash__(self) -> int:
        return hash(self.key)

    def __repr__(self) -> str:   # password never printed
        return f"ClickHouseTarget({self.user}@{self.host}:{self.port} secure={self.secure})"


class ConnectionClient:
    """Fetches decrypted connections from ct-api, with a short TTL cache."""

    def __init__(self, api_url: str, internal_token: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._token = internal_token
        self._ttl = refresh_interval_s
        self._cache: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def resolve(self, conn_id: str) -> dict | None:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(conn_id)
            if hit and now - hit[0] < self._ttl:
                return hit[1]
        try:
            resp = requests.get(
                f"{self._api_url}/connections/{conn_id}/resolved",
                headers={"X-Internal-Token": self._token},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            logger.exception("Could not resolve connection %s", conn_id)
            # Serve stale rather than silently writing somewhere else: a connection that
            # resolved a minute ago is a better answer than the environment default,
            # which may be a different server entirely.
            return hit[1] if hit else None
        with self._lock:
            self._cache[conn_id] = (now, data)
        return data


def target_for(feed, client: "ConnectionClient | None", cfg) -> ClickHouseTarget | None:
    """Where this feed's rows belong.

    Returns None when the feed names a connection that cannot be resolved -- the caller
    skips the feed rather than falling back, because the environment default may point
    at a different server and a silent wrong destination is worse than a stalled feed.
    """
    if not feed.target_connection_id:
        return ClickHouseTarget.from_config(cfg)
    if client is None:
        logger.error(
            "Feed '%s' names connection %s but no CT_INTERNAL_TOKEN is configured",
            feed.name, feed.target_connection_id,
        )
        return None
    resolved = client.resolve(feed.target_connection_id)
    if resolved is None:
        return None
    return ClickHouseTarget.from_resolved(resolved, cfg)
