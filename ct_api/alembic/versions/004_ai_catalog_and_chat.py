"""Beacon assistant: semantic catalogue, chat transcripts, provider config

Revision ID: 004
Revises: 003
Create Date: 2026-09-13

Recorded for reference; applied at runtime by app/main.py's lifespan (as 001-003 were).
The tables themselves come from Base.metadata.create_all; the lifespan adds
atlas_cards.query_binding and the Postgres-only search indexes.

Note the versions directory carries duplicate leading numbers from older branches --
follow the revision/down_revision chain, not the filenames. 003 is
003_retire_entity_tracking.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_catalog_tables",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("database", sa.String(64), nullable=False),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="other"),
        sa.Column("domain", sa.String(40)),
        sa.Column("display_name", sa.String(160)),
        sa.Column("description", sa.Text()),
        sa.Column("business_process", sa.Text()),
        sa.Column("grain", sa.Text()),
        sa.Column("needs_final", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("preferred_view", sa.String(160)),
        sa.Column("entity_key", sa.JSON()),
        sa.Column("time_column", sa.String(128)),
        sa.Column("source_ref", sa.String(120)),
        sa.Column("tags", sa.JSON()),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("row_count", sa.BigInteger()),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("database", "table_name", name="ai_catalog_tables_key"),
    )
    op.create_index("ai_catalog_tables_domain_idx", "ai_catalog_tables", ["domain"])

    op.create_table(
        "ai_catalog_columns",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("table_id", sa.String(50),
                  sa.ForeignKey("ai_catalog_tables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("ch_type", sa.String(120), nullable=False, server_default=""),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("description", sa.Text()),
        sa.Column("unit", sa.String(40)),
        sa.Column("role", sa.String(20), nullable=False, server_default="dimension"),
        sa.Column("cast_hint", sa.String(200)),
        sa.Column("low_cardinality", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("sample_values", sa.JSON()),
        sa.Column("valid_values_ref", sa.String(160)),
        sa.Column("fk_table_id", sa.String(50)),
        sa.Column("fk_column", sa.String(128)),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("table_id", "name", name="ai_catalog_columns_key"),
    )
    op.create_index("ai_catalog_columns_table_idx", "ai_catalog_columns", ["table_id"])

    op.create_table(
        "ai_glossary",
        sa.Column("term", sa.String(60), primary_key=True),
        sa.Column("expansion", sa.String(200)),
        sa.Column("definition", sa.Text(), nullable=False, server_default=""),
        sa.Column("see_also", sa.JSON()),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "ai_query_examples",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("sql", sa.Text(), nullable=False),
        sa.Column("card_type", sa.String(20)),
        sa.Column("notes", sa.Text()),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("verified_by", sa.String(120)),
        sa.Column("last_run_ok", sa.Boolean()),
        sa.Column("tags", sa.JSON()),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "ai_providers",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False, server_default="anthropic"),
        sa.Column("display_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("base_url", sa.String(300)),
        sa.Column("api_key_env", sa.String(120), nullable=False, server_default="ANTHROPIC_API_KEY"),
        sa.Column("effort", sa.String(20), nullable=False, server_default="medium"),
        sa.Column("max_tool_rounds", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("capabilities_override", sa.JSON()),
        sa.Column("notes", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "atlas_chat_sessions",
        sa.Column("id", sa.String(50), primary_key=True),
        sa.Column("owner", sa.String(120), nullable=False, server_default="maya"),
        sa.Column("board_id", sa.String(50)),
        sa.Column("title", sa.String(200)),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("atlas_chat_sessions_owner_idx", "atlas_chat_sessions", ["owner", "board_id"])

    op.create_table(
        "atlas_chat_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.String(50),
                  sa.ForeignKey("atlas_chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("usage", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("session_id", "seq", name="atlas_chat_messages_seq_key"),
    )
    op.create_index("atlas_chat_messages_session_idx", "atlas_chat_messages", ["session_id", "seq"])

    op.add_column("atlas_cards", sa.Column("query_binding", sa.JSON()))

    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ai_providers_one_default_idx "
        "ON ai_providers (is_default) WHERE is_default"
    )
    for tbl in ("ai_catalog_tables", "ai_catalog_columns", "ai_query_examples"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS {tbl}_search_idx "
            f"ON {tbl} USING gin (to_tsvector('english', search_text))"
        )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ai_providers_one_default_idx")
    for tbl in ("ai_catalog_tables", "ai_catalog_columns", "ai_query_examples"):
        op.execute(f"DROP INDEX IF EXISTS {tbl}_search_idx")
    op.drop_column("atlas_cards", "query_binding")
    op.drop_table("atlas_chat_messages")
    op.drop_table("atlas_chat_sessions")
    op.drop_table("ai_providers")
    op.drop_table("ai_query_examples")
    op.drop_table("ai_glossary")
    op.drop_table("ai_catalog_columns")
    op.drop_table("ai_catalog_tables")
