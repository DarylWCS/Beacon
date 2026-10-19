"""Nightly catalogue check: is everything that should be in $metadata there?

Problems it reports (spec "Operations"):
  - the service is serving no data (no tenant: no OData connection, a service account,
    an unregistered reader) or the catalogue has not loaded / last failed to load;
  - a set that was not built: a live kv_ view no measure in ct-api defines, a key that is
    missing or nullable, an enabled odata_views row whose view is gone or whose window
    column is not a date (all of these are in the catalogue's `skipped`);
  - a column dropped from an entity type because its type has no Edm mapping.
ct-odata runs it daily at ODATA_CHECK_AT (tenant time) and posts the result to ct-api,
which raises or clears the Beacon alert `odata-catalog-check`. Run it now with
    docker compose exec ct-odata python check.py
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)


def evaluate(catalog, settings) -> dict:
    problems: list[str] = []
    tenant_problem = settings.tenant_problem if settings else "no settings"
    if tenant_problem:
        problems.append(f"The OData API is serving no data: {tenant_problem}.")
    health = catalog.health() if catalog else {}
    model_loaded = health.get("last_catalog_refresh") is not None
    if not model_loaded:
        problems.append("The OData catalogue has not loaded from ClickHouse.")
    if health.get("catalog_error"):
        problems.append(f"The last catalogue refresh failed: {health['catalog_error']}.")
    for s in health.get("skipped", []):
        problems.append(f"{s['set']} is not served: {s['reason']}.")
    for name, cols in sorted(health.get("dropped_columns", {}).items()):
        problems.append(f"{name} hides column(s) with no OData type: {', '.join(cols)}.")
    return {"ok": not problems, "problems": problems,
            "entity_sets": health.get("entity_sets", 0),
            "tenant_problem": tenant_problem or None,
            "checked_at": datetime.now(timezone.utc).isoformat()}


def report(cfg, result: dict) -> None:
    url = f"{cfg.ct_api_url.rstrip('/')}/odata/check"
    resp = requests.post(url, json=result, headers={"X-Internal-Token": cfg.internal_token}, timeout=10)
    resp.raise_for_status()


def run_check(cfg, catalog, settings) -> dict:
    result = evaluate(catalog, settings)
    try:
        report(cfg, result)
    except Exception:
        logger.exception("Could not report the OData catalogue check to ct-api")
    logger.info("OData catalogue check: %s", "ok" if result["ok"] else result["problems"])
    return result


def seconds_until(run_at: str, tz: str, now: datetime | None = None) -> float:
    """Seconds from `now` to the next `run_at` (HH:MM) in zone `tz` (as ct-api's tenant_check)."""
    hour, minute = (int(x) for x in run_at.split(":"))
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= local:
        target += timedelta(days=1)
    return (target - local).total_seconds()


def start_nightly(cfg, catalog, settings) -> None:
    if not cfg.check_at:
        logger.info("Nightly OData check is off (ODATA_CHECK_AT is blank)")
        return

    def loop():
        while True:
            try:
                wait = seconds_until(cfg.check_at, settings.tenant_tz)
                logger.info("Next OData catalogue check at %s %s (in %.0f min)",
                            cfg.check_at, settings.tenant_tz, wait / 60)
                time.sleep(wait)
                run_check(cfg, catalog, settings)
            except Exception:
                logger.exception("Nightly OData check failed; trying again in an hour")
                time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name="odata-check").start()


def main() -> None:
    """One check now, against the live services (docker compose exec ct-odata python check.py)."""
    import json

    from catalog import ReportingCatalog
    from chclient import ChClient
    from config import Config
    from registry import ClientRegistry
    from settings import Settings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = Config()
    data_ch = ChClient(cfg, "for-odata", env_fallback=False)
    settings = Settings(cfg, data_ch)
    settings.refresh()
    registry = ClientRegistry(cfg)
    registry.refresh()
    catalog = ReportingCatalog(cfg, data_ch, settings, registry)
    catalog.refresh()
    result = run_check(cfg, catalog, settings)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
