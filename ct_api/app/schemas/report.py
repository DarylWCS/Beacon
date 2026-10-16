from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ParamType = Literal["text", "number", "date", "date_range", "select"]
ColumnFormat = Literal["text", "integer", "decimal", "percent", "date", "datetime"]
Visibility = Literal["system", "shared", "private"]


class ReportParam(BaseModel):
    """One selection criterion.

    With `column` set it filters the report's *output* on that column (text: contains,
    select: equals, number/date: equals, date_range: from <= col < to) and the SQL needs
    nothing. Without it the SQL must use the value as a placeholder: {name:Type}, or
    {name_from:DateTime} and {name_to:DateTime} for a date range -- the way to filter
    before an aggregation.
    """
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    label: str
    type: ParamType = "text"
    required: bool = False
    # text/select/number: the value; date: "YYYY-MM-DD"; date_range: a preset name
    # (today, yesterday, last_7_days, ...) or {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"}
    default: Any = None
    column: str | None = None
    options: list[str] | None = None         # select: fixed choices
    options_sql: str | None = None           # select: first column of this SELECT
    help: str | None = None


class ReportColumn(BaseModel):
    k: str
    label: str
    format: ColumnFormat = "text"
    align: Literal["left", "right"] = "left"


class ReportSort(BaseModel):
    column: str
    dir: Literal["asc", "desc"] = "asc"


class ReportBase(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    category: str = "General"
    sql: str = Field(min_length=1)
    params: list[ReportParam] = Field(default_factory=list)
    columns: list[ReportColumn] = Field(default_factory=list)
    default_sort: ReportSort | None = None
    row_limit: int = Field(default=500, ge=1, le=1000)
    visibility: Visibility = "shared"


class ReportCreate(ReportBase):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,99}$")


class ReportUpdate(ReportBase):
    pass


class ReportResponse(ReportBase):
    model_config = ConfigDict(from_attributes=True)
    id: str
    owner: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RunRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    sort: ReportSort | None = None
    offset: int = Field(default=0, ge=0)
    limit: int | None = Field(default=None, ge=1, le=1000)
    # A Beacon board's Date: date presets ("today", "last_7_days", ...) count from it.
    as_of: date | None = None


class PreviewRequest(RunRequest):
    """Run a definition that is not saved yet (the ct-config editor's Test run)."""
    report: ReportBase


class RunResponse(BaseModel):
    columns: list[ReportColumn]
    rows: list[list[Any]]
    offset: int
    limit: int
    has_more: bool
    elapsed_ms: int
    # The criteria as applied, for the card's "showing ..." line
    applied: dict[str, Any] = Field(default_factory=dict)


class OptionsRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    as_of: date | None = None
