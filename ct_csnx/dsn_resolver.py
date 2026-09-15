"""Resolve the DB2 DSN from a named connection in ct-api, with env fallback."""
import logging

import requests

logger = logging.getLogger(__name__)


def _build_dsn(params: dict, secrets: dict) -> str:
    return (
        f"DATABASE={params.get('database','')};HOSTNAME={params.get('host','')};"
        f"PORT={params.get('port','')};PROTOCOL=TCPIP;"
        f"UID={params.get('user','')};PWD={secrets.get('password','')}"
    )


def resolve_db2_dsn(config) -> str:
    if not getattr(config, "source_connection", ""):
        return config.db2_dsn
    url = f"{config.ct_api_url.rstrip('/')}/connections/by-name/{config.source_connection}/resolved"
    try:
        resp = requests.get(url, headers={"X-Internal-Token": config.internal_token}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("conn_type") != "db2":
            logger.warning("Connection %s is not db2; using env DB2_DSN", config.source_connection)
            return config.db2_dsn
        return _build_dsn(data.get("params", {}), data.get("secrets", {}))
    except Exception:
        logger.warning("Could not resolve connection %s; using env DB2_DSN", config.source_connection, exc_info=True)
        return config.db2_dsn
