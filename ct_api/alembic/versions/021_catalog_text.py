"""Catalogue text edited in ct-config: glossary aliases and who changed a term

The running service adds the columns itself (startup ALTERs in app/main.py) and seeds
catalog_domains / catalog_domain_patterns (alembic 020) from app/ai/seed/domains.yaml,
insert-only; this file is the record.
Design: docs/superpowers/specs/2026-10-19-clickhouse-schema-manager-design.md (Catalogue).

Revision ID: 021_catalog_text
Revises: 020_schema_manager
Create Date: 2026-10-20
"""
import sqlalchemy as sa
from alembic import op

revision = "021_catalog_text"
down_revision = "020_schema_manager"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_glossary", sa.Column("aliases", sa.JSON(), nullable=True, server_default="[]"))
    op.add_column("ai_glossary", sa.Column("updated_by", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_glossary", "updated_by")
    op.drop_column("ai_glossary", "aliases")
