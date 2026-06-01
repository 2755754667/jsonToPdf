"""add client failure penalties

Revision ID: 20260527_0004
Revises: 20260526_0003
Create Date: 2026-05-27
"""

from alembic import op
import sqlalchemy as sa


revision = "20260527_0004"
down_revision = "20260526_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add client failure windows and job client identity for temporary blocking."""
    op.add_column("jobs", sa.Column("client_key", sa.String(length=200), nullable=True))
    op.create_index("ix_jobs_client_key", "jobs", ["client_key"])
    op.create_table(
        "client_failure_penalties",
        sa.Column("client_key", sa.String(length=200), primary_key=True, nullable=False),
        sa.Column("failure_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Remove client failure windows and job client identity."""
    op.drop_table("client_failure_penalties")
    op.drop_index("ix_jobs_client_key", table_name="jobs")
    op.drop_column("jobs", "client_key")

