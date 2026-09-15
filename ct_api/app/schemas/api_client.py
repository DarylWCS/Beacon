from datetime import datetime

from pydantic import BaseModel, Field

VALID_SCOPE_PREFIXES = ("dataset:", "sql")


def validate_scopes(scopes: list[str]) -> list[str]:
    for s in scopes:
        if s != "sql" and not s.startswith("dataset:"):
            raise ValueError(f"invalid scope {s!r}")
    return scopes


class ApiClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    scopes: list[str] = Field(default_factory=list)
    rate_limit_per_min: int = 120
    max_result_rows: int = 100_000


class ApiClientUpdate(BaseModel):
    description: str | None = None
    enabled: bool | None = None
    scopes: list[str] | None = None
    rate_limit_per_min: int | None = None
    max_result_rows: int | None = None


class ApiClientResponse(BaseModel):
    id: str
    name: str
    description: str | None
    enabled: bool
    key_prefix: str
    scopes: list[str]
    rate_limit_per_min: int
    max_result_rows: int
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None


class ApiClientCreated(ApiClientResponse):
    """Returned only from POST — the sole time the full key is visible."""
    api_key: str
