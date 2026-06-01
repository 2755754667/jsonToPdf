"""add users and template quota metadata

Revision ID: 20260601_0005
Revises: 20260527_0004
Create Date: 2026-06-01
"""

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260601_0005"
down_revision = "20260527_0004"
branch_labels = None
depends_on = None


TEMPLATE_SEEDS = [
    ("00000000-0000-0000-0000-000000000101", "invoice", "invoice", "built_in"),
    ("00000000-0000-0000-0000-000000000102", "report", "report", "built_in"),
    ("00000000-0000-0000-0000-000000000103", "resume", "resume", "built_in"),
    ("00000000-0000-0000-0000-000000000104", "proposal", "proposal", "built_in"),
    ("00000000-0000-0000-0000-000000000105", "product_catalog", "product_catalog", "built_in"),
    ("00000000-0000-0000-0000-000000000106", "__design__", "用户设计模板", "designer"),
]


def upgrade() -> None:
    """Add lightweight users, template records, and job quota scope metadata."""
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_key", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_user_key", "users", ["user_key"], unique=True)

    op.create_table(
        "pdf_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("template_name", sa.String(length=100), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("template_type", sa.String(length=50), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_pdf_templates_template_name", "pdf_templates", ["template_name"], unique=True)

    now = datetime.now(timezone.utc)
    templates_table = sa.table(
        "pdf_templates",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("template_name", sa.String),
        sa.column("display_name", sa.String),
        sa.column("template_type", sa.String),
        sa.column("active", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        templates_table,
        [
            {
                "id": template_id,
                "template_name": template_name,
                "display_name": display_name,
                "template_type": template_type,
                "active": True,
                "created_at": now,
                "updated_at": now,
            }
            for template_id, template_name, display_name, template_type in TEMPLATE_SEEDS
        ],
    )

    op.add_column("jobs", sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("jobs", sa.Column("template_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("jobs", sa.Column("quota_scope_type", sa.String(length=50), nullable=True))
    op.add_column("jobs", sa.Column("quota_scope_key", sa.String(length=100), nullable=True))
    op.create_foreign_key("fk_jobs_user_id_users", "jobs", "users", ["user_id"], ["id"])
    op.create_foreign_key("fk_jobs_template_id_pdf_templates", "jobs", "pdf_templates", ["template_id"], ["id"])
    op.create_index("ix_jobs_user_id", "jobs", ["user_id"])
    op.create_index("ix_jobs_template_id", "jobs", ["template_id"])


def downgrade() -> None:
    """Remove user/template quota metadata."""
    op.drop_index("ix_jobs_template_id", table_name="jobs")
    op.drop_index("ix_jobs_user_id", table_name="jobs")
    op.drop_constraint("fk_jobs_template_id_pdf_templates", "jobs", type_="foreignkey")
    op.drop_constraint("fk_jobs_user_id_users", "jobs", type_="foreignkey")
    op.drop_column("jobs", "quota_scope_key")
    op.drop_column("jobs", "quota_scope_type")
    op.drop_column("jobs", "template_id")
    op.drop_column("jobs", "user_id")
    op.drop_index("ix_pdf_templates_template_name", table_name="pdf_templates")
    op.drop_table("pdf_templates")
    op.drop_index("ix_users_user_key", table_name="users")
    op.drop_table("users")
