"""atlas_cards.type: the chart types of 2026-10-16 (bullet, heatmap, stacked_bar, waterfall)

The running service re-creates the check in its startup ALTERs (app/main.py), as it
does for the span check; this file is the record. donut stays allowed: existing donut
cards keep rendering, it is only no longer offered.

Revision ID: 017_card_types
Revises: 016_budgets
Create Date: 2026-10-17
"""
from alembic import op

revision = "017_card_types"
down_revision = "016_budgets"
branch_labels = None
depends_on = None

OLD = "type in ('kpi','line','bar','donut','table','form')"
NEW = "type in ('kpi','line','bar','donut','table','form','bullet','heatmap','stacked_bar','waterfall')"


def upgrade() -> None:
    op.drop_constraint("atlas_cards_type_check", "atlas_cards", type_="check")
    op.create_check_constraint("atlas_cards_type_check", "atlas_cards", NEW)


def downgrade() -> None:
    op.drop_constraint("atlas_cards_type_check", "atlas_cards", type_="check")
    op.create_check_constraint("atlas_cards_type_check", "atlas_cards", OLD)
