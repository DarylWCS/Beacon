from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class MetricBinding(BaseModel):
    metric_id: str
    window: str
    bucket: str
    good: Literal["up", "down"] = "up"
    group_by: str | None = None
    # {breakdown: value}: the card shows the metric for these values only.
    filters: dict[str, str] | None = None


class ReportBinding(BaseModel):
    report_id: str
    params: dict[str, Any] = Field(default_factory=dict)
    sort: dict[str, str] | None = None        # {column, dir}


class TableCol(BaseModel):
    k: str
    label: str
    align: Literal["left", "right"] | None = None
    mono: bool | None = None


class QueryShape(BaseModel):
    """How a query result maps onto a chart. Every field is optional: when omitted the
    first non-numeric column is the label and every numeric column is a series
    (see app/atlas/query_shapes.py)."""
    label: str | None = None                          # x-axis / category / segment-name column
    values: list[str] = Field(default_factory=list)   # series columns; a kpi uses the first
    previous: str | None = None                       # kpi: column holding the comparison value
    unit: str = ""                                    # kpi
    good: Literal["up", "down"] = "up"                # kpi: which direction is good
    delta_label: str | None = None                    # kpi
    foot: str | None = None                           # kpi footer text
    yfmt: str | None = None                           # line/bar axis format token


class QueryBinding(BaseModel):
    """A stored, validated read-only ClickHouse query behind a card of any type.

    The SQL is re-validated on every read, not trusted because it was validated once:
    the catalogue can change under it, and a table that has since been hidden must stop
    being readable through a card that predates the change. `columns` is a table card's
    column list (and supplies headings / series names for charts); `shape` says how a
    chart reads the result.
    """
    sql: str
    columns: list[TableCol] = Field(default_factory=list)
    shape: QueryShape | None = None
    refresh_s: int = 300


class CardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    key: str
    type: str
    title: str
    subtitle: str | None = None
    icon: str | None = None
    span: int
    position: int
    data: dict[str, Any]
    metric_binding: MetricBinding | None = None
    query_binding: QueryBinding | None = None
    report_binding: ReportBinding | None = None


class BoardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    icon: str
    position: int
    group_id: str | None = None
    cards: list[CardResponse] = []


class BoardCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    icon: str = "home"
    group_id: str | None = None


class BoardUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class MoveBoard(BaseModel):
    group_id: str | None = None


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class GroupUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class GroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    position: int


class CardCreate(BaseModel):
    key: str


class CardUpdate(BaseModel):
    type: Literal["kpi", "line", "bar", "donut", "table"] | None = None
    title: str | None = None
    subtitle: str | None = None
    span: int | None = Field(default=None, ge=1, le=4)   # columns of the 4-column board
    refresh: bool = False
    metric_binding: MetricBinding | None = None
    query_binding: QueryBinding | None = None
    report_binding: ReportBinding | None = None


class ReorderItem(BaseModel):
    id: str
    position: int


class LibraryItem(BaseModel):
    key: str
    label: str
    icon: str
    desc: str


class LibraryGroup(BaseModel):
    group: str
    items: list[LibraryItem]


class AlertResponse(BaseModel):
    id: str
    sev: str
    icon: str
    title: str
    meta: str
    time: str
    detail: dict[str, Any]
    unread: bool


class PrefsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    theme: str
    accent: str
    density: str
    chat_side: str
    rail_open: bool
    chat_open: bool
    dotgrid: bool


class PrefsUpdate(BaseModel):
    theme: str | None = None
    accent: str | None = None
    density: str | None = None
    chat_side: str | None = None
    rail_open: bool | None = None
    chat_open: bool | None = None
    dotgrid: bool | None = None


class AssistantRequest(BaseModel):
    text: str
    board_id: str
    # Optional so the existing single-turn UI keeps working; the streaming panel in
    # phase 3 sends it to continue a conversation.
    session_id: str | None = None


class AssistantResponse(BaseModel):
    trace: list[str]
    reply: str
    card: CardResponse | None = None
    chips: list[str] | None = None
