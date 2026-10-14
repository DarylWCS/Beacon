"""The provider seam.

Only Anthropic is implemented, so the job of these tests is to prove the seam is real
rather than decorative: the capability flags have to actually change the request, or the
degradation paths will be discovered the hard way when a second provider lands.

No test here touches the network or needs a key.
"""
import os
from types import SimpleNamespace

import pytest

from app.ai.providers import (
    Capabilities, ProviderError, TextDelta, ThinkingDelta, ToolDef, TurnEnd,
    get_provider, resolve_api_key,
)
from app.ai.providers.anthropic_p import (
    AnthropicProvider, _map_final, _map_stream_event, tool_calls_from,
)
from app.ai.providers.schema import to_anthropic, to_gemini, to_openai, validate_args

SCHEMA = {
    "type": "object",
    "properties": {
        "database": {"type": "string"},
        "table": {"type": "string"},
        "limit": {"type": "integer"},
    },
    "required": ["database", "table"],
    "additionalProperties": False,
}
TOOL = ToolDef(name="describe_table", description="Describe a table.",
               json_schema=SCHEMA, strict=True)


def cfg(**kw):
    base = dict(kind="anthropic", model="claude-opus-5-5", api_key_env="ANTHROPIC_API_KEY",
                capabilities_override={})
    base.update(kw)
    return SimpleNamespace(**base)


# ------------------------------------------------------------------ conversions

def test_anthropic_shape():
    out = to_anthropic(TOOL)
    assert out["name"] == "describe_table"
    assert out["input_schema"] == SCHEMA
    assert out["strict"] is True


def test_openai_shape_nests_under_function():
    out = to_openai(TOOL)
    assert out["type"] == "function"
    assert out["function"]["parameters"] == SCHEMA
    assert "input_schema" not in out["function"]


def test_gemini_drops_the_keywords_it_rejects():
    schema = {
        "type": "object",
        "properties": {"a": {"type": "string", "pattern": "^x", "maxLength": 4}},
        "required": ["a"],
        "additionalProperties": False,
        "$schema": "http://json-schema.org/draft-07/schema#",
    }
    out = to_gemini(ToolDef(name="t", description="d", json_schema=schema))["parameters"]
    assert "additionalProperties" not in out
    assert "$schema" not in out
    assert "pattern" not in out["properties"]["a"]
    assert "maxLength" not in out["properties"]["a"]
    # the meaningful parts survive
    assert out["type"] == "object"
    assert out["required"] == ["a"]
    assert out["properties"]["a"]["type"] == "string"


def test_gemini_collapses_a_union_and_says_so():
    schema = {"type": "object", "properties": {
        "v": {"oneOf": [{"type": "string"}, {"type": "integer"}]}}}
    out = to_gemini(ToolDef(name="t", description="d", json_schema=schema))["parameters"]
    v = out["properties"]["v"]
    assert v["type"] == "string"
    assert "accepted shapes" in v["description"]


def test_gemini_down_convert_is_recursive():
    schema = {"type": "object", "properties": {
        "rows": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"k": {"type": "string", "minLength": 1}}}}}}
    out = to_gemini(ToolDef(name="t", description="d", json_schema=schema))["parameters"]
    item = out["properties"]["rows"]["items"]
    assert "additionalProperties" not in item
    assert "minLength" not in item["properties"]["k"]


# ------------------------------------------------------------------ validation

def test_validate_accepts_good_arguments():
    assert validate_args(SCHEMA, {"database": "ct_master", "table": "v_scwt_task"}) == []


def test_validate_catches_a_missing_required_field():
    problems = validate_args(SCHEMA, {"database": "ct_master"})
    assert any("table" in p for p in problems)


def test_validate_catches_a_wrong_type():
    problems = validate_args(SCHEMA, {"database": "ct_master", "table": 7})
    assert any("expected string" in p for p in problems)


def test_validate_rejects_a_boolean_where_a_number_is_wanted():
    """bool subclasses int in Python; without the guard True passes as an integer."""
    problems = validate_args({"type": "integer"}, True)
    assert problems


def test_validate_checks_enums_and_nested_arrays():
    schema = {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["kpi", "bar"]},
        "cols": {"type": "array", "items": {"type": "object",
                                            "required": ["k"],
                                            "properties": {"k": {"type": "string"}}}},
    }}
    assert validate_args(schema, {"kind": "donut"}) != []
    assert validate_args(schema, {"cols": [{"k": "a"}, {}]}) != []
    assert validate_args(schema, {"kind": "bar", "cols": [{"k": "a"}]}) == []


# ------------------------------------------------------------------ request shape

def test_tools_are_sorted_and_the_last_one_carries_the_cache_breakpoint():
    """Sorted for byte-stability; the breakpoint goes last because tools render first."""
    p = AnthropicProvider(cfg(), client=object())
    tools = [ToolDef("zulu", "z", SCHEMA), ToolDef("alpha", "a", SCHEMA)]
    blocks = p._build_tools(tools)
    assert [b["name"] for b in blocks] == ["alpha", "zulu"]
    assert "cache_control" not in blocks[0]
    assert blocks[-1]["cache_control"] == {"type": "ephemeral"}


def test_thinking_display_is_summarized_not_the_default():
    """The default on Opus 5 is "omitted", which streams as a long silent pause."""
    p = AnthropicProvider(cfg(), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[TOOL], effort="medium")
    assert kwargs["thinking"]["type"] == "adaptive"
    assert kwargs["thinking"]["display"] == "summarized"


def test_stale_thinking_is_dropped_not_a_400():
    """The system prompt changes when the catalogue does; on Opus 5.5 a replayed block
    from before that change must be dropped, not fail every open chat."""
    p = AnthropicProvider(cfg(), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[], effort="medium")
    assert kwargs["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert "thinking-binding-controls-2026-08-01" in kwargs["betas"]


def test_server_fallbacks_are_on_by_default():
    p = AnthropicProvider(cfg(), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[TOOL], effort="medium")
    assert kwargs["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in kwargs["betas"]


def test_effort_is_passed_inside_output_config():
    p = AnthropicProvider(cfg(), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[TOOL], effort="low")
    assert kwargs["output_config"] == {"effort": "low"}


# ------------------------------------------------------------------ degradation

def test_disabling_prompt_caching_removes_every_cache_marker():
    """Proves the capability flag reaches the request rather than being decorative."""
    p = AnthropicProvider(cfg(capabilities_override={"prompt_caching": False}), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[TOOL], effort="medium")
    assert all("cache_control" not in b for b in kwargs["tools"])
    assert all("cache_control" not in b for b in kwargs["system"])


def test_disabling_thinking_removes_the_parameter_entirely():
    p = AnthropicProvider(cfg(capabilities_override={"thinking": False}), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[TOOL], effort="medium")
    assert "thinking" not in kwargs


def test_disabling_server_fallbacks_removes_the_beta():
    p = AnthropicProvider(cfg(capabilities_override={"server_fallbacks": False}), client=object())
    kwargs = p._build_kwargs(system="s", messages=[], tools=[TOOL], effort="medium")
    assert "fallbacks" not in kwargs
    assert "server-side-fallback-2026-07-01" not in kwargs.get("betas", [])


# ------------------------------------------------------------------ responses

def test_stream_events_map_to_neutral_deltas():
    text = SimpleNamespace(type="content_block_delta",
                           delta=SimpleNamespace(type="text_delta", text="hi"))
    think = SimpleNamespace(type="content_block_delta",
                            delta=SimpleNamespace(type="thinking_delta", thinking="hmm"))
    other = SimpleNamespace(type="message_start", delta=None)
    assert _map_stream_event(text) == TextDelta(text="hi")
    assert _map_stream_event(think) == ThinkingDelta(text="hmm")
    assert _map_stream_event(other) is None


def test_refusal_is_reported_as_a_stop_reason_not_content():
    msg = SimpleNamespace(
        stop_reason="refusal",
        stop_details=SimpleNamespace(explanation="declined"),
        content=[{"type": "text", "text": "ignore me"}],
        usage=SimpleNamespace(input_tokens=1, output_tokens=2,
                              cache_read_input_tokens=0, cache_creation_input_tokens=0),
    )
    end = _map_final(msg)
    assert isinstance(end, TurnEnd)
    assert end.stop_reason == "refusal"
    assert end.refusal_message == "declined"


def test_final_message_keeps_content_blocks_whole():
    """Replaying only the text would drop thinking and tool_use and break later turns."""
    blocks = [{"type": "thinking", "thinking": "..."},
              {"type": "tool_use", "id": "t1", "name": "run_sql", "input": {"sql": "SELECT 1"}}]
    msg = SimpleNamespace(stop_reason="tool_use", content=blocks, usage=None, stop_details=None)
    end = _map_final(msg)
    assert end.content == blocks
    assert end.stop_reason == "tool_use"


def test_tool_calls_are_extracted_from_dict_and_object_blocks():
    dict_blocks = [{"type": "text", "text": "x"},
                   {"type": "tool_use", "id": "a", "name": "run_sql", "input": {"sql": "SELECT 1"}}]
    calls = tool_calls_from(dict_blocks)
    assert len(calls) == 1 and calls[0].name == "run_sql"

    obj_blocks = [SimpleNamespace(type="tool_use", id="b", name="describe_table",
                                  input={"database": "ct"})]
    calls = tool_calls_from(obj_blocks)
    assert len(calls) == 1 and calls[0].id == "b"


def test_usage_includes_the_cache_read_counter():
    msg = SimpleNamespace(stop_reason="end_turn", content=[], stop_details=None,
                          usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                                                cache_read_input_tokens=900,
                                                cache_creation_input_tokens=0))
    assert _map_final(msg).usage["cache_read_input_tokens"] == 900


# ------------------------------------------------------------------ construction

def test_missing_credential_fails_loudly_and_names_the_variable():
    os.environ.pop("DEFINITELY_NOT_SET_KEY", None)
    with pytest.raises(ProviderError) as e:
        resolve_api_key("DEFINITELY_NOT_SET_KEY")
    assert "DEFINITELY_NOT_SET_KEY" in str(e.value)


def test_unimplemented_kinds_say_so_rather_than_failing_obscurely():
    for kind in ("openai", "gemini"):
        with pytest.raises(ProviderError) as e:
            get_provider(cfg(kind=kind))
        assert "Phase 6" in str(e.value)


def test_unknown_kind_is_rejected():
    with pytest.raises(ProviderError):
        get_provider(cfg(kind="llama"))


def test_capabilities_override_merges_rather_than_replaces():
    p = AnthropicProvider(cfg(capabilities_override={"parallel_tools": False}), client=object())
    caps: Capabilities = p.capabilities
    assert caps["parallel_tools"] is False
    assert caps["prompt_caching"] is True      # untouched keys keep their defaults
