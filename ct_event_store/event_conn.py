"""Resolve the UI-designated event-store ClickHouse connection from ct-api.

Mirrors ct_csnx/dsn_resolver.py: fetch the token-gated /resolved endpoint and,
on success, overwrite the config's clickhouse_* attributes in place. Any failure
(no api url/token, 404 = not designated, wrong type, ct-api down) leaves the
CLICKHOUSE_* env values untouched.

The connection names the server, not the database. Events always go to the configured
events database (CLICKHOUSE_DATABASE, default ct_events), kept apart from the replica
tables in ct_master even when the designated connection's database is ct_master.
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


def resolve_event_clickhouse(config) -> None:
    api_url = getattr(config, "ct_api_url", "") or ""
    token = getattr(config, "internal_token", "") or ""
    if not api_url or not token:
        return
    url = f"{api_url.rstrip('/')}/connections/for-event-store/resolved"
    try:
        resp = requests.get(url, headers={"X-Internal-Token": token}, timeout=10)
        if resp.status_code == 404:
            logger.info("No event storage connection designated; using env ClickHouse config")
            return
        resp.raise_for_status()
        data = resp.json()
        if data.get("conn_type") != "clickhouse":
            logger.warning("Designated event connection is not clickhouse; using env config")
            return
        p = data.get("params", {}) or {}
        s = data.get("secrets", {}) or {}
        # Compute all values into locals first so any coercion failure leaves
        # the env-derived config fully intact (all-or-nothing).
        host = p.get("host", "")
        port = _as_int(p.get("port"), 8443)
        user = p.get("user", "")
        password = s.get("password", "")
        # The connection's own database is ignored on purpose (see module docstring).
        database = getattr(config, "clickhouse_database", "") or "ct_events"
        secure = _as_bool(p.get("secure"), True)
        config.clickhouse_host = host
        config.clickhouse_port = port
        config.clickhouse_user = user
        config.clickhouse_password = password
        config.clickhouse_database = database
        config.clickhouse_secure = secure
        logger.info(
            "Resolved event ClickHouse connection host=%s db=%s secure=%s",
            config.clickhouse_host, config.clickhouse_database, config.clickhouse_secure,
        )
    except Exception:
        logger.warning("Could not resolve event ClickHouse connection at %s; using env config",
                       url, exc_info=True)
