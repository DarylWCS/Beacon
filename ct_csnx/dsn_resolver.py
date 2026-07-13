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
    env_dsn = getattr(config, "db2_dsn", "") or ""
    if not getattr(config, "source_connection", ""):
        return env_dsn

    url = f"{config.ct_api_url.rstrip('/')}/connections/by-name/{config.source_connection}/resolved"
    try:
        resp = requests.get(url, headers={"X-Internal-Token": config.internal_token}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if data.get("conn_type") == "db2":
            return _build_dsn(data.get("params", {}), data.get("secrets", {}))
        logger.warning("Connection %s is not db2; falling back to env DB2_DSN", config.source_connection)
    except Exception:
        logger.warning("Could not resolve connection %s; falling back to env DB2_DSN",
                       config.source_connection, exc_info=True)

    # Only fall back to the env DSN when it is actually set. Returning an empty
    # string here would produce an opaque ibm_db.connect("") failure downstream;
    # raise a clear error instead so the caller can retry / surface the cause.
    if env_dsn:
        return env_dsn
    raise RuntimeError(
        f"Could not resolve DB2 connection {config.source_connection!r} and no DB2_DSN fallback is set"
    )
