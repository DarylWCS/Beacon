from pydantic import BaseModel
from datetime import datetime


class FieldMappingSchema(BaseModel):
    source_column: str
    target_field: str
    transform: str | None = None


class CDCMappingBase(BaseModel):
    name: str
    source_table: str
    source_schema: str
    operations: list[str]  # INSERT, UPDATE, DELETE
    event_type: str
    field_mappings: list[FieldMappingSchema]
    active: bool = True
    description: str = ""


class CDCMappingCreate(CDCMappingBase):
    pass


class CDCMappingUpdate(BaseModel):
    name: str | None = None
    source_table: str | None = None
    source_schema: str | None = None
    operations: list[str] | None = None
    event_type: str | None = None
    field_mappings: list[FieldMappingSchema] | None = None
    active: bool | None = None
    description: str | None = None


class CDCMappingResponse(CDCMappingBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
