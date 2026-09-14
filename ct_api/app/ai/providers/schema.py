"""Tool schemas, and argument validation for providers that cannot guarantee them.

Pure. Two jobs:

1. Convert one neutral ToolDef into a vendor's shape. Only the Anthropic conversion is
   used today; the OpenAI and Gemini converters are here because writing them alongside
   the first one is what proves the neutral shape is actually neutral, and because the
   Gemini down-converter is the awkward one worth getting right while the rules are
   fresh. Both are covered by tests and neither is wired to a client.

2. Validate tool arguments against the schema. Anthropic's `strict: true` makes this
   redundant there, but a provider without it hands the loop arbitrary JSON, and a
   malformed call must become a correctable error rather than a 500.
"""
from __future__ import annotations

import copy
from typing import Any

from app.ai.providers import ToolDef

# JSON Schema keywords Gemini's FunctionDeclaration rejects. Sending them is an error,
# not a warning, so they are removed rather than passed through and hoped for.
_GEMINI_UNSUPPORTED = frozenset({
    "$schema", "$id", "$ref", "$defs", "definitions", "additionalProperties",
    "oneOf", "anyOf", "allOf", "not", "const", "examples", "default",
    "patternProperties", "dependencies", "if", "then", "else",
    "minLength", "maxLength", "pattern", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minItems", "maxItems", "uniqueItems",
})


# ----------------------------------------------------------------- conversions

def to_anthropic(tool: ToolDef) -> dict:
    out: dict[str, Any] = {
        "name": tool.name,
        "description": tool.description,
        "input_schema": tool.json_schema,
    }
    if tool.strict:
        out["strict"] = True
    return out


def to_openai(tool: ToolDef) -> dict:
    fn: dict[str, Any] = {
        "name": tool.name,
        "description": tool.description,
        "parameters": tool.json_schema,
    }
    if tool.strict:
        fn["strict"] = True
    return {"type": "function", "function": fn}


def to_gemini(tool: ToolDef) -> dict:
    return {
        "name": tool.name,
        "description": tool.description,
        "parameters": _down_convert(tool.json_schema),
    }


def _down_convert(schema: dict) -> dict:
    """Strip what Gemini rejects, recursively, keeping the schema meaningful.

    A union collapses to its first branch with a note appended to the description, so
    the model still learns the shape rather than being handed a silently truncated one.
    """
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in ("oneOf", "anyOf") and isinstance(value, list) and value:
            collapsed = _down_convert(copy.deepcopy(value[0]))
            out.update(collapsed)
            note = f"One of {len(value)} accepted shapes; the first is described here."
            out["description"] = f"{out.get('description', '')} {note}".strip()
            continue
        if key in _GEMINI_UNSUPPORTED:
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {k: _down_convert(v) for k, v in value.items()}
        elif key == "items" and isinstance(value, dict):
            out[key] = _down_convert(value)
        elif isinstance(value, dict):
            out[key] = _down_convert(value)
        else:
            out[key] = value
    return out


# ----------------------------------------------------------------- validation

_JSON_TYPES = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def validate_args(schema: dict, args: Any) -> list[str]:
    """Return a list of problems, empty when the arguments fit.

    Deliberately shallow -- required keys, types, enums and nested objects/arrays. It
    exists to turn a malformed tool call into a message the model can act on, not to be
    a complete JSON Schema implementation.
    """
    return _check(schema, args, path="")


def _check(schema: dict, value: Any, path: str) -> list[str]:
    if not isinstance(schema, dict):
        return []
    problems: list[str] = []
    where = path or "arguments"

    expected = schema.get("type")
    if expected:
        py = _JSON_TYPES.get(expected)
        # bool is a subclass of int in Python; a boolean is not a number here
        if expected in ("number", "integer") and isinstance(value, bool):
            return [f"{where}: expected {expected}, got boolean"]
        if py and not isinstance(value, py):
            got = type(value).__name__
            return [f"{where}: expected {expected}, got {got}"]

    if "enum" in schema and value not in schema["enum"]:
        allowed = ", ".join(repr(v) for v in schema["enum"])
        problems.append(f"{where}: {value!r} is not one of {allowed}")

    if expected == "object" and isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                problems.append(f"{where}: missing required field {key!r}")
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                problems.extend(_check(sub, value[key], f"{where}.{key}"))

    if expected == "array" and isinstance(value, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for i, item in enumerate(value):
                problems.extend(_check(item_schema, item, f"{where}[{i}]"))

    return problems
