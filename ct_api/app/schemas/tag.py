from pydantic import BaseModel
from datetime import datetime


class TagBase(BaseModel):
    name: str
    color: str
    description: str = ""


class TagCreate(TagBase):
    pass


class TagUpdate(BaseModel):
    name: str | None = None
    color: str | None = None
    description: str | None = None


class TagResponse(TagBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
