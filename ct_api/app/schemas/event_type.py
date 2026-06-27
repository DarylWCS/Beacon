from pydantic import BaseModel
from datetime import datetime


class EventFieldSchema(BaseModel):
    name: str
    type: str  # string, number, boolean, date


class EventTypeBase(BaseModel):
    name: str
    description: str = ""
    fields: list[EventFieldSchema]
    enable_current_table: bool = False
    current_entity_key: list[str] = []
    current_version_field: str | None = None


class EventTypeCreate(EventTypeBase):
    pass


class EventTypeUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    fields: list[EventFieldSchema] | None = None
    enable_current_table: bool | None = None
    current_entity_key: list[str] | None = None
    current_version_field: str | None = None


class EventTypeResponse(EventTypeBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
