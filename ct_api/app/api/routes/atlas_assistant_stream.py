"""Streaming assistant: SSE, session history, and starter suggestions.

The non-streaming POST /assistant/message stays for compatibility. This is what the
panel actually uses, because a turn that makes four tool calls takes long enough that
a spinner is the wrong affordance -- the user should see what it is doing.

Two transport details are load-bearing and easy to miss:

* `X-Accel-Buffering: no`. nginx serves ct_ui and proxies the API; without this header
  it buffers the whole response and the user sees nothing until the turn ends, which
  looks exactly like a hang.
* a comment heartbeat every 15s, so an idle proxy does not drop the connection during
  a long tool round.
"""
from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent import _label_for, run_turn
from app.ai.ch_ai import get_ch_ai_query
from app.ai.config import ai_settings
from app.ai.runtime import provider_unavailable_message, resolve_provider
from app.atlas.deps import current_user
from app.db import get_db
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogTable
from app.models.ai_chat import ChatMessage, ChatSession
from app.models.metric import Metric

router = APIRouter(tags=["atlas-assistant"])

HEARTBEAT_S = 15


class StreamRequest(BaseModel):
    text: str
    board_id: str | None = None
    session_id: str | None = None


def _frame(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/assistant/stream")
async def assistant_stream(req: StreamRequest,
                           db: AsyncSession = Depends(get_db),
                           owner: str = Depends(current_user),
                           ch_ai=Depends(get_ch_ai_query)):
    async def body() -> AsyncIterator[str]:
        try:
            resolved = await resolve_provider(db)
        except Exception as e:
            yield _frame("error", {"kind": "provider",
                                   "message": provider_unavailable_message(e)})
            yield _frame("done", {})
            return

        queue: asyncio.Queue = asyncio.Queue()

        async def produce():
            try:
                async for event in run_turn(
                    db=db, provider=resolved.provider, ch_ai=ch_ai, text=req.text,
                    owner=owner, board_id=req.board_id, session_id=req.session_id,
                    effort=resolved.effort, max_tool_rounds=resolved.max_tool_rounds,
                    row_limit=ai_settings.ai_sql_row_limit,
                    max_sql_retries=ai_settings.ai_max_sql_retries,
                ):
                    await queue.put(event)
            except Exception as e:                  # never leave the stream hanging
                await queue.put(_Failure(str(e)))
            finally:
                await queue.put(None)

        task = asyncio.create_task(produce())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"          # keeps an idle proxy from dropping us
                    continue
                if item is None:
                    break
                if isinstance(item, _Failure):
                    yield _frame("error", {"kind": "internal", "message": item.message})
                    continue
                yield _frame(item.type, item.data)
        finally:
            # A disconnected client must not leave the turn running.
            if not task.done():
                task.cancel()

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


class _Failure:
    def __init__(self, message: str):
        self.message = message


# --------------------------------------------------------------------- sessions

def _asked(content: list | None) -> str:
    """What the user typed. The board context is prepended to a stored user turn; strip
    it back off."""
    text = "\n".join(b.get("text", "") for b in content or [] if b.get("type") == "text")
    if text.startswith("Current board:"):
        parts = text.split("\n\n", 1)
        text = parts[1] if len(parts) > 1 else ""
    return text.strip()


@router.get("/assistant/sessions")
async def list_sessions(board_id: str | None = None,
                        db: AsyncSession = Depends(get_db),
                        owner: str = Depends(current_user)):
    stmt = select(ChatSession).where(ChatSession.owner == owner)
    if board_id:
        stmt = stmt.where(ChatSession.board_id == board_id)
    rows = (await db.execute(stmt.order_by(ChatSession.last_activity_at.desc())
                             .limit(50))).scalars().all()
    # Chats from before titles were kept are named by their first question.
    untitled = [s.id for s in rows if not s.title]
    first = {}
    if untitled:
        first = {m.session_id: " ".join(_asked(m.content).split())[:200] for m in (await db.execute(
            select(ChatMessage).where(ChatMessage.session_id.in_(untitled),
                                      ChatMessage.seq == 0))).scalars()}
    return [{"id": s.id, "title": s.title or first.get(s.id) or None, "board_id": s.board_id,
             "last_activity_at": s.last_activity_at} for s in rows]


@router.get("/assistant/sessions/{session_id}")
async def get_session(session_id: str, db: AsyncSession = Depends(get_db),
                      owner: str = Depends(current_user)):
    """History rendered for the panel, not the raw provider blocks.

    The transcript stores content blocks so a turn can be replayed to the model; the UI
    wants messages. Tool results are dropped entirely -- they are large, they are not
    addressed to the reader, and the step labels already say what happened. The queries
    that ran come back with the message, so an old answer can still be checked.
    """
    session = (await db.execute(select(ChatSession).where(
        ChatSession.id == session_id, ChatSession.owner == owner))).scalar_one_or_none()
    if session is None:
        raise HTTPException(404, "Session not found")

    rows = (await db.execute(
        select(ChatMessage).where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.seq))).scalars().all()

    failed = {b.get("tool_use_id") for m in rows for b in m.content or []
              if b.get("type") == "tool_result" and b.get("is_error")}
    messages = []
    for m in rows:
        blocks = m.content or []
        if m.role == "user":
            if all(b.get("type") == "tool_result" for b in blocks) and blocks:
                continue                                 # tool results, not a user turn
            text = _asked(blocks)
            if text:
                messages.append({"role": "user", "text": text})
        else:
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = [b for b in blocks if b.get("type") == "tool_use"]
            steps = [_label_for(b.get("name", ""), b.get("input") or {}) for b in calls]
            sql = [b["input"]["sql"] for b in calls
                   if b.get("name") in ("run_sql", "create_table_card")
                   and b.get("id") not in failed and (b.get("input") or {}).get("sql")]
            if text.strip() or steps:
                messages.append({"role": "assistant", "text": text.strip(),
                                 "steps": steps, "sql": sql})
    return {"id": session.id, "title": session.title, "board_id": session.board_id,
            "messages": messages}


@router.delete("/assistant/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str, db: AsyncSession = Depends(get_db),
                         owner: str = Depends(current_user)):
    session = (await db.execute(select(ChatSession).where(
        ChatSession.id == session_id, ChatSession.owner == owner))).scalar_one_or_none()
    if session is None:
        raise HTTPException(404, "Session not found")
    await db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
    await db.delete(session)
    await db.commit()


# --------------------------------------------------------------------- suggestions

FALLBACK_SUGGESTIONS = [
    "What tables can you see?",
    "How many tasks are there by status?",
    "Show me remaining demand by warehouse",
    "What does PR mean?",
]


def build_suggestions(metrics, measures, tables) -> list[str]:
    """Starter prompts from what is actually configured.

    Pure so it is testable, and grounded in real rows so a fresh install does not offer
    the retail seed prompts ("Revenue trend", "Top SKUs") that mean nothing here.
    """
    out: list[str] = []
    for m in sorted(metrics, key=lambda x: x.id)[:2]:
        out.append(f"Show me {m.display_name.lower()} for the last 24 hours")
    biggest = sorted([t for t in tables if (t.row_count or 0) > 0],
                     key=lambda t: -(t.row_count or 0))[:1]
    for t in biggest:
        out.append(f"What is in {t.database}.{t.table_name}?")
    if measures:
        a = sorted(measures, key=lambda x: x.id)[0]
        out.append(f"Chart {a.display_name.lower()} by warehouse")
    for extra in FALLBACK_SUGGESTIONS:
        if len(out) >= 4:
            break
        if extra not in out:
            out.append(extra)
    return out[:4]


@router.get("/assistant/suggestions")
async def suggestions(board_id: str | None = None,
                      db: AsyncSession = Depends(get_db),
                      owner: str = Depends(current_user)):
    metrics = (await db.execute(select(Metric))).scalars().all()
    measures = (await db.execute(select(Accumulator))).scalars().all()
    tables = (await db.execute(
        select(AiCatalogTable).where(AiCatalogTable.hidden.is_(False)))).scalars().all()
    return {"suggestions": build_suggestions(metrics, measures, tables)}
