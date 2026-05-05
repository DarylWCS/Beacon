from pydantic import BaseModel
from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import field_validator, model_validator
import re


class LifecycleEventSchema(BaseModel):
    name: str
    event_type: str
    timestamp_field: str = "timestamp"


class TimingMetricSchema(BaseModel):
    name: str
    from_event: str
    to_event: str
    unit: str = "hours"  # hours, minutes, days


class ColumnType(str, Enum):
    STRING = "string"
    INTEGER = "integer"
    DECIMAL = "decimal"
    TIMESTAMP = "timestamp"
    BOOLEAN = "boolean"


class Operation(str, Enum):
    SET = "set"
    SET_FIRST = "set_first"
    INCREMENT = "increment"
    MAX = "max"
    MIN = "min"


class SourceKind(str, Enum):
    LITERAL = "literal"
    EVENT_FIELD = "event_field"
    EVENT_TIMESTAMP = "event_timestamp"


class ColumnRuleSource(BaseModel):
    kind: SourceKind
    field: str | None = None
    value: Any = None

    @model_validator(mode="after")
    def _check_required(self):
        if self.kind == SourceKind.EVENT_FIELD and not (self.field and self.field.strip()):
            raise ValueError("source.field is required when kind=event_field")
        if self.kind == SourceKind.LITERAL and self.value is None:
            raise ValueError("source.value is required when kind=literal")
        return self


class ColumnRule(BaseModel):
    event_type: str
    op: Operation
    source: ColumnRuleSource

    @field_validator("event_type")
    @classmethod
    def _event_type_nonempty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("event_type cannot be empty")
        return v


_COLUMN_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class EntityColumn(BaseModel):
    name: str
    type: ColumnType
    description: str = ""
    rules: list[ColumnRule] = []

    @field_validator("name")
    @classmethod
    def _name_is_identifier(cls, v: str) -> str:
        if not _COLUMN_NAME_RE.match(v):
            raise ValueError(
                f"column name '{v}' must match [a-zA-Z_][a-zA-Z0-9_]* "
                f"(letters, digits, underscores; cannot start with a digit)"
            )
        return v

    @model_validator(mode="after")
    def _check_rules(self):
        numeric_types = {ColumnType.INTEGER, ColumnType.DECIMAL}
        for i, rule in enumerate(self.rules):
            if rule.op == Operation.INCREMENT and self.type not in numeric_types:
                raise ValueError(
                    f"rules[{i}]: op=increment is not allowed on column type {self.type.value} "
                    f"(only integer or decimal columns are numeric)"
                )
        return self


class EntityTrackerBase(BaseModel):
    name: str
    entity_type: str
    # Deprecated. Kept for backwards compatibility. Use key_fields instead.
    key_field: str = ""
    key_fields: list[str] = []
    key_separator: str = ":"
    group_by: list[str] = []
    lifecycle_events: list[LifecycleEventSchema] = []
    timing_metrics: list[TimingMetricSchema] = []
    output_event_type: str = ""
    columns: list[EntityColumn] = []
    active: bool = True
    description: str = ""

    @model_validator(mode="after")
    def _check_key_fields(self):
        # Either key_fields or key_field must be set; key_fields wins if both present.
        if self.key_fields:
            for i, kf in enumerate(self.key_fields):
                if not kf or not kf.strip():
                    raise ValueError(f"key_fields[{i}] cannot be empty")
        elif not self.key_field or not self.key_field.strip():
            raise ValueError("either key_fields (preferred) or key_field must be set")
        if not self.key_separator:
            raise ValueError("key_separator cannot be empty")
        return self


class EntityTrackerCreate(EntityTrackerBase):
    pass


class EntityTrackerUpdate(BaseModel):
    name: str | None = None
    entity_type: str | None = None
    key_field: str | None = None
    key_fields: list[str] | None = None
    key_separator: str | None = None
    group_by: list[str] | None = None
    lifecycle_events: list[LifecycleEventSchema] | None = None
    timing_metrics: list[TimingMetricSchema] | None = None
    output_event_type: str | None = None
    columns: list[EntityColumn] | None = None
    active: bool | None = None
    description: str | None = None


class EntityTrackerResponse(EntityTrackerBase):
    id: str
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}


class EntityStateResponse(BaseModel):
    id: int
    tracker_id: str
    entity_key: str
    event_name: str
    event_timestamp: datetime
    dimensions: dict = {}
    created_at: datetime

    model_config = {"from_attributes": True}
