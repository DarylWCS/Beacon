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


class CompanyThresholdSchema(ThresholdSchema):
    """Thresholds for one company of one tenant, overriding the metric's own."""
    tenant_id: int = Field(ge=1, le=65535)
    company_code: str = Field(min_length=1, max_length=20)


def _company_thresholds(v: list[CompanyThresholdSchema] | None):
    seen = set()
    for t in v or []:
        key = (t.tenant_id, t.company_code)
        if key in seen:
            raise ValueError(f"company {t.company_code} of tenant {t.tenant_id} has thresholds twice")
        seen.add(key)
        if not (t.red or t.amber or t.green):
            raise ValueError(f"company {t.company_code}: give at least one band a rule, or remove the row")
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
    company_thresholds: list[CompanyThresholdSchema] = []
    tags: list[str] = []
    benchmarks: list[BenchmarkSchema] = []
    compare_last_year: bool = False
    owner: str | None = Field(default=None, max_length=100)
    standard_ref: str | None = Field(default=None, max_length=20,  # one ref, or several joined by "/"
                                     pattern=r"^[A-Z]{1,4}-\d{3,4}(/[A-Z]{1,4}-\d{3,4})*$")

    @field_validator("company_thresholds", mode="before")
    @classmethod
    def _none_is_empty(cls, v):
        return [] if v is None else v       # rows saved before the column existed

    @field_validator("company_thresholds")
    @classmethod
    def _companies(cls, v):
        return _company_thresholds(v)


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
    company_thresholds: list[CompanyThresholdSchema] | None = None
    tags: list[str] | None = None
    benchmarks: list[BenchmarkSchema] | None = None
    compare_last_year: bool | None = None
    owner: str | None = Field(default=None, max_length=100)
    standard_ref: str | None = Field(default=None, max_length=20,  # one ref, or several joined by "/"
                                     pattern=r"^[A-Z]{1,4}-\d{3,4}(/[A-Z]{1,4}-\d{3,4})*$")

    @field_validator("display_name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else _display_name(v)

    @field_validator("company_thresholds")
    @classmethod
    def _companies(cls, v):
        return _company_thresholds(v)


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
