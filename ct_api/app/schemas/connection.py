from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ConnType = Literal["db2", "postgres", "snowflake", "clickhouse"]


class ConnectionCreate(BaseModel):
    name: str
    description: str | None = None
    conn_type: ConnType
    enabled: bool = True
    # flat dict of all params + secrets; server splits via connections_spec
    fields: dict = Field(default_factory=dict)


class ConnectionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    # only keys present are updated; blank secret value preserves the stored one
    fields: dict | None = None


class ConnectionResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    conn_type: ConnType
    enabled: bool
    params: dict = Field(default_factory=dict)
    has_secret: dict[str, bool] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}
