import re

from pydantic import BaseModel, ConfigDict, Field

_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")


class TenantCreate(BaseModel):
    id: int = Field(ge=1, le=65535)      # tenant_id is UInt16 in ClickHouse
    name: str = Field(min_length=1, max_length=100)
    timezone: str
    enabled: bool = True


class TenantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str | None = None
    enabled: bool | None = None
    # null clears the cap
    insight_daily_tokens: int | None = Field(default=None, ge=0)


class TenantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    timezone: str
    enabled: bool
    insight_daily_tokens: int | None = None
    note: str = ""


class CompanyUpsert(BaseModel):
    name: str = Field(default="", max_length=100)
    enabled: bool = True


class CompanyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tenant_id: int
    company_code: str
    name: str
    enabled: bool


class DiscoverResponse(BaseModel):
    added: list[str]
    companies: list[CompanyResponse]


class UserTenantUpdate(BaseModel):
    tenant_id: int


class UserTenantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user: str
    tenant_id: int


class ReaderUpdate(BaseModel):
    tenant_id: int


class ReaderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    clickhouse_user: str
    tenant_id: int


class ReaderSyncResponse(BaseModel):
    readers: list[ReaderResponse]
    synced: bool
    sync_error: str = ""


class ScopeResponse(BaseModel):
    user: str
    tenant_id: int
    tenant_name: str
    timezone: str


def check_company_code(code: str) -> str:
    """cpy_cd as CSnx stores it: short, no spaces. Raises ValueError otherwise."""
    if not _CODE_RE.match(code):
        raise ValueError(f"{code!r} is not a company code")
    return code
