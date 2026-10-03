from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.metrics.thresholds import ThresholdError, parse_rule


class ThresholdSchema(BaseModel):
    """One rule per band, `<op> <number>` (e.g. `< 95`). Blank means no rule for that band."""
    red: str = ""
    amber: str = ""
    green: str = ""

    @field_validator("red", "amber", "green")
    @classmethod
    def _rule(cls, v: str, info) -> str:
        v = (v or "").strip()
        if v:
            try:
                parse_rule(v)
            except ThresholdError as e:
                raise ValueError(f"{info.field_name}: {e}") from e
        return v


class BenchmarkSchema(BaseModel):
    name: str
    value: float
    description: str = ""


def _display_name(v: str) -> str:
    if "[" in v or "]" in v:
        raise ValueError("display name cannot contain [ or ]; it becomes a Power BI measure name")
    return v.strip()


class MetricBase(BaseModel):
    id: str
    display_name: str
    description: str = ""
    formula: str
    unit: str = ""
    thresholds: ThresholdSchema | None = None
    tags: list[str] = []
    benchmarks: list[BenchmarkSchema] = []
    compare_last_year: bool = False
    owner: str | None = Field(default=None, max_length=100)
    standard_ref: str | None = Field(default=None, pattern=r"^[A-Z]{1,4}-\d{3,4}$")


class MetricCreate(MetricBase):
    @field_validator("display_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _display_name(v)


class MetricUpdate(BaseModel):
    display_name: str | None = None
    description: str | None = None
    formula: str | None = None
    unit: str | None = None
    thresholds: ThresholdSchema | None = None
    tags: list[str] | None = None
    benchmarks: list[BenchmarkSchema] | None = None
    compare_last_year: bool | None = None
    owner: str | None = Field(default=None, max_length=100)
    standard_ref: str | None = Field(default=None, pattern=r"^[A-Z]{1,4}-\d{3,4}$")

    @field_validator("display_name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _display_name(v)


class MetricResponse(MetricBase):
    model_config = ConfigDict(from_attributes=True)

    definition_version: int = 1
    changed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime | None
    # Filled by the route from the measures the formula uses.
    breakdowns: list[str] = []
    detail_level: str | None = None
    # Measures whose automatic pre-aggregation this save switched on or off, and rebuilt.
    rebuilt_measures: list[str] = []
