from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.atlas.intent import resolve_intent
from app.api.routes.atlas_boards import _load_board, _card_from_spec, _next_position
from app.schemas.atlas import AssistantRequest, AssistantResponse, CardResponse

router = APIRouter(tags=["atlas-assistant"])


@router.post("/assistant/message", response_model=AssistantResponse)
async def assistant_message(req: AssistantRequest,
                            db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, req.board_id, owner)

    intent = resolve_intent(req.text)
    if intent["kind"] == "talk":
        return AssistantResponse(trace=[], reply=intent["reply"], card=None, chips=intent["chips"])

    # A real LLM resolver could return a key outside the catalog; guard like add_card.
    try:
        spec = seed.instantiate(intent["key"])
    except KeyError:
        raise HTTPException(404, f"Unknown card key: {intent['key']}")
    card = _card_from_spec(board.id, spec, _next_position(board))
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return AssistantResponse(
        trace=intent["steps"], reply=intent["reply"],
        card=CardResponse.model_validate(card), chips=None,
    )
