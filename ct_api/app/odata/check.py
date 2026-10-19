"""ct-odata's nightly catalogue check, reported here so Beacon can show it.

ct-odata runs the check itself (it holds the catalogue) and posts the result to
POST /api/v1/odata/check. A failure raises one Beacon alert, `odata-catalog-check`,
refreshed and marked unread on every failing run; a passing run removes it. Same shape
as tenant_check.py's `tenant-scope-check`. The last result is kept in app_settings.
"""
from __future__ import annotations

import json

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.atlas import Alert, AlertRead

ALERT_ID = "odata-catalog-check"
RESULT_KEY = "odata_catalog_check"


async def record(db: AsyncSession, result: dict) -> None:
    """Keep the result, then raise or clear the alert."""
    row = await db.get(AppSetting, RESULT_KEY)
    if row is None:
        db.add(AppSetting(key=RESULT_KEY, value=json.dumps(result)))
    else:
        row.value = json.dumps(result)
    if result["ok"]:
        await db.execute(delete(AlertRead).where(AlertRead.alert_id == ALERT_ID))
        await db.execute(delete(Alert).where(Alert.id == ALERT_ID))
    else:
        await _raise_alert(db, result)
    await db.commit()


async def last_result(db: AsyncSession) -> dict | None:
    row = await db.get(AppSetting, RESULT_KEY)
    return json.loads(row.value) if row and row.value else None


async def _raise_alert(db: AsyncSession, result: dict) -> None:
    problems = result["problems"]
    tenant_unset = bool(result.get("tenant_problem"))
    title = "OData API is serving no data" if tenant_unset else "OData catalogue check found gaps"
    summary = " ".join(problems[:8]) + (f" … and {len(problems) - 8} more." if len(problems) > 8 else "")
    detail = {"summary": summary,
              "stats": [["Problems", str(len(problems))],
                        ["Entity sets", str(result.get("entity_sets", 0))],
                        ["Checked", result["checked_at"][:16].replace("T", " ") + " UTC"]],
              "series": [0, 0], "seriesLabel": "Nightly OData catalogue check",
              "actions": ["Open OData views", "Acknowledge"]}
    # Beacon seeds its starter alerts only into an empty table; seed first, so this alert
    # never stops them appearing on a new database.
    from app.api.routes.atlas_alerts import _ensure_alerts_seeded
    from app.atlas.deps import DEFAULT_USER
    await _ensure_alerts_seeded(db, DEFAULT_USER)
    alert = await db.get(Alert, ALERT_ID)
    if alert is None:
        alert = Alert(id=ALERT_ID, position=-1)
        db.add(alert)
    alert.sev = "high" if tenant_unset else "med"
    alert.icon = "alert"
    alert.title = title
    alert.meta = "OData API · ClickHouse"
    alert.time_label = "Nightly check"
    alert.detail = detail
    await db.execute(delete(AlertRead).where(AlertRead.alert_id == ALERT_ID))   # unread again
