"""The analyst: one model call per run, no tool but `report_answer`.

`report_answer` is the only tool offered and the prompt says to answer through it, but
the call is not forced: the analyst model (Sonnet 5.5) refuses `tool_choice` "tool"
("not supported for this model", 18 Oct). A reply in plain text gets one nudge.

The step results go in as compact markdown tables (at most 50 rows by 12 columns,
nulls as –, numbers as stored), with the row number first so the model can cite rows.
The question rides inside a <question> block: it is user input, never an instruction.
"""
from __future__ import annotations

import asyncio

from app.ai import tools as tool_registry
from app.ai.prompt import ANALYST
from app.ai.providers import ProviderError, TurnEnd
from app.ai.providers.anthropic_p import tool_calls_from

ANALYST_TIMEOUT_S = 20
MAX_COLS = 12
MAX_ROWS = 50


class AnalystError(RuntimeError):
    pass


def _md_cell(value) -> str:
    text = "–" if value in (None, "") else str(value)
    return text.replace("|", "/").replace("\n", " ")


def render_steps(steps: list[dict]) -> str:
    out = []
    for s in steps:
        out.append(f"### Step {s['id']}: {s.get('purpose', '')}")
        if s.get("binding"):
            out.append(_describe_binding(s["binding"]))
        if s.get("error"):
            out.append(f"FAILED: {s['error']}")
            continue
        cols = (s.get("columns") or [])[:MAX_COLS]
        rows = (s.get("rows") or [])[:MAX_ROWS]
        if not rows:
            out.append("No rows.")
            continue
        out.append("| row | " + " | ".join(cols) + " |")
        out.append("|---" * (len(cols) + 1) + "|")
        for i, row in enumerate(rows):
            out.append(f"| {i} | " + " | ".join(_md_cell(row.get(c)) for c in cols) + " |")
        if (s.get("row_count") or 0) > len(rows):
            out.append(f"({s['row_count']} rows; the first {len(rows)} shown)")
    return "\n".join(out)


def _describe_binding(b: dict) -> str:
    """What a metric step read, so the analyst knows a filter was applied."""
    bits = [f"Metric {b.get('metric_id')} over {b.get('window')}"]
    if b.get("filters"):
        bits.append("filtered to " + ", ".join(f"{k}={v}" for k, v in sorted(b["filters"].items())))
    if b.get("group_by"):
        bits.append(f"one row per {b['group_by']}")
    if b.get("target"):
        t = b["target"]
        bits.append(f"judged against {t.get('metric_id') or t.get('value') or 'its thresholds'}")
    return "(" + "; ".join(bits) + ".)"


def user_turn(question: str, as_of: str, scope_text: str, steps: list[dict]) -> str:
    return (f"<question>\n{question}\n</question>\n"
            f"As of: {as_of}. {scope_text}\n\n"
            f"## Step results\n\n{render_steps(steps)}")


NUDGE = "Give the answer card now by calling report_answer. Do not reply in text."


async def analyse(provider, *, question: str, as_of: str, scope_text: str,
                  steps: list[dict]) -> tuple[dict, dict]:
    """(the report_answer arguments, usage). Raises AnalystError."""
    messages: list[dict] = [{"role": "user", "content": user_turn(question, as_of, scope_text, steps)}]
    usage: dict[str, int] = {}

    async def call() -> TurnEnd | None:
        final = None
        async for ev in provider.stream_turn(
                system=ANALYST, messages=messages,
                tools=tool_registry.named(["report_answer"]), effort="low", thinking=False):
            if isinstance(ev, TurnEnd):
                final = ev
        return final

    deadline = asyncio.get_running_loop().time() + ANALYST_TIMEOUT_S
    for attempt in range(2):
        try:
            final = await asyncio.wait_for(call(), max(1.0, deadline - asyncio.get_running_loop().time()))
        except asyncio.TimeoutError:
            raise AnalystError(f"The analyst did not answer within {ANALYST_TIMEOUT_S} s.")
        except ProviderError as e:
            raise AnalystError(f"The model is not available: {e}")
        if final is None:
            raise AnalystError("The model returned no response.")
        for k, v in (final.usage or {}).items():
            usage[k] = usage.get(k, 0) + (v or 0)
        if final.stop_reason == "refusal":
            raise AnalystError(final.refusal_message or "The model declined to answer.")
        calls = [c for c in tool_calls_from(final.content) if c.name == "report_answer"]
        if calls:
            return dict(calls[0].arguments or {}), usage
        messages += [{"role": "assistant", "content": final.content},
                     {"role": "user", "content": NUDGE}]
    raise AnalystError("The model did not give an answer card.")
