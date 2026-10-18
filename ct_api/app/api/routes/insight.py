"""Routes of the AI question card (Beacon `insight` cards).

    POST /cards/{id}/insight/plan          SSE: plan, then the first answer
    POST /cards/{id}/insight/run           SSE: the cached answer, or a fresh one
    GET  /cards/{id}/insight/runs          run history
    GET  /cards/{id}/insight/runs/{run_id} one run with its step results

`as_of` and `var=facility:1` (repeatable) are the viewer's board variables, as on
GET /cards/{id}/query; the answer is cached per those values.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent import Event
from app.ai.ch_ai import get_ch_ai_query
from app.ai.config import ai_settings
from app.ai.insight import service
from app.ai.runtime import provider_unavailable_message, resolve_provider
from app.api.routes.atlas_boards import _load_card
from app.api.sse import sse_response
from app.atlas.deps import current_user
from app.db import async_session, get_db
from app.metrics.window import local_now
from app.models.insight import InsightRun
from app.tenancy import Scope, current_scope

router = APIRouter(tags=["atlas-insight"])


async def _insight_card(db, card_id: str, owner: str):
    card = await _load_card(db, card_id, owner)
    if card.type != "insight" or not card.insight_binding:
        raise HTTPException(404, "This card has no AI question.")
    return card


def _variables(var: list[str]) -> dict[str, str]:
    from app.api.routes.values import parse_filters
    return parse_filters(var) or {}


async def _providers(db):
    planner = await resolve_provider(db)
    analyst = await resolve_provider(db, model=ai_settings.ai_insight_analyst_model)
    return planner, analyst


def _unavailable(e: Exception):
    async def events():
        yield Event.error("provider", provider_unavailable_message(e))
        yield Event("done", {})
    return events


@router.post("/cards/{card_id}/insight/plan")
async def plan(card_id: str, as_of: date | None = None, var: list[str] = Query(default=[]),
               auto: bool = False,
               db: AsyncSession = Depends(get_db), owner: str = Depends(current_user),
               scope: Scope = Depends(current_scope), ch_ai=Depends(get_ch_ai_query)):
    """Run the planner, save the plan, then answer once. Used by the Ask a question
    dialog and by Re-plan."""
    card = await _insight_card(db, card_id, owner)
    variables = _variables(var)
    try:
        planner, analyst = await _providers(db)
    except Exception as e:  # noqa: BLE001
        return sse_response(_unavailable(e))

    def events():
        return service.plan_card(
            db, card, owner=owner, provider=planner.provider, effort=planner.effort,
            ch_ai=ch_ai, analyst_provider=analyst.provider, scope=scope, as_of=as_of,
            variables=variables, today=local_now(scope.tz).date(),
            session_factory=async_session, auto=auto)
    return sse_response(events)


@router.post("/cards/{card_id}/insight/chat")
async def open_in_chat(card_id: str, db: AsyncSession = Depends(get_db),
                       owner: str = Depends(current_user)):
    """A chat session that starts from the card's last answer (Open in chat)."""
    card = await _insight_card(db, card_id, owner)
    return {"session_id": await service.open_in_chat(db, card, owner)}


@router.post("/cards/{card_id}/insight/run")
async def run(card_id: str, force: bool = False, as_of: date | None = None,
              var: list[str] = Query(default=[]),
              db: AsyncSession = Depends(get_db), owner: str = Depends(current_user),
              scope: Scope = Depends(current_scope), ch_ai=Depends(get_ch_ai_query)):
    """The cached answer for these board values when it is younger than max_age_s
    (unless `force`); otherwise run the saved plan and the analyst."""
    card = await _insight_card(db, card_id, owner)
    if (card.insight_binding or {}).get("plan_status") != "ok":
        raise HTTPException(409, (card.insight_binding or {}).get("plan_error")
                            or "This question has no plan yet; plan it first.")
    variables = _variables(var)
    try:
        analyst = await resolve_provider(db, model=ai_settings.ai_insight_analyst_model)
    except Exception as e:  # noqa: BLE001
        return sse_response(_unavailable(e))

    def events():
        return service.run_card(
            db, card, scope=scope, as_of=as_of, variables=variables,
            today=local_now(scope.tz).date(), ch=ch_ai, analyst_provider=analyst.provider,
            force=force, session_factory=async_session)
    return sse_response(events)


@router.get("/cards/{card_id}/insight/runs")
async def list_runs(card_id: str, limit: int = Query(default=10, ge=1, le=30),
                    db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _insight_card(db, card_id, owner)
    rows = (await db.execute(
        select(InsightRun).where(InsightRun.card_id == card.id)
        .order_by(InsightRun.started_at.desc()).limit(limit))).scalars().all()
    return [{"id": r.id, "kind": r.kind, "status": r.status, "started_at": r.started_at,
             "finished_at": r.finished_at, "scope_key": r.scope_key,
             "plan_version": r.plan_version, "headline": (r.result or {}).get("headline"),
             "result_status": (r.result or {}).get("status"), "usage": r.usage,
             "error": r.error} for r in rows]


@router.get("/cards/{card_id}/insight/runs/{run_id}")
async def get_run(card_id: str, run_id: str, db: AsyncSession = Depends(get_db),
                  owner: str = Depends(current_user)):
    card = await _insight_card(db, card_id, owner)
    r = await db.get(InsightRun, run_id)
    if r is None or r.card_id != card.id:
        raise HTTPException(404, "Run not found")
    return {"id": r.id, "kind": r.kind, "status": r.status, "started_at": r.started_at,
            "finished_at": r.finished_at, "scope_key": r.scope_key,
            "plan_version": r.plan_version, "step_results": r.step_results or [],
            "result": r.result, "trace": r.trace or [], "usage": r.usage, "error": r.error}
