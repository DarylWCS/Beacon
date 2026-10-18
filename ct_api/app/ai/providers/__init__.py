"""The seam between the agent loop and a model vendor.

Only Anthropic is implemented (decision 2026-09-13). The protocol exists anyway for two
reasons that pay for themselves immediately: the agent loop can be tested against a fake
with no network and no key, and the vendor-specific details stay in one file instead of
spreading through the loop.

The differences a second provider will bring are already known and recorded in the design
spec (§8d) -- OpenAI wants one `role:"tool"` message per call where Anthropic wants all
results in a single user message, and Gemini rejects JSON Schema keywords the others
accept. The protocol is shaped so neither needs the loop to change.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import AsyncIterator, Literal, Protocol, TypedDict


class Capabilities(TypedDict):
    """What a provider can do. The agent reads this and degrades rather than assuming."""
    prompt_caching: bool      # honours explicit cache breakpoints
    thinking: bool            # has a reasoning mode that can be surfaced
    parallel_tools: bool      # multiple tool calls in one assistant turn
    strict_tools: bool        # guarantees schema-valid tool arguments
    server_fallbacks: bool    # a refusal degrades server-side rather than failing
    max_context: int


@dataclass(frozen=True)
class ToolDef:
    """One tool, in a shape no vendor owns. providers/schema.py adapts it."""
    name: str
    description: str
    json_schema: dict
    strict: bool = False
    needs_write: bool = False


# ----------------------------------------------------------------- stream events

@dataclass(frozen=True)
class TextDelta:
    text: str
    type: Literal["text_delta"] = "text_delta"


@dataclass(frozen=True)
class ThinkingDelta:
    text: str
    type: Literal["thinking_delta"] = "thinking_delta"


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict
    type: Literal["tool_call"] = "tool_call"


@dataclass(frozen=True)
class TurnEnd:
    """`content` is the provider's own assistant blocks, replayed verbatim next turn.

    Storing or replaying only the text would drop thinking and tool_use blocks and
    silently break multi-turn reasoning, so the loop never unpacks this.
    """
    stop_reason: str                    # end_turn | tool_use | refusal | max_tokens | pause_turn
    content: list = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    refusal_message: str | None = None
    type: Literal["turn_end"] = "turn_end"


ProviderEvent = TextDelta | ThinkingDelta | ToolCall | TurnEnd


class ProviderError(RuntimeError):
    """Configuration or transport failure. Not a refusal -- that is a normal TurnEnd."""


class Provider(Protocol):
    name: str
    model: str
    capabilities: Capabilities

    def stream_turn(
        self, *, system: str, messages: list[dict], tools: list[ToolDef], effort: str,
        tool_choice: str | None = None, thinking: bool | None = None,
    ) -> AsyncIterator[ProviderEvent]:
        """`tool_choice` names a tool the model must call (the AI question card's
        analyst, which must answer through report_answer). `thinking=False` turns the
        reasoning mode off for this call; None keeps the provider's capability."""
        ...


# ----------------------------------------------------------------- construction

def resolve_api_key(api_key_env: str) -> str:
    """Read a credential by variable name.

    Fails here rather than on the first user message: a provider row pointing at an
    unset variable is a configuration error, and finding that out mid-conversation is
    a much worse experience than finding it out at startup.
    """
    key = os.environ.get(api_key_env, "")
    if not key:
        raise ProviderError(
            f"{api_key_env} is not set. The ai_providers row names the environment "
            f"variable to read; the value must be in the process environment."
        )
    return key


def get_provider(config) -> Provider:
    """Build a provider from an AiProvider row (or anything with the same attributes)."""
    from app.ai.providers.anthropic_p import AnthropicProvider

    kind = getattr(config, "kind", "anthropic")
    if kind == "anthropic":
        return AnthropicProvider(config)
    if kind in ("openai", "gemini"):
        raise ProviderError(
            f"provider kind {kind!r} is planned but not implemented yet (Phase 6). "
            f"Only 'anthropic' is available."
        )
    raise ProviderError(f"unknown provider kind: {kind!r}")
