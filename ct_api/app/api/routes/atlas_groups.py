from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update

from app.db import get_db
from app.atlas.deps import current_user
from app.models.atlas import Board, BoardGroup
from app.schemas.atlas import GroupCreate, GroupUpdate, GroupResponse

router = APIRouter(tags=["atlas-groups"])


async def _load_group(db: AsyncSession, group_id: str, owner: str) -> BoardGroup:
    group = await db.scalar(
        select(BoardGroup).where(BoardGroup.id == group_id, BoardGroup.owner == owner))
    if not group:
        raise HTTPException(404, "Group not found")
    return group


@router.get("/groups", response_model=list[GroupResponse])
async def list_groups(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    result = await db.execute(
        select(BoardGroup).where(BoardGroup.owner == owner).order_by(BoardGroup.position))
    return result.scalars().all()


@router.post("/groups", response_model=GroupResponse, status_code=201)
async def create_group(data: GroupCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    max_pos = await db.scalar(select(func.max(BoardGroup.position)).where(BoardGroup.owner == owner))
    group = BoardGroup(name=data.name, owner=owner, position=(max_pos + 1) if max_pos is not None else 0)
    db.add(group)
    await db.commit()
    await db.refresh(group)
    return group


@router.patch("/groups/{group_id}", response_model=GroupResponse)
async def rename_group(group_id: str, data: GroupUpdate,
                       db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    group = await _load_group(db, group_id, owner)
    group.name = data.name
    await db.commit()
    await db.refresh(group)
    return group


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    group = await _load_group(db, group_id, owner)
    # orphan the member boards back to top-level, then drop the group
    await db.execute(
        update(Board).where(Board.group_id == group_id, Board.owner == owner).values(group_id=None))
    await db.delete(group)
    await db.commit()
