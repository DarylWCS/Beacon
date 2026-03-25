from pydantic import BaseModel
from datetime import datetime


class ThresholdSchema(BaseModel):
    red: str
    amber: str
    green: str


class BenchmarkSchema(BaseModel):
    name: str
    value: float
    description: str = ""


class MetricBase(BaseModel):
    id: str
    display_name: str
    description: str = ""
    formula: str
    unit: str = ""
    thresholds: ThresholdSchema | None = None
    tags: list[str] = []
    benchmarks: list[BenchmarkSchema] = []


class MetricCreate(MetricBase):
    pass


class MetricUpdate(BaseModel):
    display_name: str | None = None
    description: str | None = None
    formula: str | None = None
    unit: str | None = None
    thresholds: ThresholdSchema | None = None
    tags: list[str] | None = None
    benchmarks: list[BenchmarkSchema] | None = None


class MetricResponse(MetricBase):
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
