from datetime import datetime
from pydantic import BaseModel


class EntityResponse(BaseModel):
    tracker_id: str
    entity_key: str
    data: dict
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
