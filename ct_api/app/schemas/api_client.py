import re
from datetime import datetime

from pydantic import BaseModel, Field

VALID_SCOPE_PREFIXES = ("dataset:", "sql", "odata:")

# OData scopes (docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md):
# measures (kv_ views), dimensions, and detail sets, one view or all of them.
ODATA_MEASURES = "odata:measures"
ODATA_DIMENSIONS = "odata:dimensions"
_ODATA_SCOPE = re.compile(r"^odata:(measures|dimensions|detail:\*|detail:(rv|dv)_[a-z0-9_]+)$")

# Per-client OData settings: rows per page, the widest date window on a detail set,
# and the database the entity sets are read from.
PAGE_SIZE_MAX = 50_000
WINDOW_DAYS_MAX = 3_660
TENANT_DB_PATTERN = r"^[a-z_][a-z0-9_]*$"


def validate_scopes(scopes: list[str]) -> list[str]:
    for s in scopes:
        if s == "sql" or s.startswith("dataset:") or _ODATA_SCOPE.match(s):
            continue
        raise ValueError(f"invalid scope {s!r}")
    return scopes


def normalise_scopes(scopes: list[str]) -> list[str]:
    """A measure is not usable without its dimensions, so measures grants them too."""
    if ODATA_MEASURES in scopes and ODATA_DIMENSIONS not in scopes:
        return [*scopes, ODATA_DIMENSIONS]
    return scopes


class ApiClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    scopes: list[str] = Field(default_factory=list)
    rate_limit_per_min: int = 120
    max_result_rows: int = 100_000
    odata_page_size: int = Field(10_000, ge=1, le=PAGE_SIZE_MAX)
    max_window_days: int = Field(92, ge=1, le=WINDOW_DAYS_MAX)
    tenant_db: str = Field("ct_reporting", max_length=100, pattern=TENANT_DB_PATTERN)


class ApiClientUpdate(BaseModel):
    description: str | None = None
    enabled: bool | None = None
    scopes: list[str] | None = None
    rate_limit_per_min: int | None = None
    max_result_rows: int | None = None
    odata_page_size: int | None = Field(None, ge=1, le=PAGE_SIZE_MAX)
    max_window_days: int | None = Field(None, ge=1, le=WINDOW_DAYS_MAX)
    tenant_db: str | None = Field(None, max_length=100, pattern=TENANT_DB_PATTERN)


class ApiClientResponse(BaseModel):
    id: str
    name: str
    description: str | None
    enabled: bool
    key_prefix: str
    scopes: list[str]
    rate_limit_per_min: int
    max_result_rows: int
    odata_page_size: int
    max_window_days: int
    tenant_db: str
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None


class ApiClientCreated(ApiClientResponse):
    """Returned only from POST — the sole time the full key is visible."""
    api_key: str
