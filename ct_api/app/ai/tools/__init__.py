"""The tool package.

One registry, two consumers: the agent loop calls these in-process, and the MCP app
(Phase 4) exposes the same functions over HTTP. Nothing is implemented twice.

Conventions every tool follows:

* signature is `async def tool(ctx: ToolContext, **args) -> dict`;
* schemas are hand-written JSON Schema dicts rather than generated from signatures,
  because the same dict has to feed both the provider adapters and FastMCP;
* a tool NEVER raises for an expected failure. An unknown table, a malformed filter, a
  ClickHouse error -- all come back as `{"error": "..."}` so the model can read the
  message and correct itself. Raising would end the turn instead.
* `needs_write` marks the tools that change state, which is what the read-only MCP
  token filters on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from app.ai.providers import ToolDef


@dataclass
class ToolContext:
    """Everything a tool needs, plus per-turn state the loop owns.

    `known_tables` and `sql_retries` live here rather than in the tools because they
    are turn-scoped: the catalogue is loaded once per turn instead of once per query,
    and a retry budget that reset on every call would not be a budget.
    """
    db: object                          # AsyncSession
    ch_ai: Callable                     # app.ai.ch_ai.ch_ai_query
    # Measure builds (create_measure). None in tests and wherever ClickHouse is not wired:
    # the measure is then saved as a draft and built later.
    builder: object | None = None       # app.metrics.ch_builder.Builder
    ch_query: Callable | None = None    # app.clickhouse.ch_query (catalogue reads)
    owner: str = "maya"
    board_id: str | None = None
    row_limit: int = 200
    max_sql_retries: int = 3
    sql_retries: int = 0
    # Normalised SQL -> row count of every run_sql that succeeded this turn. The AI
    # question card's save_plan accepts only SQL the planner has run.
    sql_ok: dict[str, int] = field(default_factory=dict)
    # Per-caller state a special-purpose turn hands its tools (the insight card id).
    extras: dict = field(default_factory=dict)
    _known_tables: set[str] | None = field(default=None, repr=False)

    async def known_tables(self) -> set[str]:
        """Non-hidden `db.table` names, cached for the turn. The SQL guard's allowlist."""
        if self._known_tables is None:
            from sqlalchemy import select
            from app.models.ai_catalog import AiCatalogTable
            rows = (await self.db.execute(
                select(AiCatalogTable.database, AiCatalogTable.table_name)
                .where(AiCatalogTable.hidden.is_(False))
            )).all()
            self._known_tables = {f"{d}.{t}".lower() for d, t in rows}
        return self._known_tables


@dataclass(frozen=True)
class Tool:
    definition: ToolDef
    fn: Callable[..., Awaitable[dict]]

    @property
    def name(self) -> str:
        return self.definition.name


_REGISTRY: dict[str, Tool] = {}


_NOT_CHAT: set[str] = set()


def register(name: str, description: str, schema: dict, *,
             strict: bool = False, needs_write: bool = False, chat: bool = True):
    """Decorator that puts a function in the registry with its schema. `chat=False`
    keeps a tool out of the chat assistant's set: it is only offered when a turn names
    it (the AI question card's save_plan and report_answer)."""
    def wrap(fn):
        _REGISTRY[name] = Tool(
            definition=ToolDef(name=name, description=description, json_schema=schema,
                               strict=strict, needs_write=needs_write),
            fn=fn,
        )
        if not chat:
            _NOT_CHAT.add(name)
        return fn
    return wrap


def all_tools(include_write: bool = True) -> list[Tool]:
    """The chat assistant's tools, sorted by name so the tool block is byte-stable and
    the prompt cache holds."""
    tools = [t for n, t in _REGISTRY.items() if n not in _NOT_CHAT]
    if not include_write:
        tools = [t for t in tools if not t.definition.needs_write]
    return sorted(tools, key=lambda t: t.name)


def named(names) -> list[ToolDef]:
    """Exactly these tools, sorted by name; an unknown name is a programming error."""
    return [_REGISTRY[n].definition for n in sorted(names)]


def get(name: str) -> Tool | None:
    return _REGISTRY.get(name)


def definitions(include_write: bool = True) -> list[ToolDef]:
    return [t.definition for t in all_tools(include_write)]


def _load() -> None:
    """Import the modules so their decorators run. Called at the bottom of this file."""
    from app.ai.tools import catalog, insight, metrics, sql  # noqa: F401


_load()
