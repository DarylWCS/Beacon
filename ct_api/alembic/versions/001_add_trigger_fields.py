"""Add trigger fields to cdc_mappings

Revision ID: 001
Revises:
Create Date: 2026-04-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cdc_mappings", sa.Column("trigger_field", sa.String(100), nullable=True))
    op.add_column("cdc_mappings", sa.Column("trigger_from", sa.String(200), nullable=True))
    op.add_column("cdc_mappings", sa.Column("trigger_to", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("cdc_mappings", "trigger_to")
    op.drop_column("cdc_mappings", "trigger_from")
    op.drop_column("cdc_mappings", "trigger_field")
