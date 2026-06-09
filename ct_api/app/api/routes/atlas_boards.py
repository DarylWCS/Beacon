from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.models.atlas import Board, Card
from app.schemas.atlas import (
    BoardResponse, BoardCreate, CardResponse, CardCreate, ReorderItem, LibraryGroup,
)

router = APIRouter(tags=["atlas"])


async def _load_board(db: AsyncSession, board_id: str, owner: str) -> Board:
    result = await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == owner)
    )
    board = result.scalar_one_or_none()
    if not board:
        raise HTTPException(404, "Board not found")
    return board


def _card_from_spec(board_id: str, spec: dict, position: int) -> Card:
    return Card(
        board_id=board_id, key=spec["key"], type=spec["type"], title=spec["title"],
        subtitle=spec.get("subtitle"), icon=spec.get("icon"),
        span=spec.get("span", 1), position=position, data=spec["data"],
    )


def _next_position(board: Board) -> int:
    """Append position that is gap-safe: max existing + 1 (0 when empty).
    Using len(cards) would collide after a delete leaves a gap in positions."""
    return max((c.position for c in board.cards), default=-1) + 1


@router.get("/library", response_model=list[LibraryGroup])
async def get_library():
    return seed.LIBRARY


@router.get("/boards", response_model=list[BoardResponse])
async def list_boards(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    result = await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.owner == owner).order_by(Board.position)
    )
    return result.scalars().all()


@router.post("/boards", response_model=BoardResponse, status_code=201)
async def create_board(data: BoardCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    max_pos = await db.scalar(select(func.max(Board.position)).where(Board.owner == owner))
    board = Board(name=data.name, icon=data.icon, owner=owner, position=(max_pos + 1) if max_pos is not None else 0)
    db.add(board)
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


@router.get("/boards/{board_id}/cards", response_model=list[CardResponse])
async def list_cards(board_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    return sorted(board.cards, key=lambda c: c.position)


@router.post("/boards/{board_id}/cards", response_model=CardResponse, status_code=201)
async def add_card(board_id: str, data: CardCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    try:
        spec = seed.instantiate(data.key)
    except KeyError:
        raise HTTPException(404, f"Unknown card key: {data.key}")
    card = _card_from_spec(board.id, spec, _next_position(board))
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return card


@router.patch("/boards/{board_id}/cards", response_model=list[CardResponse])
async def reorder_cards(board_id: str, items: list[ReorderItem],
                        db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    by_id = {c.id: c for c in board.cards}
    unknown = [item.id for item in items if item.id not in by_id]
    if unknown:
        raise HTTPException(422, f"Cards not on this board: {', '.join(unknown)}")
    for item in items:
        by_id[item.id].position = item.position
    await db.commit()
    await db.refresh(board, ["cards"])
    return sorted(board.cards, key=lambda c: c.position)
