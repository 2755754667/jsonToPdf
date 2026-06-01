"""add export quotas table

Revision ID: 20260526_0003
Revises: 20260519_0002
Create Date: 2026-05-26
"""

from alembic import op
import sqlalchemy as sa


revision = "20260526_0003"
down_revision = "20260519_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create export quota table for global and future scoped PDF export limits."""
    op.create_table(
        "export_quotas",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column("scope_type", sa.String(length=50), nullable=False),
        sa.Column("scope_key", sa.String(length=100), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("remaining_count", sa.Integer(), nullable=False),
        sa.Column("claimed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope_type", "scope_key", name="uq_export_quotas_scope"),
    )


def downgrade() -> None:
    """Drop export quota table."""
    op.drop_table("export_quotas")

