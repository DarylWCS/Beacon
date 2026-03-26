from pydantic import BaseModel
from datetime import datetime


class LifecycleEventSchema(BaseModel):
    name: str
    event_type: str
    timestamp_field: str = "timestamp"


class TimingMetricSchema(BaseModel):
    name: str
    from_event: str
    to_event: str
    unit: str = "hours"  # hours, minutes, days


class EntityTrackerBase(BaseModel):
    name: str
    entity_type: str
    key_field: str
    group_by: list[str] = []
    lifecycle_events: list[LifecycleEventSchema]
    timing_metrics: list[TimingMetricSchema] = []
    output_event_type: str
    active: bool = True
    description: str = ""


class EntityTrackerCreate(EntityTrackerBase):
    pass


class EntityTrackerUpdate(BaseModel):
    name: str | None = None
    entity_type: str | None = None
    key_field: str | None = None
    group_by: list[str] | None = None
    lifecycle_events: list[LifecycleEventSchema] | None = None
    timing_metrics: list[TimingMetricSchema] | None = None
    output_event_type: str | None = None
    active: bool | None = None
    description: str | None = None


class EntityTrackerResponse(EntityTrackerBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}


class EntityStateResponse(BaseModel):
    id: int
    tracker_id: str
    entity_key: str
    event_name: str
    event_timestamp: datetime
    dimensions: dict = {}
    created_at: datetime

    model_config = {"from_attributes": True}
