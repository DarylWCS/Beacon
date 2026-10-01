from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

ConnType = Literal["db2", "postgres", "snowflake", "clickhouse", "csv"]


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
    # False when the stored secret cannot be decrypted with the current CT_SECRET_KEY --
    # typically after the key was rotated or regenerated. The connection is still listed
    # and editable; re-entering the password fixes it.
    secrets_readable: bool = True
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}
