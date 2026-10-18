"""Resolving which provider a turn runs on.

The provider row is configuration, so it lives in the database and can be changed
without a redeploy. When there is no row -- a fresh install -- the defaults in
app/ai/config.py stand in, so the assistant works before anyone has configured it.

Credentials are never in that row. `api_key_env` names an environment variable and the
value is read from the process, which is why an unconfigured install fails with a clear
message about the variable rather than a 401 from the vendor.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.config import ai_settings
from app.ai.providers import Provider, ProviderError, get_provider
from app.models.ai_provider import AiProvider


@dataclass
class ResolvedProvider:
    provider: Provider
    effort: str
    max_tool_rounds: int


async def resolve_provider(db: AsyncSession, model: str | None = None) -> ResolvedProvider:
    """The default provider row, or the built-in defaults when none exists. `model`
    runs the same provider (key, capabilities) on another model; the row is not changed."""
    row = (await db.execute(
        select(AiProvider)
        .where(AiProvider.enabled.is_(True), AiProvider.is_default.is_(True))
    )).scalar_one_or_none()

    if row is None:
        row = (await db.execute(
            select(AiProvider).where(AiProvider.enabled.is_(True))
            .order_by(AiProvider.id).limit(1))).scalar_one_or_none()

    if row is None:
        row = AiProvider(
            id="default", kind="anthropic", display_name="Claude",
            model=ai_settings.ai_model, api_key_env="ANTHROPIC_API_KEY",
            effort=ai_settings.ai_effort,
            max_tool_rounds=ai_settings.ai_max_tool_rounds,
            capabilities_override={}, enabled=True, is_default=True,
        )

    config = row
    if model:
        from types import SimpleNamespace
        config = SimpleNamespace(
            kind=row.kind, model=model, api_key_env=row.api_key_env,
            capabilities_override=row.capabilities_override,
            **({"max_tokens": row.max_tokens} if getattr(row, "max_tokens", None) else {}))
    return ResolvedProvider(
        provider=get_provider(config),
        effort=row.effort or ai_settings.ai_effort,
        max_tool_rounds=row.max_tool_rounds or ai_settings.ai_max_tool_rounds,
    )


def provider_unavailable_message(error: Exception) -> str:
    """One sentence a user can act on, rather than a stack trace."""
    if isinstance(error, ProviderError):
        return str(error)
    return f"The assistant is not available: {error}"
