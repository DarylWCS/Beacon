"""Settings for the assistant.

Separate from app/config.py on purpose: those settings are about reaching the database
and are needed by every request, these are about the model and are needed by one
router. Keeping them apart means a missing ANTHROPIC_API_KEY cannot stop the config
API from booting.
"""
from pydantic_settings import BaseSettings


class AiSettings(BaseSettings):
    # Credentials are read from the environment by name; app/models/ai_provider.py
    # stores the *name* of the variable, never the value.
    anthropic_api_key: str = ""

    # Defaults for the provider row seeded at first boot. A row in ai_providers wins.
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "medium"

    # Loop bounds. max_tool_rounds stops a confused model looping; max_sql_retries lets
    # it correct a ClickHouse error twice before it has to ask the user instead.
    ai_max_tool_rounds: int = 12
    ai_max_sql_retries: int = 3

    # Row cap applied by app/ai/sql_guard.py. Lowering a model-supplied LIMIT is the
    # only rewrite the guard performs.
    ai_sql_row_limit: int = 200

    # How long a rendered hot catalogue is reused before re-rendering. The render is
    # byte-stable, so a re-render with unchanged inputs does not break the prompt cache.
    ai_catalog_ttl_s: int = 300

    ai_request_timeout_s: int = 180

    # MCP (Phase 4). Unset disables that tier rather than allowing anonymous access.
    ai_mcp_auth: str = ""
    ai_mcp_token_ro: str = ""
    ai_mcp_token_rw: str = ""

    model_config = {"env_file": ".env", "extra": "ignore"}


ai_settings = AiSettings()
