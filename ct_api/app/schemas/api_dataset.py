from datetime import datetime

from pydantic import BaseModel, Field


class DatasetParam(BaseModel):
    name: str
    type: str = Field(pattern="^(string|number|date)$")
    required: bool = False
    default: str | float | None = None


class ApiDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    sql_template: str
    params: list[DatasetParam] = Field(default_factory=list)
    enabled: bool = True


class ApiDatasetUpdate(BaseModel):
    description: str | None = None
    sql_template: str | None = None
    params: list[DatasetParam] | None = None
    enabled: bool | None = None


class ApiDatasetResponse(BaseModel):
    id: str
    name: str
    description: str | None
    sql_template: str
    params: list[DatasetParam]
    enabled: bool
    created_at: datetime | None
    updated_at: datetime | None
