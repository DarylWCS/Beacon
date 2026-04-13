from pydantic import BaseModel
from datetime import datetime


class FieldMappingSchema(BaseModel):
    source_column: str
    target_field: str
    transform: str | None = None


class ComputedFieldSchema(BaseModel):
    target_field: str
    expression: str


class LookupJoinColumnSchema(BaseModel):
    source_column: str
    lookup_column: str


class LookupFieldMappingSchema(BaseModel):
    lookup_column: str
    target_field: str
    transform: str | None = None


class EventLookupSchema(BaseModel):
    lookup_schema: str
    lookup_table: str
    join_columns: list[LookupJoinColumnSchema]
    field_mappings: list[LookupFieldMappingSchema]


class CDCMappingBase(BaseModel):
    name: str
    source_table: str
    source_schema: str
    operations: list[str]  # INSERT, UPDATE, DELETE
    event_type: str
    field_mappings: list[FieldMappingSchema]
    computed_fields: list[ComputedFieldSchema] = []
    lookups: list[EventLookupSchema] = []
    change_columns: list[str] = []
    row_filter: str = ""
    trigger_field: str | None = None
    trigger_from: str | None = None
    trigger_to: str | None = None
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
    computed_fields: list[ComputedFieldSchema] | None = None
    lookups: list[EventLookupSchema] | None = None
    change_columns: list[str] | None = None
    row_filter: str | None = None
    trigger_field: str | None = None
    trigger_from: str | None = None
    trigger_to: str | None = None
    active: bool | None = None
    description: str | None = None


class CDCMappingResponse(CDCMappingBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
