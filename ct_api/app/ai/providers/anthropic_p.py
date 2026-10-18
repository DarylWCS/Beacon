"""The Anthropic implementation.

Every Anthropic-specific detail lives here and nowhere else, so the agent loop stays
readable and a second provider needs no changes to it.

Five of those details are easy to get wrong and each is commented where it happens:

* prompt caching goes on the *last* tool and on the system block, because the cache is
  a prefix match and the render order is tools -> system -> messages;
* thinking display must be set explicitly -- the default on Opus 5 and later is
  "omitted", which in a streaming chat shows the user a long silent pause;
* a thinking block is bound to the conversation prefix that produced it (Opus 5.5 and
  later), and our system prompt is rebuilt each turn from a catalogue that can change
  mid-session, so stale blocks are dropped rather than failing the turn;
* `stop_reason == "refusal"` is checked before reading content;
* server-side fallbacks are opted into by default so a safety refusal degrades to an
  answer rather than failing the turn.
"""
from __future__ import annotations

from typing import AsyncIterator

from app.ai.providers import (
    Capabilities, ProviderError, ProviderEvent, TextDelta, ThinkingDelta,
    ToolCall, ToolDef, TurnEnd, resolve_api_key,
)
from app.ai.providers.schema import to_anthropic

# Opted into by default (design §4). Without it a safety classifier declining a request
# ends the turn; with it the request is re-routed and the user gets an answer.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Lets the request say what happens to a replayed thinking block whose prefix changed.
BINDING_BETA = "thinking-binding-controls-2026-08-01"

DEFAULT_CAPABILITIES: Capabilities = {
    "prompt_caching": True,
    "thinking": True,
    "parallel_tools": True,
    "strict_tools": True,
    "server_fallbacks": True,
    "max_context": 1_000_000,
}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, config, client=None):
        self.model = getattr(config, "model", "claude-opus-5-5")
        self.max_tokens = getattr(config, "max_tokens", 16000)
        overrides = getattr(config, "capabilities_override", None) or {}
        self.capabilities: Capabilities = {**DEFAULT_CAPABILITIES, **overrides}

        if client is not None:
            # Tests inject a fake; nothing else may, so a real run always needs a key.
            self._client = client
        else:
            import anthropic
            key = resolve_api_key(getattr(config, "api_key_env", "ANTHROPIC_API_KEY"))
            self._client = anthropic.AsyncAnthropic(api_key=key)

    # ------------------------------------------------------------------ request

    def _build_tools(self, tools: list[ToolDef]) -> list[dict]:
        """Sorted by name so the tool block is byte-stable and the cache prefix holds.

        The cache breakpoint goes on the last entry: tools render before system and
        messages, so marking the end of the tool list caches the whole tool set.
        """
        blocks = [to_anthropic(t) for t in sorted(tools, key=lambda t: t.name)]
        if blocks and self.capabilities["prompt_caching"]:
            blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
        return blocks

    def _build_system(self, system: str) -> list[dict]:
        block: dict = {"type": "text", "text": system}
        if self.capabilities["prompt_caching"]:
            block["cache_control"] = {"type": "ephemeral"}
        return [block]

    def _build_kwargs(self, *, system, messages, tools, effort, tool_choice=None,
                      thinking=None) -> dict:
        kwargs: dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": self._build_system(system),
            "messages": messages,
            "tools": self._build_tools(tools),
            "output_config": {"effort": effort},
        }
        if tool_choice:
            # A forced tool. The API refuses tool_choice "tool" together with thinking,
            # so a forced call never thinks (the AI question card's analyst wants neither).
            kwargs["tool_choice"] = {"type": "tool", "name": tool_choice}
            thinking = False
        betas: list[str] = []
        if self.capabilities["thinking"] and thinking is not False:
            # "summarized", not the default "omitted": the UI streams these as the
            # reasoning trace, and omitted would look like the assistant had stalled.
            #
            # block_binding: the system prompt carries the hot catalogue, which changes
            # when a measure or table is added. On Opus 5.5 an earlier turn's thinking
            # is tied to the exact system prompt it was produced under, and on accounts
            # created from 2026-08-31 a mismatch is a 400 -- one new measure would break
            # every open chat. drop_block discards the stale reasoning instead (the
            # turn's text and tool calls stay). Models without the check accept it.
            kwargs["thinking"] = {"type": "adaptive", "display": "summarized",
                                  "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
            betas.append(BINDING_BETA)
        if self.capabilities["server_fallbacks"]:
            betas.append(FALLBACK_BETA)
            kwargs["fallbacks"] = "default"
        if betas:
            kwargs["betas"] = betas
        return kwargs

    # ------------------------------------------------------------------ streaming

    async def stream_turn(
        self, *, system: str, messages: list[dict], tools: list[ToolDef], effort: str,
        tool_choice: str | None = None, thinking: bool | None = None,
    ) -> AsyncIterator[ProviderEvent]:
        kwargs = self._build_kwargs(system=system, messages=messages, tools=tools, effort=effort,
                                    tool_choice=tool_choice, thinking=thinking)
        try:
            async with self._client.beta.messages.stream(**kwargs) as stream:
                async for event in stream:
                    out = _map_stream_event(event)
                    if out is not None:
                        yield out
                final = await stream.get_final_message()
        except Exception as e:                       # transport, auth, rate limit
            raise ProviderError(str(e)) from e

        yield _map_final(final)


def _map_stream_event(event) -> ProviderEvent | None:
    """Anthropic stream events -> neutral deltas. Anything else is ignored here and
    picked up from the final message, so an SDK adding event types cannot break us."""
    if getattr(event, "type", None) != "content_block_delta":
        return None
    delta = getattr(event, "delta", None)
    kind = getattr(delta, "type", None)
    if kind == "text_delta":
        return TextDelta(text=delta.text)
    if kind == "thinking_delta":
        return ThinkingDelta(text=getattr(delta, "thinking", "") or "")
    return None


def _map_final(message) -> TurnEnd:
    stop = getattr(message, "stop_reason", "end_turn")

    # Checked before reading content: on a refusal the content is not an answer, and
    # treating it as one is how a declined request turns into a confident wrong reply.
    if stop == "refusal":
        details = getattr(message, "stop_details", None)
        return TurnEnd(
            stop_reason="refusal",
            content=list(getattr(message, "content", []) or []),
            usage=_usage(message),
            refusal_message=getattr(details, "explanation", None)
            or "The request was declined by a safety classifier.",
        )

    return TurnEnd(
        stop_reason=stop,
        content=list(getattr(message, "content", []) or []),
        usage=_usage(message),
    )


def tool_calls_from(content: list) -> list[ToolCall]:
    """Pull the tool_use blocks out of an assistant turn.

    Kept as a function rather than folded into TurnEnd because the loop needs the raw
    content to replay and the calls to execute, and they are different shapes.
    """
    calls = []
    for block in content or []:
        if getattr(block, "type", None) == "tool_use" or (
            isinstance(block, dict) and block.get("type") == "tool_use"
        ):
            get = block.get if isinstance(block, dict) else lambda k, d=None: getattr(block, k, d)
            calls.append(ToolCall(id=get("id"), name=get("name"), arguments=get("input") or {}))
    return calls


def _usage(message) -> dict:
    u = getattr(message, "usage", None)
    if u is None:
        return {}
    return {
        "input_tokens": getattr(u, "input_tokens", 0),
        "output_tokens": getattr(u, "output_tokens", 0),
        # Zero on the second turn of a session means a silent cache invalidator got
        # into the prefix -- usually a timestamp or an unsorted collection.
        "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0),
        "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0),
    }
