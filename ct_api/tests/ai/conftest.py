"""A fake provider that replays scripted turns.

It sits at the protocol boundary, so every agent test is provider-agnostic and the
vendor specifics are tested once in test_providers.py.

No test in this repo calls a real API.
"""
import pytest

from app.ai.providers import Capabilities, TextDelta, ThinkingDelta, TurnEnd

DEFAULT_CAPS: Capabilities = {
    "prompt_caching": True,
    "thinking": True,
    "parallel_tools": True,
    "strict_tools": True,
    "server_fallbacks": True,
    "max_context": 1_000_000,
}


def text_turn(text="Done.", stop="end_turn"):
    return {"text": text, "content": [{"type": "text", "text": text}], "stop_reason": stop}


def tool_turn(*calls, text=""):
    """calls: (id, name, arguments) tuples. More than one exercises parallel tool use."""
    content = []
    if text:
        content.append({"type": "text", "text": text})
    for cid, name, args in calls:
        content.append({"type": "tool_use", "id": cid, "name": name, "input": args})
    return {"text": text, "content": content, "stop_reason": "tool_use"}


def refusal_turn(message="Declined."):
    return {"text": "", "content": [{"type": "text", "text": "ignore"}],
            "stop_reason": "refusal", "refusal_message": message}


class FakeProvider:
    name = "fake"
    model = "fake-model"

    def __init__(self, script, capabilities=None, thinking_text=None):
        self.script = list(script)
        self.capabilities = {**DEFAULT_CAPS, **(capabilities or {})}
        self.thinking_text = thinking_text
        self.requests = []          # every (system, messages, tools, effort) seen

    async def stream_turn(self, *, system, messages, tools, effort, tool_choice=None,
                          thinking=None):
        self.requests.append({"system": system,
                              "messages": [dict(m) for m in messages],
                              "tools": tools, "effort": effort,
                              "tool_choice": tool_choice, "thinking": thinking})
        if not self.script:
            turn = text_turn("No more scripted turns.")
        else:
            turn = self.script.pop(0)

        if self.thinking_text:
            yield ThinkingDelta(text=self.thinking_text)
        if turn.get("text"):
            yield TextDelta(text=turn["text"])
        yield TurnEnd(stop_reason=turn["stop_reason"],
                      content=turn["content"],
                      usage={"input_tokens": 100, "output_tokens": 20,
                             "cache_read_input_tokens": 90},
                      refusal_message=turn.get("refusal_message"))

    @property
    def last_request(self):
        return self.requests[-1] if self.requests else None


class ExplodingProvider:
    """Raises on the first call, to exercise the transport-failure path."""
    name = "boom"
    model = "boom"
    capabilities = DEFAULT_CAPS

    async def stream_turn(self, **kwargs):
        from app.ai.providers import ProviderError
        raise ProviderError("connection reset")
        yield       # pragma: no cover - makes this an async generator


@pytest.fixture
def fake_ch():
    from app.ai.ch_ai import ChResult

    def run(sql, params=None):
        return ChResult(columns=("task_status", "n"), rows=[("C", 220353)], elapsed_ms=4)
    return run
