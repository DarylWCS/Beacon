"""add atlas ops tables

Revision ID: 006_add_atlas_tables
Revises: 005
"""
from alembic import op
import sqlalchemy as sa

revision = "006_add_atlas_tables"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "atlas_boards",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("icon", sa.String(50), nullable=False, server_default="home"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("owner", sa.String(120), nullable=False, server_default="maya"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "atlas_cards",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("board_id", sa.String(50), sa.ForeignKey("atlas_boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("subtitle", sa.String(200), nullable=True),
        sa.Column("icon", sa.String(50), nullable=True),
        sa.Column("span", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("type in ('kpi','line','bar','donut','table','form')", name="atlas_cards_type_check"),
        sa.CheckConstraint("span in (1,2)", name="atlas_cards_span_check"),
    )
    op.create_table(
        "atlas_alerts",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("sev", sa.String(10), nullable=False),
        sa.Column("icon", sa.String(50), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("meta", sa.String(200), nullable=False),
        sa.Column("time_label", sa.String(50), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.CheckConstraint("sev in ('high','med','low')", name="atlas_alerts_sev_check"),
    )
    op.create_table(
        "atlas_alert_reads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("alert_id", sa.String(50), sa.ForeignKey("atlas_alerts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner", sa.String(120), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("alert_id", "owner", name="atlas_alert_reads_alert_owner_key"),
    )
    op.create_table(
        "atlas_user_prefs",
        sa.Column("owner", sa.String(120), primary_key=True),
        sa.Column("theme", sa.String(20), nullable=False, server_default="calm"),
        sa.Column("accent", sa.String(40), nullable=False, server_default="oklch(0.58 0.15 252)"),
        sa.Column("density", sa.String(20), nullable=False, server_default="comfortable"),
        sa.Column("chat_side", sa.String(10), nullable=False, server_default="right"),
        sa.Column("rail_open", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("chat_open", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("dotgrid", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_table("atlas_user_prefs")
    op.drop_table("atlas_alert_reads")
    op.drop_table("atlas_alerts")
    op.drop_table("atlas_cards")
    op.drop_table("atlas_boards")
