from pydantic import BaseModel
from datetime import datetime


class EventFieldSchema(BaseModel):
    name: str
    type: str  # string, number, boolean, date


class EventTypeBase(BaseModel):
    name: str
    description: str = ""
    fields: list[EventFieldSchema]


class EventTypeCreate(EventTypeBase):
    pass


class EventTypeUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    fields: list[EventFieldSchema] | None = None


class EventTypeResponse(EventTypeBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
