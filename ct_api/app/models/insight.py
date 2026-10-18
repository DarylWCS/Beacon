"""Runs of an AI question card (Beacon `insight` cards).

One row per planning run (`kind = 'plan'`) or refresh (`kind = 'run'`). The step
results live here, not on the card: they are what the evidence drawer shows, and they
are too large to ride on every board load. The card's `data` holds the latest answer.

`scope_key` is the board Date and variables the run was computed for, so a viewer on
another facility is never served a different facility's cached answer.
Design: docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, gen_uuid


class InsightRun(Base):
    __tablename__ = "insight_runs"
    __table_args__ = (
        Index("insight_runs_card_started_idx", "card_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    card_id: Mapped[str] = mapped_column(
        ForeignKey("atlas_cards.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)          # plan | run
    tenant_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scope_key: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    plan_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="running")
    # [{id, purpose, kind, columns, rows, row_count, ms, error, sql | binding}]
    step_results: Mapped[list | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)       # InsightResult
    # The planner's trace: [{type, data}] for step / sql / plan / error events.
    trace: Mapped[list | None] = mapped_column(JSON, nullable=True)
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
