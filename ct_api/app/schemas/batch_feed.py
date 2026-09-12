from pydantic import BaseModel, Field, field_validator, model_validator
from datetime import datetime
from typing import Literal


LoadMode = Literal["full_refresh", "incremental", "snapshot_append", "cdc"]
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
    schedule_cron: str | None = None
    enabled: bool = True
    batch_size: int = 5000
    auto_create_target: bool = True
    keep_history: bool = True
    retention_months: int | None = None
    columns: list[BatchFeedColumnSchema] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_load_mode_requirements(self) -> "BatchFeedBase":
        check_load_mode_rules(
            load_mode=self.load_mode,
            target_type=self.target_type,
            watermark_column=self.watermark_column,
            primary_key_columns=self.primary_key_columns,
            schedule_cron=self.schedule_cron,
        )
        return self


def check_load_mode_rules(
    *,
    load_mode: str,
    target_type: str,
    watermark_column: str | None,
    primary_key_columns: list[str],
    schedule_cron: str | None,
) -> None:
    """Cross-field rules shared by create (validator) and update (route)."""
    if load_mode == "incremental" and not watermark_column:
        raise ValueError("watermark_column is required when load_mode='incremental'")
    if load_mode == "snapshot_append" and target_type not in ("snowflake", "clickhouse"):
        raise ValueError(
            "load_mode='snapshot_append' is only supported with "
            "target_type='snowflake' or target_type='clickhouse'"
        )
    if load_mode == "cdc":
        if target_type != "clickhouse":
            raise ValueError("load_mode='cdc' requires target_type='clickhouse'")
        if not primary_key_columns:
            raise ValueError("load_mode='cdc' requires at least one primary_key_columns entry")
    elif not schedule_cron:
        raise ValueError("schedule_cron is required unless load_mode='cdc'")


class BatchFeedCreate(BatchFeedBase):
    pass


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
    keep_history: bool | None = None
    retention_months: int | None = None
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
