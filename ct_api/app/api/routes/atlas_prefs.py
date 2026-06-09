from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.atlas.deps import current_user
from app.models.atlas import UserPref
from app.schemas.atlas import PrefsResponse, PrefsUpdate

router = APIRouter(tags=["atlas-prefs"])


async def _get_or_create(db: AsyncSession, owner: str) -> UserPref:
    pref = await db.get(UserPref, owner)
    if pref is None:
        pref = UserPref(owner=owner)
        db.add(pref)
        await db.commit()
        await db.refresh(pref)
    return pref


@router.get("/prefs", response_model=PrefsResponse)
async def get_prefs(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    return await _get_or_create(db, owner)


@router.patch("/prefs", response_model=PrefsResponse)
async def update_prefs(data: PrefsUpdate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    pref = await _get_or_create(db, owner)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(pref, key, value)
    await db.commit()
    await db.refresh(pref)
    return pref
