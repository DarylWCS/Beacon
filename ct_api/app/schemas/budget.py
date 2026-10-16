import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.budgets import periods

PeriodType = Literal["day", "week", "month"]

_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_MAX_VALUE = Decimal("100000000000000")          # Numeric(18,4): below 10^14
# Fields that make up a budget's natural key. A PUT may not change them (plan B7): the
# ClickHouse copy is keyed on them, so moving a row would leave the old key behind.
KEY_FIELDS = ("tenant_id", "company_code", "facility_code", "warehouse_code", "section_code",
              "activity_code", "period_type", "period_start")


def _check_value(v: Decimal) -> Decimal:
    if not v.is_finite():
        raise ValueError("budget_value must be a number")
    if v < 0:
        raise ValueError("budget_value cannot be negative")
    if v >= _MAX_VALUE:
        raise ValueError("budget_value must be below 100,000,000,000,000")
    # normalize() drops trailing zeros, so 1.50000 counts as one place
    if v.normalize().as_tuple().exponent < -4:
        raise ValueError("budget_value has at most 4 decimal places")
    return v


# ------------------------------------------------------------------ activities

class BudgetActivityCreate(BaseModel):
    code: str
    display_name: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=20)
    compare_measure_id: str | None = Field(default=None, max_length=100)
    description: str | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        if not _CODE_RE.match(v):
            raise ValueError("code must be lower case letters, digits and _, starting with a letter (max 40)")
        return v


class BudgetActivityUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    unit: str | None = Field(default=None, min_length=1, max_length=20)
    compare_measure_id: str | None = Field(default=None, max_length=100)
    description: str | None = None


class BudgetActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    display_name: str
    unit: str
    compare_measure_id: str | None = None
    description: str | None = None


# ------------------------------------------------------------------ budgets

class BudgetCreate(BaseModel):
    # Defaults to the caller's tenant; another tenant is refused by the route.
    tenant_id: int | None = None
    company_code: str = Field(min_length=1, max_length=20)
    facility_code: str = Field(min_length=1, max_length=10)
    warehouse_code: str = Field(min_length=1, max_length=10)
    section_code: str = Field(default="", max_length=10)   # '' = whole warehouse
    activity_code: str = Field(min_length=1, max_length=40)
    period_type: PeriodType
    period_start: date
    budget_value: Decimal
    notes: str | None = None

    @field_validator("company_code", "facility_code", "warehouse_code", "section_code",
                     "activity_code", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("budget_value")
    @classmethod
    def _value(cls, v: Decimal) -> Decimal:
        return _check_value(v)

    @model_validator(mode="after")
    def _period(self):
        problem = periods.start_problem(self.period_type, self.period_start)
        if problem:
            raise ValueError(problem)
        return self


class BudgetUpdate(BaseModel):
    """Only the value and notes change in place (plan B7)."""
    budget_value: Decimal | None = None
    notes: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_key_fields(cls, data):
        if isinstance(data, dict):
            moved = [k for k in KEY_FIELDS if k in data]
            if moved:
                raise ValueError(f"{', '.join(moved)} cannot change; delete the budget and "
                                 f"create it again to change warehouse, section, activity or period")
        return data

    @field_validator("budget_value")
    @classmethod
    def _value(cls, v: Decimal | None) -> Decimal | None:
        return None if v is None else _check_value(v)


class BudgetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: int
    company_code: str
    facility_code: str
    warehouse_code: str
    section_code: str
    activity_code: str
    period_type: str
    period_start: date
    period_end: date | None = None          # exclusive; computed
    period_label: str | None = None         # computed
    budget_value: Decimal
    daily_value: Decimal | None = None      # value / days, truncated; computed
    source: str
    notes: str | None = None
    updated_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    synced_at: datetime | None = None

    @model_validator(mode="after")
    def _computed(self):
        self.period_end = periods.period_end(self.period_type, self.period_start)
        self.period_label = periods.label(self.period_type, self.period_start)
        self.daily_value = periods.daily_slice(self.budget_value, self.period_type, self.period_start)
        return self


class SyncStatus(BaseModel):
    status: Literal["synced", "pending"]
    error: str | None = None


class BudgetWriteResult(BaseModel):
    """A save always succeeds in Postgres; `sync` says whether ClickHouse has it yet (B15)."""
    budget: BudgetResponse
    sync: SyncStatus


class BudgetBulkRequest(BaseModel):
    rows: list[BudgetCreate] = Field(min_length=1, max_length=5000)


class Problem(BaseModel):
    row_index: int | None = None       # position in the request; None for a single save
    field: str
    message: str
    conflicts_with: str | None = None  # id of the existing budget it collides with


class BudgetBulkResult(BaseModel):
    dry_run: bool
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    problems: list[Problem] = []
    sync: SyncStatus | None = None


class ResyncResult(BaseModel):
    pushed: int
    failed: int
    purged: int
    error: str | None = None


class ReconcileMismatch(BaseModel):
    activity_code: str
    period_type: str
    period_start: date
    postgres: Decimal
    clickhouse: Decimal | None


class ReconcileResult(BaseModel):
    ok: bool
    periods_checked: int
    mismatches: list[ReconcileMismatch]
    error: str | None = None
