import re
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.models.odata_view import KINDS

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
_VIEW = re.compile(r"^(rv|dv)_[a-z0-9_]+$")


class OdataViewIn(BaseModel):
    kind: str
    date_column: str | None = None
    key_columns: list[str] | None = None
    enabled: bool = True


def check_view_row(view: str, data: OdataViewIn) -> None:
    """The rules a row must meet; ValueError with the reason otherwise."""
    if not _VIEW.match(view):
        raise ValueError(f"{view!r} is not an rv_ or dv_ view name")
    if data.kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    for col in [data.date_column or "", *(data.key_columns or [])]:
        if col and not _IDENT.match(col):
            raise ValueError(f"{col!r} is not a column name")
    if data.key_columns is not None and not data.key_columns:
        raise ValueError("key_columns, when given, needs at least one column")
    if view.startswith("rv_") and data.kind != "detail":
        raise ValueError("an rv_ view is always kind 'detail'")
    if data.kind == "dimension" and data.date_column:
        raise ValueError("a dimension is read whole and has no date column")
    # A fact view (a dv_ fact table) is always read a window at a time. A detail (rv_)
    # view without a date column is read whole: right for reference tables, where no
    # business date exists and a window would make no sense.
    if data.kind == "fact" and data.enabled and not data.date_column:
        raise ValueError("an enabled fact view needs the date column its window is on")
    if view.startswith("dv_") and view != "dv_calendar" and not data.key_columns:
        raise ValueError("a dv_ view needs key_columns: its first column is tenant_id, not a key")


class OdataViewOut(OdataViewIn):
    view: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class OdataCandidate(BaseModel):
    view: str
    date_columns: list[str]
    configured: bool
    rows: int | None = None          # rv_ only: rows in the replica table, a whole read's size


class OdataCheckIn(BaseModel):
    ok: bool
    problems: list[str] = Field(default_factory=list)
    entity_sets: int = 0
    tenant_problem: str | None = None
    checked_at: str

    @model_validator(mode="after")
    def _consistent(self):
        if not self.ok and not self.problems:
            raise ValueError("a failing check must list its problems")
        return self
