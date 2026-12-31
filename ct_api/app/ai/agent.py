"""The agent loop.

A manual loop rather than an SDK tool runner, for four reasons: the runner does not
auto-resume `pause_turn`, it keeps its own hidden copy of the history we need to
persist, it is Anthropic-only, and we need an event per tool call to stream a real
trace instead of an animated guess.

The loop never imports a vendor SDK. Everything Anthropic-specific is behind
`providers/anthropic_p.py`, and the capability flags below are what let this code stay
the same when a second provider lands.

Two invariants the loop must not break:

* the assistant's content is appended **whole** -- thinking and tool_use blocks
  included -- because replaying only the text silently breaks multi-turn reasoning;
* every tool result from one assistant turn goes back in a **single** user message on
  Anthropic. Splitting them trains the model out of parallel calls. (OpenAI wants the
  opposite, which is exactly why the shaping belongs in the provider.)
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.ai import tools as tool_registry
from app.ai.prompt import CatalogCache, render_board_context, render_hot_catalog
from app.ai.providers import ProviderError, TextDelta, ThinkingDelta, TurnEnd
from app.ai.providers.anthropic_p import tool_calls_from
from app.ai.providers.schema import validate_args
from app.ai.tools import ToolContext
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogTable, AiGlossaryTerm, AiQueryExample
from app.models.ai_chat import ChatMessage, ChatSession
from app.models.atlas import Board
from app.models.metric import Metric

_catalog_cache = CatalogCache()
# One rendered prefix per alternative behaviour section (the insight planner's), so a
# planner run never evicts the chat's cached prompt.
_behaviour_caches: dict[str, CatalogCache] = {}


# --------------------------------------------------------------------- events

@dataclass
class Event:
    """One SSE frame. `type` is the event name the UI switches on."""
    type: str
    data: dict = field(default_factory=dict)

    @staticmethod
    def step(label: str, status: str = "running", id: str = "") -> "Event":
        return Event("step", {"id": id, "label": label, "status": status})

    @staticmethod
    def text(delta: str) -> "Event":
        return Event("text", {"delta": delta})

    @staticmethod
    def error(kind: str, message: str) -> "Event":
        return Event("error", {"kind": kind, "message": message})


# --------------------------------------------------------------------- labels

def _label_for(name: str, args: dict) -> str:
    """A human sentence for the trace. The user reads these, not tool names."""
    if name == "search_catalog":
        return f"Searched the catalogue for “{args.get('query', '')}”"
    if name == "describe_table":
        return f"Looked up {args.get('database')}.{args.get('table')}"
    if name == "sample_values":
        return f"Checked the values in {args.get('column')}"
    if name == "find_examples":
        return "Looked for a similar saved query"
    if name == "run_sql":
        return args.get("purpose") or "Ran a query"
    if name == "list_metrics":
        return "Checked the existing metrics"
    if name == "list_measures":
        return "Checked the existing measures"
    if name == "create_measure":
        return f"Defined the measure {args.get('id')}"
    if name == "create_metric":
        return f"Defined the metric {args.get('id')}"
    if name == "preview_metric":
        return f"Previewed {args.get('metric_id')} over {args.get('window')}"
    if name == "bind_card":
        return f"Built the {args.get('type')} card “{args.get('title')}”"
    if name == "create_table_card":
        return f"Built the table “{args.get('title')}”"
    if name == "list_board_cards":
        return "Looked at what is already on the board"
    if name == "create_insight_card":
        return f"Added the AI question card “{args.get('title')}”"
    if name == "save_plan":
        return "Saved the plan"
    if name == "report_answer":
        return "Wrote the answer"
    return name.replace("_", " ").capitalize()


def _completion_label(name: str, result: dict, base: str) -> str:
    if result.get("error"):
        return f"{base} — {result['error'][:90]}"
    if name == "run_sql":
        return f"{base} · {result.get('row_count', 0)} rows · {result.get('elapsed_ms', 0)} ms"
    if name == "search_catalog":
        return f"{base} · {len(result.get('results', []))} matches"
    return base


# --------------------------------------------------------------------- prompt

async def build_system_prompt(db, behaviour: str | None = None) -> str:
    cache = _catalog_cache if behaviour is None else \
        _behaviour_caches.setdefault(behaviour, CatalogCache())
    cached = cache.get()
    if cached is not None:
        return cached
    tables = (await db.execute(
        select(AiCatalogTable).where(AiCatalogTable.hidden.is_(False)))).scalars().all()
    metrics = (await db.execute(select(Metric))).scalars().all()
    measures = (await db.execute(select(Accumulator))).scalars().all()
    glossary = (await db.execute(select(AiGlossaryTerm))).scalars().all()
    examples = (await db.execute(
        select(AiQueryExample).where(AiQueryExample.verified.is_(True)))).scalars().all()
    return cache.put(render_hot_catalog(
        tables=tables, metrics=metrics, measures=measures,
        glossary=glossary, examples=examples, behaviour=behaviour))


def reset_catalog_cache() -> None:
    """Called after a catalogue write so the next turn re-renders."""
    _catalog_cache.clear()
    for c in _behaviour_caches.values():
        c.clear()


# --------------------------------------------------------------------- history

async def load_session(db, session_id: str | None, owner: str,
                       board_id: str | None) -> ChatSession:
    if session_id:
        s = (await db.execute(select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.owner == owner))).scalar_one_or_none()
        if s is not None:
            return s
    s = ChatSession(owner=owner, board_id=board_id)
    db.add(s)
    await db.flush()
    return s


async def load_history(db, session_id: str) -> list[dict]:
    rows = (await db.execute(
        select(ChatMessage).where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.seq))).scalars().all()
    return [{"role": m.role, "content": m.content} for m in rows]


async def _next_seq(db, session_id: str) -> int:
    top = await db.scalar(
        select(func.max(ChatMessage.seq)).where(ChatMessage.session_id == session_id))
    return 0 if top is None else top + 1


async def append_message(db, session_id: str, role: str, content: list,
                         usage: dict | None = None) -> None:
    db.add(ChatMessage(session_id=session_id, seq=await _next_seq(db, session_id),
                       role=role, content=content, usage=usage))
    await db.flush()


# --------------------------------------------------------------------- the loop

async def run_turn(*, db, provider, ch_ai, text: str, owner: str = "maya",
                   board_id: str | None = None, session_id: str | None = None,
                   effort: str = "medium", max_tool_rounds: int = 12,
                   row_limit: int = 200, max_sql_retries: int = 3,
                   tool_names: list[str] | None = None, behaviour: str | None = None,
                   stop_after_tool: str | None = None, persist: bool = True,
                   extras: dict | None = None) -> AsyncIterator[Event]:
    """One chat turn. The keyword options after `max_sql_retries` are for turns that
    are not chat (the AI question card's planner); their defaults are the chat:

    * `tool_names` offers exactly these tools, and a call to any other is refused;
    * `behaviour` replaces the BEHAVIOUR section of the system prompt;
    * `stop_after_tool` ends the turn once that tool has succeeded;
    * `persist=False` writes no chat session or messages (the caller keeps a trace);
    * `extras` is handed to the tools as `ctx.extras`.
    """
    caps = provider.capabilities

    session = await load_session(db, session_id, owner, board_id) if persist else None
    if session is not None:
        # What the chat list shows: the first question, and when it was last used.
        session.title = session.title or " ".join(text.split())[:200] or None
        session.last_activity_at = datetime.now(timezone.utc)
        yield Event("session", {"id": session.id})

    async def append(role: str, content: list, usage: dict | None = None) -> None:
        if session is not None:
            await append_message(db, session.id, role, content, usage=usage)

    board = None
    cards: list = []
    if board_id:
        board = (await db.execute(
            select(Board).options(selectinload(Board.cards))
            .where(Board.id == board_id, Board.owner == owner))).scalar_one_or_none()
        if board is not None:
            cards = list(board.cards)

    system = await build_system_prompt(db, behaviour)
    history = await load_history(db, session.id) if session is not None else []

    # Board context rides with the user turn, never in the cached prefix: it changes
    # every time a card is added, which would invalidate the whole prompt.
    context = render_board_context(board, cards)
    user_content = f"{context}\n\n{text}".strip() if context else text
    await append("user", [{"type": "text", "text": user_content}])

    messages = history + [{"role": "user", "content": user_content}]
    from app.clickhouse import ch_query
    from app.metrics.ch_builder import Builder
    ctx = ToolContext(db=db, ch_ai=ch_ai, owner=owner, board_id=board_id,
                      row_limit=row_limit, max_sql_retries=max_sql_retries,
                      builder=Builder(), ch_query=ch_query, extras=dict(extras or {}))
    if tool_names is None:
        definitions = tool_registry.definitions()
        allowed = None
    else:
        definitions = tool_registry.named(tool_names)
        allowed = set(tool_names)
    usage_total: dict[str, int] = {}
    stopped = False

    for _round in range(max_tool_rounds):
        final: TurnEnd | None = None
        try:
            async for ev in provider.stream_turn(system=system, messages=messages,
                                                 tools=definitions, effort=effort):
                if isinstance(ev, TextDelta):
                    yield Event.text(ev.text)
                elif isinstance(ev, ThinkingDelta):
                    yield Event("thinking", {"delta": ev.text})
                elif isinstance(ev, TurnEnd):
                    final = ev
        except ProviderError as e:
            yield Event.error("provider", str(e))
            await db.commit()
            return
        except asyncio.CancelledError:
            await db.commit()
            raise

        if final is None:
            yield Event.error("provider", "The model returned no response.")
            await db.commit()
            return

        for k, v in (final.usage or {}).items():
            usage_total[k] = usage_total.get(k, 0) + (v or 0)

        # Checked before the content is used for anything: on a refusal the content is
        # not an answer, and treating it as one turns a decline into a confident reply.
        if final.stop_reason == "refusal" and not caps["server_fallbacks"]:
            await append("assistant", _plain(final.content), usage=final.usage)
            yield Event.error("refusal", final.refusal_message or "The request was declined.")
            await db.commit()
            return

        await append("assistant", _plain(final.content), usage=final.usage)
        messages.append({"role": "assistant", "content": final.content})

        if final.stop_reason == "pause_turn":
            # A long server-side step paused the turn; sending the content back resumes it.
            continue
        if final.stop_reason != "tool_use":
            if final.stop_reason == "max_tokens":
                yield Event.error("max_tokens", "The answer was cut short. Ask for less at once.")
            break

        calls = tool_calls_from(final.content)
        if not calls:
            break
        if not caps["parallel_tools"]:
            calls = calls[:1]

        for call in calls:
            yield Event.step(_label_for(call.name, call.arguments), "running", call.id)

        results = await asyncio.gather(*[_execute(ctx, c, caps, allowed) for c in calls])

        blocks = []
        for call, (result, is_error) in zip(calls, results):
            base = _label_for(call.name, call.arguments)
            yield Event.step(_completion_label(call.name, result, base),
                             "error" if is_error else "done", call.id)

            if call.name in ("run_sql", "create_table_card") and result.get("sql"):
                yield Event("sql", {"sql": result["sql"],
                                    "rows": result.get("row_count"),
                                    "ms": result.get("elapsed_ms")})
            if result.get("created") == "card":
                card = await _card_payload(db, result["card_id"])
                if card:
                    yield Event("card", card)
                reset_catalog_cache()

            blocks.append({"type": "tool_result", "tool_use_id": call.id,
                           "content": _stringify(result), "is_error": is_error})
            if call.name == stop_after_tool and not is_error:
                stopped = True
            if call.name == "save_plan" and not is_error:
                yield Event("plan", result)

        # One user message with every result. Splitting them teaches the model to stop
        # calling tools in parallel, which costs a round trip on every later turn.
        results_message = {"role": "user", "content": blocks}
        await append("user", blocks)
        messages.append(results_message)
        if stopped:
            break
    else:
        yield Event.error(
            "tool_rounds",
            f"Stopped after {max_tool_rounds} tool rounds without finishing. "
            f"The question may need to be narrower.")

    await db.commit()
    yield Event("done", {"usage": usage_total,
                         "session_id": session.id if session is not None else None})


async def _execute(ctx: ToolContext, call, caps, allowed: set[str] | None = None
                   ) -> tuple[dict, bool]:
    """Run one tool. Never raises: an exception here would end the turn, where an
    error result lets the model correct itself."""
    tool = tool_registry.get(call.name)
    if tool is None or (allowed is not None and call.name not in allowed):
        return {"error": f"No tool named {call.name!r}."}, True

    if not caps["strict_tools"]:
        problems = validate_args(tool.definition.json_schema, call.arguments)
        if problems:
            return {"error": "The arguments did not match the tool's schema: "
                             + "; ".join(problems)}, True
    try:
        result = await tool.fn(ctx, **(call.arguments or {}))
    except TypeError as e:
        return {"error": f"The arguments did not fit {call.name}: {e}"}, True
    except Exception as e:
        return {"error": f"{call.name} failed: {e}"}, True
    return result, bool(isinstance(result, dict) and result.get("error"))


async def _card_payload(db, card_id: str) -> dict | None:
    from app.models.atlas import Card
    from app.schemas.atlas import CardResponse
    card = (await db.execute(select(Card).where(Card.id == card_id))).scalar_one_or_none()
    if card is None:
        return None
    return CardResponse.model_validate(card).model_dump(mode="json")


def _stringify(result: Any) -> str:
    import json
    try:
        return json.dumps(result, default=str)
    except Exception:
        return str(result)


def _plain(content: list) -> list:
    """Content blocks as plain JSON for the transcript column.

    SDK block objects are not JSON-serialisable, but the *shape* has to survive intact
    so a later turn can replay them.
    """
    out = []
    for block in content or []:
        if isinstance(block, dict):
            out.append(block)
        elif hasattr(block, "model_dump"):
            out.append(block.model_dump(mode="json"))
        else:
            out.append({"type": getattr(block, "type", "text"),
                        "text": str(getattr(block, "text", block))})
    return out
