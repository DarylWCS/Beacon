"""Retire entity tracking; measures pre-aggregation flag; clear dead filters

Revision ID: 003
Revises: 002
Create Date: 2026-09-13

Recorded for reference; applied at runtime by app/main.py's lifespan (as 001/002 were).

ct-accumulator and ct-entity were retired: their Postgres tables were never read.
This revision drops the entity-tracking configuration tables in ct_config and adds
the `preaggregate` flag on accumulators (measures). Two runtime tables in the
*ct_data* database -- `accumulator_values` and `entities` -- are outside this
database and were dropped by hand:

    psql -d ct_data -c "DROP TABLE IF EXISTS accumulator_values; DROP TABLE IF EXISTS entities"
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "accumulators",
        sa.Column("preaggregate", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    # The old accumulator service never applied `filter`; the two stored values referenced
    # an `event_type` column the ClickHouse _raw tables do not have. Filters are now validated
    # ClickHouse predicates (app/metrics/predicate.py).
    op.execute("UPDATE accumulators SET filter = '' WHERE filter LIKE '%event_type%'")
    op.drop_table("entity_states")
    op.drop_table("entities")
    op.drop_table("entity_trackers")


def downgrade() -> None:
    # Table shapes as of 002 (see git history of app/models/entity_tracker.py, entity.py).
    op.create_table(
        "entity_trackers",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(100), nullable=False),
        sa.Column("key_field", sa.String(100), nullable=False, server_default=""),
        sa.Column("key_fields", sa.JSON(), nullable=False),
        sa.Column("key_separator", sa.String(10), nullable=False, server_default=":"),
        sa.Column("group_by", sa.JSON()),
        sa.Column("lifecycle_events", sa.JSON(), nullable=False),
        sa.Column("timing_metrics", sa.JSON()),
        sa.Column("output_event_type", sa.String(100), nullable=False, server_default=""),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean()),
        sa.Column("description", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "entity_states",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tracker_id", sa.String(50), sa.ForeignKey("entity_trackers.id", ondelete="CASCADE")),
        sa.Column("entity_key", sa.String(200), nullable=False, index=True),
        sa.Column("event_name", sa.String(100), nullable=False),
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dimensions", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "entities",
        sa.Column("tracker_id", sa.String(50), sa.ForeignKey("entity_trackers.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("entity_key", sa.String(200), primary_key=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.drop_column("accumulators", "preaggregate")
