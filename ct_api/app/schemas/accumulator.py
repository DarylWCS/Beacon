from pydantic import BaseModel
from datetime import datetime


class EventSource(BaseModel):
    event_type: str
    field: str


class AccumulatorBase(BaseModel):
    id: str
    display_name: str
    type: str
    event_sources: list[EventSource] = []
    # ClickHouse predicate over fields shared by the event sources; validated on save
    filter: str = ""
    group_by: list[str] = []
    # Reserved for pre-aggregation (refreshable materialized view); not yet acted on
    preaggregate: bool = False


class AccumulatorCreate(AccumulatorBase):
    pass


class AccumulatorUpdate(BaseModel):
    display_name: str | None = None
    type: str | None = None
    event_sources: list[EventSource] | None = None
    filter: str | None = None
    group_by: list[str] | None = None
    preaggregate: bool | None = None


class AccumulatorResponse(AccumulatorBase):
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
