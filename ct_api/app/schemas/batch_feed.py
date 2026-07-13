from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime
from typing import Literal


LoadMode = Literal["full_refresh", "incremental", "snapshot_append"]
TargetType = Literal["postgres", "snowflake", "clickhouse"]
RunStatus = Literal["running", "success", "failed", "cancelled"]
TriggeredBy = Literal["schedule", "manual", "api"]


class BatchFeedColumnSchema(BaseModel):
    source_column: str
    source_type: str | None = None
    target_column: str
    target_type: str
    transform: str | None = None
    nullable: bool = True
    is_primary_key: bool = False
    ordinal: int


class BatchFeedColumnResponse(BatchFeedColumnSchema):
    id: int

    model_config = {"from_attributes": True}


class BatchFeedBase(BaseModel):
    name: str
    description: str | None = None
    source_type: str
    source_config: dict = Field(default_factory=dict)
    target_type: TargetType = "postgres"
    target_config: dict = Field(default_factory=dict)
    target_schema: str
    target_table: str
    load_mode: LoadMode
    watermark_column: str | None = None
    snapshot_date_column: str | None = None
    primary_key_columns: list[str] = Field(default_factory=list)
    schedule_cron: str
    enabled: bool = True
    batch_size: int = 5000
    auto_create_target: bool = True
    source_connection_id: str | None = None
    target_connection_id: str | None = None
    columns: list[BatchFeedColumnSchema] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_load_mode_requirements(self) -> "BatchFeedBase":
        if self.load_mode == "incremental" and not self.watermark_column:
            raise ValueError("watermark_column is required when load_mode='incremental'")
        # When a target_connection_id is set, the route derives target_type from
        # the referenced connection's conn_type at request-handling time -- the
        # literal target_type on the payload is not what will actually be used,
        # so checking it here would both false-reject valid derived types and
        # miss invalid derived types. Defer this check to the route, which
        # validates the derived value instead.
        if (
            self.load_mode == "snapshot_append"
            and not self.target_connection_id
            and self.target_type not in ("snowflake", "clickhouse")
        ):
            raise ValueError(
                "load_mode='snapshot_append' is only supported with "
                "target_type='snowflake' or target_type='clickhouse'"
            )
        return self


class BatchFeedCreate(BatchFeedBase):
    @model_validator(mode="after")
    def _check_watermark_is_mapped(self) -> "BatchFeedCreate":
        # An incremental watermark must resolve to a mapped column so the feed
        # runner can translate it to the source (DB2) column name. Otherwise the
        # generated query references an unknown column (DB2 SQL0206N).
        if self.load_mode == "incremental" and self.watermark_column:
            mapped = {c.target_column for c in self.columns}
            if self.watermark_column not in mapped:
                raise ValueError(
                    f"watermark_column {self.watermark_column!r} must match one of the "
                    f"mapped target columns when load_mode='incremental'. Add a column "
                    f"mapping with that target (sourced from the DB2 watermark column)."
                )
        return self


class BatchFeedUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    source_type: str | None = None
    source_config: dict | None = None
    target_type: TargetType | None = None
    target_config: dict | None = None
    target_schema: str | None = None
    target_table: str | None = None
    load_mode: LoadMode | None = None
    watermark_column: str | None = None
    snapshot_date_column: str | None = None
    primary_key_columns: list[str] | None = None
    schedule_cron: str | None = None
    enabled: bool | None = None
    batch_size: int | None = None
    auto_create_target: bool | None = None
    source_connection_id: str | None = None
    target_connection_id: str | None = None
    columns: list[BatchFeedColumnSchema] | None = None


class BatchFeedResponse(BatchFeedBase):
    id: str
    watermark_value: str | None = None
    created_at: datetime
    updated_at: datetime | None
    columns: list[BatchFeedColumnResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class BatchFeedRunResponse(BaseModel):
    id: int
    feed_id: str
    started_at: datetime
    finished_at: datetime | None
    status: RunStatus
    rows_read: int
    rows_written: int
    watermark_before: str | None
    watermark_after: str | None
    error_message: str | None
    triggered_by: TriggeredBy
    config_snapshot: dict = Field(default_factory=dict)

    model_config = {"from_attributes": True}
