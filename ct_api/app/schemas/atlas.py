from datetime import date
from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.atlas.board_vars import DATE_VARIABLE


class TargetMetric(BaseModel):
    """A budget or plan metric, read with the card's window, bucket, filters and board."""
    kind: Literal["metric"]
    metric_id: str


class TargetThreshold(BaseModel):
    """The number in the metric's green rule (">= 95" -> 95)."""
    kind: Literal["threshold"]


class TargetValue(BaseModel):
    kind: Literal["value"]
    value: float


TargetSource = Annotated[TargetMetric | TargetThreshold | TargetValue, Field(discriminator="kind")]


def target_param(t: "TargetMetric | TargetThreshold | TargetValue | None") -> str | None:
    """The binding's target as GET /values' `target` parameter."""
    if t is None:
        return None
    if t.kind == "metric":
        return f"metric:{t.metric_id}"
    if t.kind == "value":
        return f"value:{t.value:g}"
    return "threshold"


class MetricBinding(BaseModel):
    metric_id: str
    window: str
    bucket: str
    good: Literal["up", "down"] = "up"
    group_by: str | None = None
    # {breakdown: value}: the card shows the metric for these values only.
    filters: dict[str, str] | None = None
    # The card ignores its board's variables (Date, Facility, ...).
    ignore_board: bool = False
    # What the card is measured against (badge, target line, bullet tick).
    target: TargetSource | None = None
    # A bar card: drawn across, and in what order. Absent on cards saved before these
    # existed, which keep the vertical, unsorted drawing.
    horizontal: bool | None = None
    sort: Literal["desc", "asc", "none"] | None = None
    # A line also draws the same window a year earlier (GET /values compare=last_year).
    compare_last_year: bool | None = None
    # A kpi card: 'trend' (sparkline + badge, the default) or 'value', the progress card --
    # the number against its target, judged as a percentage of the plan so far
    # (KPI value card spec 2026-10-18). `show`: the big number as the value or the percent.
    variant: Literal["trend", "value"] | None = None
    show: Literal["value", "percent"] | None = None

    @model_validator(mode="after")
    def _value_needs_a_target(self):
        if self.variant == "value" and self.target is None:
            raise ValueError("a progress card (variant 'value') needs a target to measure against")
        return self


class ReportBinding(BaseModel):
    report_id: str
    params: dict[str, Any] = Field(default_factory=dict)
    sort: dict[str, str] | None = None        # {column, dir}
    # An exception table: the report column holding red / amber / green, and whether the
    # card shows only the breached (red and amber) rows.
    rag_column: str | None = None
    only: Literal["breached", "all"] | None = None

    @model_validator(mode="after")
    def _only_needs_a_rag_column(self):
        if self.only == "breached" and not self.rag_column:
            raise ValueError("only='breached' needs rag_column: the column that says which rows are breached")
        return self


class TableCol(BaseModel):
    k: str
    label: str
    align: Literal["left", "right"] | None = None
    mono: bool | None = None
    # spark: the query returns an array of numbers (oldest first), drawn as a small chart;
    # rag: red / amber / green drawn as a dot. Absent: the value as text.
    type: Literal["spark", "rag", "pill"] | None = None
    spark_style: Literal["line", "bar"] | None = None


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
    target: str | None = None                         # column holding the target per row
    target_value: float | None = None                 # or a fixed target
    sort: Literal["desc", "asc", "none"] | None = None  # bar
    horizontal: bool | None = None                    # bar
    bands: list[float] | None = None                  # bullet: up to two band boundaries
    column: str | None = None                         # heatmap: the column-axis column
    rag: str | None = None                            # table / kpi: a column holding red/amber/green
    variant: Literal["trend", "value"] | None = None  # kpi: the progress card
    show: Literal["value", "percent"] | None = None   # kpi value: big number as value or percent
    total_rows: list[str] | None = None               # waterfall: labels drawn as totals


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
    # A table with shape.rag: "breached" shows only red and amber rows.
    only: Literal["breached", "all"] | None = None


# ----------------------------------------------------------------- AI question cards
# docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md

MAX_PLAN_STEPS = 8
MAX_STEP_ROWS = 50
MIN_MAX_AGE_S = 300


class InsightMetricStep(BaseModel):
    """A metric read exactly as a metric card reads it (target, groups, RAG included)."""
    id: str = Field(min_length=1, max_length=40)
    kind: Literal["metric"]
    purpose: str = Field(min_length=1, max_length=300)
    metric_id: str
    window: str
    bucket: str
    group_by: str | None = None
    filters: dict[str, str] | None = None
    target: TargetSource | None = None
    good: Literal["up", "down"] = "up"            # which side of the target is good


class InsightSqlStep(BaseModel):
    """A guard-validated SELECT (LIMIT <= 50), board placeholders allowed."""
    id: str = Field(min_length=1, max_length=40)
    kind: Literal["sql"]
    purpose: str = Field(min_length=1, max_length=300)
    sql: str = Field(min_length=1)


InsightStep = Annotated[InsightMetricStep | InsightSqlStep, Field(discriminator="kind")]


class InsightPlan(BaseModel):
    version: int = 1
    planned_at: str
    notes: str | None = None
    steps: list[InsightStep] = Field(min_length=1, max_length=MAX_PLAN_STEPS)

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("step ids must be unique")
        return self


class InsightBinding(BaseModel):
    """`plan` and `plan_status` are written by the server (save_plan, the runner);
    a client changes only `question` and `max_age_s` (InsightBindingUpdate)."""
    question: str = Field(min_length=1, max_length=400)
    max_age_s: int = 900                  # 0 = manual refresh only; otherwise >= 300
    plan: InsightPlan | None = None
    plan_status: Literal["none", "ok", "failed"] = "none"
    plan_error: str | None = None
    # Day (tenant-local, ISO) of the last automatic re-plan after a catalogue failure.
    auto_replan_on: str | None = None
    # Set by the assistant's create_insight_card: the card plans itself once when it is
    # first shown, then the flag is cleared.
    auto_plan: bool = False

    @field_validator("max_age_s")
    @classmethod
    def _age(cls, v: int) -> int:
        if v != 0 and v < MIN_MAX_AGE_S:
            raise ValueError(f"max_age_s is 0 (manual) or at least {MIN_MAX_AGE_S}")
        return v


class InsightBindingUpdate(BaseModel):
    question: str = Field(min_length=1, max_length=400)
    max_age_s: int = 900

    @field_validator("max_age_s")
    @classmethod
    def _age(cls, v: int) -> int:
        if v != 0 and v < MIN_MAX_AGE_S:
            raise ValueError(f"max_age_s is 0 (manual) or at least {MIN_MAX_AGE_S}")
        return v


InsightStatus = Literal["red", "amber", "green", "unknown"]


class InsightFigure(BaseModel):
    label: str
    value: str
    unit: str | None = None
    verified: bool = False


class InsightEvidence(BaseModel):
    step: str
    rows: list[int] | None = None


class InsightFinding(BaseModel):
    text: str
    figures: list[InsightFigure] = Field(default_factory=list)
    evidence: list[InsightEvidence] = Field(default_factory=list)


class InsightRisk(BaseModel):
    text: str
    severity: Literal["high", "medium", "low"]
    evidence: list[InsightEvidence] = Field(default_factory=list)


class InsightChecked(BaseModel):
    step: str
    label: str
    rows: int
    ms: int
    error: str | None = None


class InsightResult(BaseModel):
    status: InsightStatus = "unknown"
    headline: str = ""
    findings: list[InsightFinding] = Field(default_factory=list)
    risks: list[InsightRisk] = Field(default_factory=list)
    checked: list[InsightChecked] = Field(default_factory=list)
    as_of: str | None = None
    computed_at: str | None = None
    run_ms: int | None = None
    usage: dict[str, int] | None = None
    # Why the model's status was lowered (decision 7, enforced by the server).
    status_note: str | None = None
    scope_key: str | None = None
    run_id: str | None = None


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
    insight_binding: InsightBinding | None = None


# DATE_VARIABLE anchors windows and date presets; every other key is a breakdown
# (facility, warehouse, section, company_code, ...).
MAX_BOARD_VARIABLES = 8


class BoardVariable(BaseModel):
    """A value chosen once on a board and fed to its cards. `date` ends metric windows
    at that day and anchors report date presets; any other key is a breakdown that
    metric cards are filtered by (where the metric offers it and the card does not set
    it itself), report criteria of the same name take, and query cards can read as a
    {key:String} placeholder. An empty value means "not set": live, or every value."""
    key: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)
    label: str | None = Field(default=None, max_length=60)
    value: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _date_value(self):
        if self.value is not None and not self.value.strip():
            self.value = None
        if self.key == DATE_VARIABLE and self.value is not None:
            try:
                date.fromisoformat(self.value)
            except ValueError:
                raise ValueError(f"date must be YYYY-MM-DD, got {self.value!r}") from None
        return self


def _unique_variables(v: list[BoardVariable]) -> list[BoardVariable]:
    keys = [x.key for x in v]
    if len(set(keys)) != len(keys):
        raise ValueError("each board variable can appear only once")
    if len(v) > MAX_BOARD_VARIABLES:
        raise ValueError(f"a board can have at most {MAX_BOARD_VARIABLES} variables")
    return v


class BoardVariables(BaseModel):
    variables: list[BoardVariable] = Field(default_factory=list)

    _unique = field_validator("variables")(_unique_variables)


class BoardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    icon: str
    position: int
    group_id: str | None = None
    variables: list[BoardVariable] = []
    cards: list[CardResponse] = []

    @field_validator("variables", mode="before")
    @classmethod
    def _none_is_empty(cls, v):
        return v or []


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
    type: Literal["kpi", "line", "bar", "donut", "table", "bullet", "heatmap", "stacked_bar",
                  "waterfall", "insight"] | None = None
    title: str | None = None
    subtitle: str | None = None
    span: int | None = Field(default=None, ge=1, le=4)   # columns of the 4-column board
    refresh: bool = False
    metric_binding: MetricBinding | None = None
    query_binding: QueryBinding | None = None
    report_binding: ReportBinding | None = None
    # The question and refresh only; the plan is the server's (save_plan).
    insight_binding: InsightBindingUpdate | None = None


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
