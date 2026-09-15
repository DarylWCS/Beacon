"""POST /assistant/message — the assistant, behind the original contract.

The envelope is unchanged from the stub it replaces ({trace, reply, card, chips}), so
the existing UI keeps working while the streaming endpoint and the new panel land in
phase 3. `trace` now carries the real tool steps instead of an animated guess.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent import run_turn
from app.ai.ch_ai import get_ch_ai_query
from app.ai.config import ai_settings
from app.ai.providers import ProviderError
from app.ai.runtime import provider_unavailable_message, resolve_provider
from app.atlas.deps import current_user
from app.db import get_db
from app.schemas.atlas import AssistantRequest, AssistantResponse, CardResponse

router = APIRouter(tags=["atlas-assistant"])

# Offered when the assistant cannot run at all, so the panel still gives the user
# somewhere to go rather than a dead end.
FALLBACK_CHIPS = [
    "How many tasks are there by status?",
    "Show me remaining demand by warehouse",
    "What does PR mean?",
]


@router.post("/assistant/message", response_model=AssistantResponse)
async def assistant_message(req: AssistantRequest,
                            db: AsyncSession = Depends(get_db),
                            owner: str = Depends(current_user),
                            ch_ai=Depends(get_ch_ai_query)):
    try:
        resolved = await resolve_provider(db)
    except (ProviderError, Exception) as e:      # noqa: B014 - message, never a 500
        return AssistantResponse(trace=[], reply=provider_unavailable_message(e),
                                 card=None, chips=list(FALLBACK_CHIPS))

    trace: list[str] = []
    reply_parts: list[str] = []
    card: CardResponse | None = None
    error: dict | None = None

    async for event in run_turn(
        db=db, provider=resolved.provider, ch_ai=ch_ai, text=req.text, owner=owner,
        board_id=req.board_id, session_id=getattr(req, "session_id", None),
        effort=resolved.effort, max_tool_rounds=resolved.max_tool_rounds,
        row_limit=ai_settings.ai_sql_row_limit,
        max_sql_retries=ai_settings.ai_max_sql_retries,
    ):
        if event.type == "text":
            reply_parts.append(event.data["delta"])
        elif event.type == "step" and event.data.get("status") != "running":
            # Only completed steps: a running/done pair would read as duplicates.
            trace.append(event.data["label"])
        elif event.type == "card":
            card = CardResponse.model_validate(event.data)
        elif event.type == "error":
            error = event.data

    reply = "".join(reply_parts).strip()
    if error and not reply:
        reply = error["message"]
    if not reply:
        reply = "I could not work that out. Try naming the table or metric you mean."

    return AssistantResponse(trace=trace, reply=reply, card=card,
                             chips=list(FALLBACK_CHIPS) if (error and not card) else None)
