from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.atlas.intent import resolve_intent
from app.models.atlas import Board, Card
from app.schemas.atlas import AssistantRequest, AssistantResponse, CardResponse

router = APIRouter(tags=["atlas-assistant"])


@router.post("/assistant/message", response_model=AssistantResponse)
async def assistant_message(req: AssistantRequest,
                            db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = (await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == req.board_id, Board.owner == owner)
    )).scalar_one_or_none()
    if not board:
        raise HTTPException(404, "Board not found")

    intent = resolve_intent(req.text)
    if intent["kind"] == "talk":
        return AssistantResponse(trace=[], reply=intent["reply"], card=None, chips=intent["chips"])

    spec = seed.instantiate(intent["key"])
    next_pos = max((c.position for c in board.cards), default=-1) + 1   # gap-safe append
    card = Card(
        board_id=board.id, key=spec["key"], type=spec["type"], title=spec["title"],
        subtitle=spec.get("subtitle"), icon=spec.get("icon"),
        span=spec.get("span", 1), position=next_pos, data=spec["data"],
    )
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return AssistantResponse(
        trace=intent["steps"], reply=intent["reply"],
        card=CardResponse.model_validate(card), chips=None,
    )
