from pydantic import BaseModel
from datetime import datetime


class AccumulatorBase(BaseModel):
    id: str
    display_name: str
    type: str
    source_field: str | None = None
    filter: str = ""
    group_by: list[str] = []


class AccumulatorCreate(AccumulatorBase):
    pass


class AccumulatorUpdate(BaseModel):
    display_name: str | None = None
    type: str | None = None
    source_field: str | None = None
    filter: str | None = None
    group_by: list[str] | None = None


class AccumulatorResponse(AccumulatorBase):
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
