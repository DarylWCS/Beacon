"""Runtime configuration for the model provider.

Only Anthropic is implemented today (see app/ai/providers/). The row exists so that
switching model, effort or endpoint is a config change rather than a redeploy, and so
that adding the OpenAI-compatible and Gemini implementations later needs no schema work.

**No secret is ever stored here.** `api_key_env` holds the *name* of an environment
variable; the value is read from the process environment at request time. A test asserts
this model has no column that could hold a key.
"""
from sqlalchemy import String, Integer, Boolean, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

PROVIDER_KINDS = ("anthropic", "openai", "gemini")


class AiProvider(Base, TimestampMixin):
    __tablename__ = "ai_providers"

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="anthropic")
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(120), nullable=False)

    # Set only for OpenAI-compatible endpoints (LM Studio, Ollama, vLLM). Null for
    # Anthropic and for OpenAI proper.
    base_url: Mapped[str | None] = mapped_column(String(300))
    # The NAME of an env var, e.g. "ANTHROPIC_API_KEY" -- never the key itself.
    api_key_env: Mapped[str] = mapped_column(String(120), nullable=False, default="ANTHROPIC_API_KEY")

    effort: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    max_tool_rounds: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    # Forces a capability off for testing the degradation paths, or on where a local
    # model genuinely supports something the default for its kind does not.
    capabilities_override: Mapped[dict] = mapped_column(JSON, default=dict)

    notes: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
