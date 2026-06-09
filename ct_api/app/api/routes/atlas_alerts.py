from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.models.atlas import Alert, AlertRead
from app.schemas.atlas import AlertResponse

router = APIRouter(tags=["atlas-alerts"])


async def _ensure_alerts_seeded(db: AsyncSession, owner: str) -> None:
    existing = await db.scalar(select(Alert.id).limit(1))
    if existing is not None:
        return
    for pos, a in enumerate(seed.ALERTS):
        db.add(Alert(id=a["id"], sev=a["sev"], icon=a["icon"], title=a["title"],
                     meta=a["meta"], time_label=a["time"], position=pos, detail=a["detail"]))
        if not a["unread"]:
            db.add(AlertRead(alert_id=a["id"], owner=owner))
    await db.commit()


@router.get("/alerts", response_model=list[AlertResponse])
async def list_alerts(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    await _ensure_alerts_seeded(db, owner)
    alerts = (await db.execute(select(Alert).order_by(Alert.position))).scalars().all()
    read_ids = set((await db.execute(
        select(AlertRead.alert_id).where(AlertRead.owner == owner))).scalars().all())
    return [
        AlertResponse(id=a.id, sev=a.sev, icon=a.icon, title=a.title, meta=a.meta,
                      time=a.time_label, detail=a.detail, unread=a.id not in read_ids)
        for a in alerts
    ]


@router.patch("/alerts/read-all")
async def mark_all_read(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    await _ensure_alerts_seeded(db, owner)
    alert_ids = (await db.execute(select(Alert.id))).scalars().all()
    read_ids = set((await db.execute(
        select(AlertRead.alert_id).where(AlertRead.owner == owner))).scalars().all())
    for aid in alert_ids:
        if aid not in read_ids:
            db.add(AlertRead(alert_id=aid, owner=owner))
    await db.commit()
    return {"status": "ok"}


@router.patch("/alerts/{alert_id}/read")
async def mark_read(alert_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    await _ensure_alerts_seeded(db, owner)
    alert = await db.get(Alert, alert_id)
    if not alert:
        raise HTTPException(404, "Alert not found")
    already = await db.scalar(
        select(AlertRead.id).where(AlertRead.alert_id == alert_id, AlertRead.owner == owner))
    if already is None:
        db.add(AlertRead(alert_id=alert_id, owner=owner))
        await db.commit()
    return {"status": "ok"}
