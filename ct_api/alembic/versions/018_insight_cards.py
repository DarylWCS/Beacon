"""Beacon AI question cards: atlas_cards.insight_binding, the 'insight' type, insight_runs

The running service makes these itself (create_all for insight_runs, and the startup
ALTERs in app/main.py for the column and the type check); this file is the record.
Design: docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md.

Revision ID: 018_insight_cards
Revises: 017_card_types
Create Date: 2026-10-18
"""
import sqlalchemy as sa
from alembic import op

revision = "018_insight_cards"
down_revision = "017_card_types"
branch_labels = None
depends_on = None

OLD = "type in ('kpi','line','bar','donut','table','form','bullet','heatmap','stacked_bar','waterfall')"
NEW = ("type in ('kpi','line','bar','donut','table','form','bullet','heatmap','stacked_bar',"
       "'waterfall','insight')")


def upgrade() -> None:
    op.add_column("atlas_cards", sa.Column("insight_binding", sa.JSON(), nullable=True))
    op.drop_constraint("atlas_cards_type_check", "atlas_cards", type_="check")
    op.create_check_constraint("atlas_cards_type_check", "atlas_cards", NEW)
    op.create_table(
        "insight_runs",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("card_id", sa.String(50),
                  sa.ForeignKey("atlas_cards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("scope_key", sa.String(500), nullable=False, server_default=""),
        sa.Column("plan_version", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("step_results", sa.JSON(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("trace", sa.JSON(), nullable=True),
        sa.Column("usage", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
    )
    op.create_index("insight_runs_card_started_idx", "insight_runs", ["card_id", "started_at"])


def downgrade() -> None:
    op.drop_index("insight_runs_card_started_idx", "insight_runs")
    op.drop_table("insight_runs")
    op.drop_constraint("atlas_cards_type_check", "atlas_cards", type_="check")
    op.create_check_constraint("atlas_cards_type_check", "atlas_cards", OLD)
    op.drop_column("atlas_cards", "insight_binding")
