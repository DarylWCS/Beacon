import os
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.metrics.definition import CONFORMED_RE, IMPLIED_BREAKDOWNS, RESERVED_COLUMNS
from app.metrics.sql import slug

REPORTING_DB = os.getenv("CT_REPORTING_DB", "ct_reporting")

MeasureType = Literal["COUNT", "SUM", "AVG", "MIN", "MAX", "LAST", "DISTINCT"]
SourceKind = Literal["event", "view"]
DetailLevel = Literal["1m", "15m", "1h", "1d"]

_VIEW_RE = re.compile(r"^(dv|rv)_[a-z0-9_]+$")
_COLUMN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EventSource(BaseModel):
    event_type: str
    field: str = ""          # empty for COUNT


class Breakdown(BaseModel):
    """A column the measure can be split by. `as` is the conformed name in the view,
    e.g. the event field `Warehouse` shown as `warehouse_code`."""
    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    as_: str | None = Field(default=None, alias="as")


def _as_breakdown(entry) -> Breakdown:
    return Breakdown(field=entry) if isinstance(entry, str) else Breakdown.model_validate(entry)


class AccumulatorDefinition(BaseModel):
    """Every field of a measure except the id. Shared by create and full validation."""
    display_name: str = Field(min_length=1, max_length=100)
    type: MeasureType
    source_kind: SourceKind = "event"
    event_sources: list[EventSource] = []
    source_view: str | None = None
    value_column: str | None = None
    time_column: str = "timestamp"
    detail_level: DetailLevel = "1h"
    is_snapshot: bool = False
    # ClickHouse predicate over the source's columns; validated against them on save
    filter: str = ""
    group_by: list[Breakdown] = []
    preaggregate: bool | None = None          # None = automatic (on when a metric uses it)
    refresh_minutes: int | None = Field(default=None, ge=1, le=1440)
    owner: str | None = Field(default=None, max_length=100)
    definition: str | None = None
    standard_ref: str | None = Field(default=None, max_length=20,  # one ref, or several joined by "/"
                                     pattern=r"^[A-Z]{1,4}-\d{3,4}(/[A-Z]{1,4}-\d{3,4})*$")

    @field_validator("group_by", mode="before")
    @classmethod
    def _group_by_entries(cls, v):
        return [_as_breakdown(e) for e in (v or [])]

    @field_validator("display_name")
    @classmethod
    def _display_name(cls, v: str) -> str:
        if "[" in v or "]" in v:
            raise ValueError("display name cannot contain [ or ]; it becomes a Power BI measure name")
        return v.strip()

    @model_validator(mode="after")
    def _shape(self):
        if self.source_kind == "event":
            if not self.event_sources:
                raise ValueError("an event measure needs at least one event source")
            if self.source_view or self.value_column:
                raise ValueError("source_view and value_column are for view sources only")
            if self.time_column != "timestamp":
                raise ValueError("event measures are placed in time by timestamp")
            if self.type != "COUNT" and any(not s.field.strip() for s in self.event_sources):
                raise ValueError(f"{self.type} needs a field on every event source; only COUNT may leave it empty")
        else:
            if self.event_sources:
                raise ValueError("a view measure has no event sources")
            if not self.source_view or not _VIEW_RE.match(self.source_view):
                raise ValueError("source_view must name a dv_ or rv_ view in ct_reporting")
            if self.type != "COUNT" and not self.value_column:
                raise ValueError(f"{self.type} needs a value column; only COUNT may leave it empty")
            for name, col in (("value_column", self.value_column), ("time_column", self.time_column)):
                if col and not _COLUMN_RE.match(col):
                    raise ValueError(f"{name} {col!r} is not a column name")
            if self.detail_level == "1m":
                raise ValueError("1-minute detail is for event sources only")

        # company_code is on every measure already (IMPLIED_BREAKDOWNS); listing it again
        # is harmless, so it is dropped rather than refused.
        self.group_by = [b for b in self.group_by if (b.as_ or slug(b.field)) not in IMPLIED_BREAKDOWNS]
        seen: set[str] = set()
        for b in self.group_by:
            name = b.as_ or slug(b.field)
            if not CONFORMED_RE.match(name):
                raise ValueError(f"breakdown name {name!r} must be lowercase letters, digits and underscores")
            if name in RESERVED_COLUMNS:
                raise ValueError(f"breakdown name {name!r} is reserved; choose another 'show as' name")
            if name in seen:
                raise ValueError(f"two breakdowns are both called {name!r}")
            seen.add(name)
        return self


class AccumulatorCreate(AccumulatorDefinition):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")


class AccumulatorUpdate(BaseModel):
    """Partial update. The route merges it onto the stored row and validates the result
    as a whole (AccumulatorDefinition), because most rules span several fields."""
    display_name: str | None = None
    type: MeasureType | None = None
    source_kind: SourceKind | None = None
    event_sources: list[EventSource] | None = None
    source_view: str | None = None
    value_column: str | None = None
    time_column: str | None = None
    detail_level: DetailLevel | None = None
    is_snapshot: bool | None = None
    filter: str | None = None
    group_by: list[Breakdown | str] | None = None
    preaggregate: bool | None = None
    refresh_minutes: int | None = None
    owner: str | None = None
    definition: str | None = None
    standard_ref: str | None = None


class AccumulatorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: str
    display_name: str
    type: str
    source_kind: str
    event_sources: list[EventSource] = []
    source_view: str | None = None
    value_column: str | None = None
    time_column: str
    detail_level: str
    is_snapshot: bool
    filter: str = ""
    group_by: list[Breakdown] = []
    preaggregate: bool | None = None
    refresh_minutes: int | None = None
    owner: str | None = None
    definition: str | None = None
    standard_ref: str | None = None
    definition_version: int = 1
    changed_at: datetime | None = None
    build_status: str = "draft"
    build_error: str | None = None
    built_at: datetime | None = None
    built_mode: str | None = None
    created_at: datetime
    updated_at: datetime | None
    # Filled by the route: they depend on other rows (metrics) or on the build.
    view_name: str = ""
    effective_preaggregate: bool | None = None
    effective_refresh_minutes: int | None = None

    @field_validator("group_by", mode="before")
    @classmethod
    def _group_by_entries(cls, v):
        out = []
        for e in v or []:
            b = _as_breakdown(e)
            name = b.as_ or slug(b.field)
            if name not in IMPLIED_BREAKDOWNS:      # stored before company_code was implied
                out.append(Breakdown(field=b.field, as_=name))
        return out

    @model_validator(mode="after")
    def _view_name(self):
        if not self.view_name:
            self.view_name = f"{REPORTING_DB}.kv_{self.id}"
        return self
