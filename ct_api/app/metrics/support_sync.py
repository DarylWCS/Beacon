"""Keep the ClickHouse tables behind the kv__ support views in step with Postgres.

The budgets and parameters pattern (app/budgets/sync.py, app/parameters/sync.py) with one
difference: a whole set is written each time, not a row per change. One update inserts
every threshold row, every metric row and every catalogue row, then one row into
ct_plan.metric_sync_log. The log row is the last write, and the views read only the newest
sync_version, so a reader never sees half an update and the rows a failed update left
behind are never shown. One log for all three, so kv__catalog, kv__thresholds and
kv__metrics always show one another's configuration.

An update is skipped when the rows hash to what the last one wrote, so a measure build
that changes no metric writes nothing. A failure is recorded in ct_config as an app
setting and raises the Beacon alert `metric-sync`; the next trigger, or
POST /api/v1/metrics/resync, retries, and a success clears the alert.

Design: docs/superpowers/specs/2026-12-07-table-backed-kv-threshold-views-design.md.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import date, datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics import ch_builder, support_ddl as sddl
from app.models.app_setting import AppSetting

log = logging.getLogger("ct_api.metrics.support_sync")

ALERT_ID = "metric-sync"
RESULT_KEY = "metric_sync_result"

_ensured: set[str] = set()


# --------------------------------------------------------------------------- ensure

def ensure(builder) -> None:
    """The four tables and the row policy, once per server."""
    where = ch_builder.builder_location_key()
    if where in _ensured:
        return
    for stmt in sddl.ensure_statements():
        builder.command(stmt)
    _ensured.add(where)


def forget_ensured() -> None:
    _ensured.clear()


# --------------------------------------------------------------------------- rows

def _coerce(rows: list[tuple], columns: tuple[tuple[str, str], ...]) -> list[tuple]:
    """catalog.catalog_rows(), threshold_rows() and metric_rows() were written for SQL
    literals, so a Date arrives as text and a timestamp with its Postgres offset. The
    client inserts typed values: parse the dates, drop the offset (the columns are plain
    DateTime, as the views always were), and make a bool an integer."""
    types = [t for _, t in columns]
    out = []
    for row in rows:
        values = []
        for value, t in zip(row, types):
            if t == "Date" and isinstance(value, str):
                value = date.fromisoformat(value)
            elif isinstance(value, bool):
                value = int(value)
            elif isinstance(value, datetime) and value.tzinfo is not None:
                value = value.astimezone(timezone.utc).replace(tzinfo=None)
            values.append(value)
        out.append(tuple(values))
    return out


def content_hash(thresholds: list[tuple], metrics: list[tuple],
                 catalog: list[tuple]) -> str:
    """SHA-256 of all three sets, in the order they are inserted. Values are rendered with
    `str` where JSON has no form for them (dates, Decimals), which is one-to-one for
    every type these rows carry."""
    payload = json.dumps([[list(r) for r in thresholds], [list(r) for r in metrics],
                          [list(r) for r in catalog]],
                         default=str, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _last_update(builder) -> tuple[int, str, dict[str, int]]:
    """(sync_version, content_hash, {table: rows written}) of the newest update, or
    (0, "", {}) when nothing has been written to this server yet."""
    rows = builder.query(
        f"SELECT sync_version, content_hash, threshold_rows, metric_rows, catalog_rows "
        f"FROM {sddl.LOG_TABLE} ORDER BY sync_version DESC LIMIT 1")
    if not rows:
        return 0, "", {}
    v, h, tr, mr, cr = rows[0]
    return int(v), str(h), {sddl.THRESHOLDS_TABLE: int(tr),
                            sddl.DEFINITIONS_TABLE: int(mr),
                            sddl.CATALOG_TABLE: int(cr)}


# --------------------------------------------------------------------------- push

def push(builder, thresholds: list[tuple], metrics: list[tuple], catalog: list[tuple], *,
         ensure_tables: bool = True) -> dict:
    """Write one set, unless it is the set that is already there. Never raises.

    `ensure_tables` is False when the caller is not the measure builder's own server --
    bootstrap, which has already created the tables from their files and must not mark
    the builder's location as ensured.
    """
    try:
        if ensure_tables:
            ensure(builder)
        last_version, last_hash, _ = _last_update(builder)
        th = _coerce(thresholds, sddl.THRESHOLD_COLUMNS)
        me = _coerce(metrics, sddl.METRIC_COLUMNS)
        ca = _coerce(catalog, sddl.CATALOG_COLUMNS)
        digest = content_hash(th, me, ca)
        if digest == last_hash:
            return {"written": False, "unchanged": True, "sync_version": last_version,
                    "threshold_rows": len(th), "metric_rows": len(me),
                    "catalog_rows": len(ca), "error": None}
        # Milliseconds since 1970, but never at or below the last version: two updates in
        # one millisecond, or a clock that stepped back, would otherwise hide the new set.
        version = max(int(time.time() * 1000), last_version + 1)
        for table, rows, columns in (
                (sddl.THRESHOLDS_TABLE, th, sddl.THRESHOLD_INSERT_COLUMNS),
                (sddl.DEFINITIONS_TABLE, me, sddl.METRIC_INSERT_COLUMNS),
                (sddl.CATALOG_TABLE, ca, sddl.CATALOG_INSERT_COLUMNS)):
            if rows:
                builder.insert(table, [(version,) + r for r in rows], list(columns))
        # Last: until this row lands the views still show the previous set.
        builder.insert(sddl.LOG_TABLE,
                       [(version, datetime.now(timezone.utc).replace(tzinfo=None), digest,
                         len(th), len(me), len(ca))],
                       list(sddl.LOG_INSERT_COLUMNS))
    except Exception as e:  # noqa: BLE001 -- a failed push must not fail the save
        log.warning("metric support push failed: %s", e)
        return {"written": False, "unchanged": False, "sync_version": None,
                "threshold_rows": len(thresholds), "metric_rows": len(metrics),
                "catalog_rows": len(catalog), "error": str(e)[:2000]}
    return {"written": True, "unchanged": False, "sync_version": version,
            "threshold_rows": len(th), "metric_rows": len(me), "catalog_rows": len(ca),
            "error": None}


async def rows_from_db(db: AsyncSession) -> tuple[list[tuple], list[tuple], list[tuple]]:
    """The threshold, metric and catalogue rows as ct_config has them now."""
    # late: catalog imports this module
    from app.metrics.catalog import catalog_rows, metric_rows, threshold_rows
    from app.models.accumulator import Accumulator
    from app.models.metric import Metric
    measures = list((await db.execute(select(Accumulator))).scalars().all())
    metrics = list((await db.execute(select(Metric))).scalars().all())
    return threshold_rows(metrics), metric_rows(metrics, measures), catalog_rows(measures)


async def push_from_db(db: AsyncSession, builder) -> dict:
    thresholds, metrics, catalog = await rows_from_db(db)
    result = await asyncio.to_thread(push, builder, thresholds, metrics, catalog)
    await record(db, result)
    return result


async def resync(db: AsyncSession, builder) -> dict:
    """POST /api/v1/metrics/resync: write the set now, whatever the last trigger did."""
    return await push_from_db(db, builder)


# --------------------------------------------------------------------------- nightly check

async def compare(db: AsyncSession, builder) -> dict:
    """Is ClickHouse the set Postgres would write, and is that set still intact?

    Two questions, both cheap: the hash of the rows ct_config holds against the hash the
    last update recorded (ClickHouse is behind, or a push was lost), and the row counts in
    the three tables against the counts that update recorded (a table changed or emptied
    by hand). The values themselves are not re-read: the hash already covers them.
    """
    problems: list[str] = []
    checked_at = datetime.now(timezone.utc).isoformat()
    try:
        thresholds, metrics, catalog = await rows_from_db(db)
        wanted = content_hash(_coerce(thresholds, sddl.THRESHOLD_COLUMNS),
                              _coerce(metrics, sddl.METRIC_COLUMNS),
                              _coerce(catalog, sddl.CATALOG_COLUMNS))

        def _read():
            version, digest, counts = _last_update(builder)
            live = {t: int(builder.query(f"SELECT count() FROM {t} "
                                         f"WHERE sync_version = {version}")[0][0])
                    for t in counts} if version else {}
            return version, digest, counts, live

        version, digest, counts, live = await asyncio.to_thread(_read)
    except Exception as e:  # noqa: BLE001
        result = {"ok": False, "checked_at": checked_at, "sync_version": None,
                  "problems": [f"could not read {sddl.LOG_TABLE}: {str(e)[:300]}"]}
        await record(db, {"written": False, "error": result["problems"][0]})
        return result

    if version == 0:
        problems.append("nothing has been written to ClickHouse yet")
    elif digest != wanted:
        problems.append("ClickHouse is behind ct_config: the metric rows have changed "
                        "since the last update")
    if version:
        for table, written in counts.items():
            if live.get(table) != written:
                problems.append(f"{table} holds {live.get(table)} rows for the live set, "
                                f"not the {written} that were written")

    result = {"ok": not problems, "checked_at": checked_at, "sync_version": version or None,
              "problems": problems}
    await record(db, {"written": False, "sync_version": version or None,
                      "error": "; ".join(problems) or None})
    return result


async def nightly_loop(session_factory, builder_factory) -> None:
    """`compare` every night at the schema check's time, from the app lifespan.

    The same clock as the schema check (CT_SCHEMA_CHECK_AT): both answer "is ClickHouse
    what the configuration says", and a reader of the Beacon alerts sees them together.
    """
    from app.metrics.tz import tenant_tz
    from app.schema.check import RUN_AT
    from app.tenant_check import seconds_until
    while True:
        try:
            async with session_factory() as db:
                tz = await tenant_tz(db)
            wait = seconds_until(RUN_AT, tz)
            log.info("next metric sync check at %s %s (in %.0f min)", RUN_AT, tz, wait / 60)
            await asyncio.sleep(wait)
            async with session_factory() as db:
                await compare(db, builder_factory())
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- never let the loop die
            log.exception("nightly metric sync check failed; retrying in an hour")
            await asyncio.sleep(3600)


# --------------------------------------------------------------------------- alert

async def record(db: AsyncSession, result: dict) -> None:
    """Keep the last outcome, then raise or clear the Beacon alert (app/odata/check.py)."""
    from app.models.atlas import Alert, AlertRead
    error = result.get("error")
    stored = {"at": datetime.now(timezone.utc).isoformat(), "error": error,
              "written": bool(result.get("written")),
              "sync_version": result.get("sync_version")}
    row = await db.get(AppSetting, RESULT_KEY)
    if row is None:
        db.add(AppSetting(key=RESULT_KEY, value=json.dumps(stored)))
    else:
        row.value = json.dumps(stored)
    if error:
        await _raise_alert(db, stored)
    else:
        await db.execute(delete(AlertRead).where(AlertRead.alert_id == ALERT_ID))
        await db.execute(delete(Alert).where(Alert.id == ALERT_ID))
    await db.commit()


async def last_result(db: AsyncSession) -> dict | None:
    row = await db.get(AppSetting, RESULT_KEY)
    return json.loads(row.value) if row and row.value else None


async def _raise_alert(db: AsyncSession, stored: dict) -> None:
    from app.api.routes.atlas_alerts import _ensure_alerts_seeded
    from app.atlas.deps import DEFAULT_USER
    from app.models.atlas import Alert, AlertRead
    detail = {"summary": f"Thresholds and metric definitions in ClickHouse are behind "
                         f"ct_config. {stored['error']}",
              "stats": [["Last version", str(stored.get("sync_version") or "none")],
                        ["Checked", stored["at"][:16].replace("T", " ") + " UTC"]],
              "series": [0, 0], "seriesLabel": "Metric definition sync",
              "actions": ["Resync now", "Acknowledge"]}
    # Beacon seeds its starter alerts only into an empty table; seed first, so this alert
    # never stops them appearing on a new database.
    await _ensure_alerts_seeded(db, DEFAULT_USER)
    alert = await db.get(Alert, ALERT_ID)
    if alert is None:
        alert = Alert(id=ALERT_ID, position=-1)
        db.add(alert)
    alert.sev = "med"
    alert.icon = "alert"
    alert.title = "Metric thresholds are not in ClickHouse"
    alert.meta = "Metrics · ClickHouse"
    alert.time_label = "Last update"
    alert.detail = detail
    await db.execute(delete(AlertRead).where(AlertRead.alert_id == ALERT_ID))   # unread again
