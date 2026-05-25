"""add output deleted timestamp

Revision ID: 20260519_0002
Revises: 20260518_0001
Create Date: 2026-05-19
"""

from alembic import op
import sqlalchemy as sa


revision = "20260519_0002"
down_revision = "20260518_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """为 jobs 表添加 PDF 文件清理时间字段。"""
    op.add_column("jobs", sa.Column("output_deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """回滚 PDF 文件清理时间字段。"""
    op.drop_column("jobs", "output_deleted_at")
