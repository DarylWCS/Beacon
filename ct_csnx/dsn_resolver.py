"""Resolve the DB2 DSN for the CDC poller, preferring what is configured in the UI.

Order, highest first:

  1. The connection chosen on the Connections screen (app_settings.cdc_source_connection_id),
     fetched via ct-api's /connections/for-cdc-source/resolved.
  2. CDC_SOURCE_CONNECTION -- a connection looked up by *name*. Kept for anyone already
     using it; the by-id route above is preferred because a name in a URL path is
     fragile and connection names are immutable precisely to protect this lookup.
  3. DB2_DSN from the environment.

Every step falls through on failure, so a Config API that is down or a connection that
is misconfigured costs the UI-chosen value, not the service: it carries on with the
environment DSN exactly as it did before any of this existed.
"""

import logging

import requests

logger = logging.getLogger(__name__)


def _build_dsn(params: dict, secrets: dict) -> str:
    return (
        f"DATABASE={params.get('database','')};HOSTNAME={params.get('host','')};"
        f"PORT={params.get('port','')};PROTOCOL=TCPIP;"
        f"UID={params.get('user','')};PWD={secrets.get('password','')}"
    )


def _fetch(config, path: str) -> dict | None:
    url = f"{config.ct_api_url.rstrip('/')}{path}"
    try:
        resp = requests.get(url, headers={"X-Internal-Token": config.internal_token}, timeout=10)
        if resp.status_code == 404:
            return None          # nothing chosen -- an ordinary state, not an error
        resp.raise_for_status()
        return resp.json()
    except Exception:
        logger.warning("Could not resolve DB2 connection at %s", path, exc_info=True)
        return None


def _dsn_from(data: dict | None, what: str) -> str | None:
    if not data:
        return None
    if data.get("conn_type") != "db2":
        logger.warning("%s is not a db2 connection; ignoring it", what)
        return None
    params = data.get("params", {})
    logger.info(
        "Using the DB2 connection chosen in the UI: %s@%s:%s/%s",
        params.get("user"), params.get("host"), params.get("port"), params.get("database"),
    )
    return _build_dsn(params, data.get("secrets", {}))


def resolve_db2_dsn(config) -> str:
    env_dsn = getattr(config, "db2_dsn", "") or ""

    dsn = _dsn_from(_fetch(config, "/connections/for-cdc-source/resolved"), "The chosen cdc source")
    if dsn:
        return dsn

    by_name = getattr(config, "source_connection", "") or ""
    if by_name:
        dsn = _dsn_from(
            _fetch(config, f"/connections/by-name/{by_name}/resolved"),
            f"Connection {by_name!r}",
        )
        if dsn:
            return dsn

    # Only fall back to the env DSN when it is actually set. Returning an empty
    # string here would produce an opaque ibm_db.connect("") failure downstream;
    # raise a clear error instead so the caller can retry / surface the cause.
    if env_dsn:
        logger.info("No usable DB2 connection configured in the UI; using DB2_DSN")
        return env_dsn
    raise RuntimeError(
        "No DB2 connection is chosen on the Connections screen, CDC_SOURCE_CONNECTION "
        "is unset or unusable, and there is no DB2_DSN fallback"
    )
