"""Nightly tenant isolation check (tenancy phase 4).

Every night (CT_TENANT_CHECK_AT, default 02:30 in the deployment tenant's zone; blank turns
it off) ct-api checks that every table carrying tenant_id has its tenant_scope row policy
and that every reader account is mapped to a tenant. A new replica feed's tables have no
policy until reporting step 70 `policies` runs again, so this is how a gap gets noticed.

A failure raises one Beacon alert, `tenant-scope-check`, refreshed and marked unread on
every failing run; a passing run removes it. The last result is kept in app_settings
(GET /api/v1/tenants/policy-check) and the check can be run now with POST.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import tenant_scope
from app.models.app_setting import AppSetting
from app.models.atlas import Alert, AlertRead

# uvicorn's logger is the one ct-api configures at INFO, so these lines reach docker logs.
log = logging.getLogger("uvicorn.error").getChild("tenant_check")

ALERT_ID = "tenant-scope-check"
RESULT_KEY = "tenant_scope_check"
RUN_AT = os.getenv("CT_TENANT_CHECK_AT", "02:30")


def _query(ch, sql: str) -> list[tuple]:
    return ch(sql, {})


async def run_check(db: AsyncSession, ch) -> dict:
    """Run the check, record the result, and raise or clear the Beacon alert."""
    try:
        rows = [await asyncio.to_thread(_query, ch, sql) for sql in (
            tenant_scope.TENANT_TABLES_SQL, tenant_scope.POLICIES_SQL,
            tenant_scope.READERS_SQL, tenant_scope.MAPPED_SQL)]
        result = tenant_scope.evaluate(*rows)
    except Exception as e:  # noqa: BLE001 -- unreachable ClickHouse is itself a failure
        result = {"ok": False, "error": str(e).splitlines()[0][:500] if str(e) else type(e).__name__,
                  "tables_checked": 0, "missing_policies": [], "unmapped_readers": []}
    result["checked_at"] = datetime.now(timezone.utc).isoformat()
    await _record(db, result)
    await (_clear_alert(db) if result["ok"] else _raise_alert(db, result))
    await db.commit()
    log.info("tenant scope check: %s", "ok" if result["ok"] else result)
    return result


async def last_result(db: AsyncSession) -> dict | None:
    row = await db.get(AppSetting, RESULT_KEY)
    return json.loads(row.value) if row and row.value else None


async def _record(db: AsyncSession, result: dict) -> None:
    row = await db.get(AppSetting, RESULT_KEY)
    if row is None:
        db.add(AppSetting(key=RESULT_KEY, value=json.dumps(result)))
    else:
        row.value = json.dumps(result)


async def _clear_alert(db: AsyncSession) -> None:
    await db.execute(delete(AlertRead).where(AlertRead.alert_id == ALERT_ID))
    await db.execute(delete(Alert).where(Alert.id == ALERT_ID))


async def _raise_alert(db: AsyncSession, result: dict) -> None:
    missing, unmapped = result["missing_policies"], result["unmapped_readers"]
    if result.get("error"):
        title = "Tenant isolation check could not run"
        summary = f"The nightly check could not reach ClickHouse: {result['error']}"
    else:
        parts = []
        if missing:
            parts.append(f"{len(missing)} table(s) carry tenant data with no tenant row policy, so a "
                         f"direct reader of a view over them sees every tenant: {', '.join(missing[:8])}"
                         f"{' …' if len(missing) > 8 else ''}. Run reporting step 70 `policies --apply`.")
        if unmapped:
            parts.append(f"{len(unmapped)} reader account(s) have no tenant and read nothing: "
                         f"{', '.join(unmapped)}. Register them with PUT /api/v1/tenants/readers/<user>.")
        title = "Tenant isolation gap found" if missing else "Reader accounts without a tenant"
        summary = " ".join(parts)
    detail = {"summary": summary,
              "stats": [["Tables checked", str(result["tables_checked"])],
                        ["Without policy", str(len(missing))],
                        ["Unmapped readers", str(len(unmapped))],
                        ["Checked", result["checked_at"][:16].replace("T", " ") + " UTC"]],
              "series": [0, 0], "seriesLabel": "Nightly tenant isolation check",
              "actions": ["Run step 70 policies", "Register reader", "Acknowledge"]}
    # Beacon seeds its starter alerts only into an empty table; seed first, so this alert
    # never stops them appearing on a new database.
    from app.api.routes.atlas_alerts import _ensure_alerts_seeded
    from app.atlas.deps import DEFAULT_USER
    await _ensure_alerts_seeded(db, DEFAULT_USER)
    alert = await db.get(Alert, ALERT_ID)
    if alert is None:
        alert = Alert(id=ALERT_ID, position=-1)
        db.add(alert)
    alert.sev = "high" if (missing or result.get("error")) else "med"
    alert.icon = "alert"
    alert.title = title[:300]
    alert.meta = "Security · ClickHouse"
    alert.time_label = "Nightly check"
    alert.detail = detail
    await db.execute(delete(AlertRead).where(AlertRead.alert_id == ALERT_ID))   # unread again


def seconds_until(run_at: str, tz: str, now: datetime | None = None) -> float:
    """Seconds from `now` to the next `run_at` (HH:MM) in zone `tz`."""
    hour, minute = (int(x) for x in run_at.split(":"))
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= local:
        target += timedelta(days=1)
    return (target - local).total_seconds()


async def nightly_loop(session_factory, ch) -> None:
    """Runs forever inside ct-api; started from the app lifespan."""
    from app.metrics.tz import tenant_tz
    while True:
        try:
            async with session_factory() as db:
                tz = await tenant_tz(db)
            wait = seconds_until(RUN_AT, tz)
            log.info("next tenant scope check at %s %s (in %.0f min)", RUN_AT, tz, wait / 60)
            await asyncio.sleep(wait)
            async with session_factory() as db:
                await run_check(db, ch)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- never let the loop die
            log.exception("nightly tenant scope check failed; retrying in an hour")
            await asyncio.sleep(3600)
