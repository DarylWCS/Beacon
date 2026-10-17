from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ParamType = Literal["text", "number", "date", "date_range", "select"]
ColumnFormat = Literal["text", "integer", "decimal", "percent", "date", "datetime", "spark"]
SeriesBucket = Literal["day", "week", "month"]

# A report may have this many sparkline columns, each this many points (plan D4).
MAX_SERIES_COLUMNS = 3
MAX_SERIES_POINTS = 60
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


class SeriesSpec(BaseModel):
    """A sparkline column's own query (app/reports/engine.py, "Sparkline columns").

    `sql` returns key, bucket and value for the keys bound as {keys:Array(String)}, and
    may use {from:Date} / {to:Date} (the window, `to` exclusive) and the report's
    placeholder criteria. `key` is the main query's column whose values are the keys."""
    key: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    bucket: SeriesBucket = "week"
    points: int = Field(default=12, ge=2, le=MAX_SERIES_POINTS)
    sql: str = Field(min_length=1)


class ReportColumn(BaseModel):
    k: str
    label: str
    format: ColumnFormat = "text"
    align: Literal["left", "right"] = "left"
    # Set on a sparkline column that comes from its own query, not from the report's SQL.
    series: SeriesSpec | None = None
    # A sparkline drawn as a line (the default) or as one bar per point.
    spark_style: Literal["line", "bar"] | None = None

    @model_validator(mode="after")
    def _series_is_a_sparkline(self):
        if self.series is not None and self.format != "spark":
            raise ValueError(f"column {self.k!r} has a series, so its format must be spark")
        return self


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

    @field_validator("columns")
    @classmethod
    def _series_limit(cls, v):
        if sum(1 for c in v if c.series) > MAX_SERIES_COLUMNS:
            raise ValueError(f"a report can have at most {MAX_SERIES_COLUMNS} sparkline columns")
        return v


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
    # An exception table (the card's report_binding): the RAG column, red first, and
    # with only='breached' just the red and amber rows; hidden_count says how many not.
    rag_column: str | None = None
    only: Literal["breached", "all"] | None = None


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
    # Sparkline columns: the start date of each point, and any column whose query failed
    # (its cells are then null; the rest of the report is unaffected).
    series_buckets: dict[str, list[str]] = Field(default_factory=dict)
    series_errors: dict[str, str] = Field(default_factory=dict)
    # With only='breached': the rows left out (green or no RAG), for "188 OK hidden".
    hidden_count: int | None = None


class OptionsRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    as_of: date | None = None
