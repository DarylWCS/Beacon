from datetime import datetime
from sqlalchemy import String, Integer, JSON, ForeignKey, DateTime, CheckConstraint, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, gen_uuid


class Board(Base, TimestampMixin):
    __tablename__ = "atlas_boards"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    icon: Mapped[str] = mapped_column(String(50), nullable=False, default="home")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="maya")
    # nullable group membership; plain column (no DB FK) so it can be added to the
    # existing table via a simple ADD COLUMN and orphaning on group delete is app-managed.
    group_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # [{key, label, value}]: values chosen on the board and fed to its cards
    # (app/schemas/atlas.py BoardVariable).
    variables: Mapped[list | None] = mapped_column(JSON, nullable=True)

    cards: Mapped[list["Card"]] = relationship(
        back_populates="board",
        cascade="all, delete-orphan",
        order_by="Card.position",
    )


class BoardGroup(Base, TimestampMixin):
    __tablename__ = "atlas_board_groups"

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="maya")


class Card(Base, TimestampMixin):
    __tablename__ = "atlas_cards"
    __table_args__ = (
        CheckConstraint("type in ('kpi','line','bar','donut','table','form','bullet','heatmap','stacked_bar','waterfall','insight')", name="atlas_cards_type_check"),
        # Columns of the 4-column board grid a card spans.
        CheckConstraint("span between 1 and 4", name="atlas_cards_span_check"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    board_id: Mapped[str] = mapped_column(ForeignKey("atlas_boards.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(200), nullable=True)
    icon: Mapped[str | None] = mapped_column(String(50), nullable=True)
    span: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metric_binding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # A stored, validated read-only ClickHouse query behind a `table` card:
    # {sql, columns:[{k,label,align?,mono?}], refresh_s}. Mutually exclusive with
    # metric_binding in practice -- chart cards bind metrics, table cards bind queries.
    query_binding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # A stored report behind a `table` card: {report_id, params:{name: value}, sort?}.
    # The params are the card's defaults; a viewer may change them on the card.
    report_binding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # An AI question behind an `insight` card: {question, max_age_s, plan, plan_status,
    # plan_error}. Its latest answer is `data`; its runs are insight_runs.
    insight_binding: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    board: Mapped["Board"] = relationship(back_populates="cards")


class Alert(Base):
    __tablename__ = "atlas_alerts"
    __table_args__ = (
        CheckConstraint("sev in ('high','med','low')", name="atlas_alerts_sev_check"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
    sev: Mapped[str] = mapped_column(String(10), nullable=False)
    icon: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    meta: Mapped[str] = mapped_column(String(200), nullable=False)
    time_label: Mapped[str] = mapped_column(String(50), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class AlertRead(Base):
    __tablename__ = "atlas_alert_reads"
    __table_args__ = (
        UniqueConstraint("alert_id", "owner", name="atlas_alert_reads_alert_owner_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_id: Mapped[str] = mapped_column(ForeignKey("atlas_alerts.id", ondelete="CASCADE"), nullable=False)
    owner: Mapped[str] = mapped_column(String(120), nullable=False)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UserPref(Base):
    __tablename__ = "atlas_user_prefs"

    owner: Mapped[str] = mapped_column(String(120), primary_key=True)
    theme: Mapped[str] = mapped_column(String(20), nullable=False, default="calm")
    accent: Mapped[str] = mapped_column(String(40), nullable=False, default="oklch(0.58 0.15 252)")
    density: Mapped[str] = mapped_column(String(20), nullable=False, default="comfortable")
    chat_side: Mapped[str] = mapped_column(String(10), nullable=False, default="right")
    rail_open: Mapped[bool] = mapped_column(default=True)
    chat_open: Mapped[bool] = mapped_column(default=True)
    dotgrid: Mapped[bool] = mapped_column(default=False)
