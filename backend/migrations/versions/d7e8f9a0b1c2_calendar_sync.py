"""Calendar connections get tables. Exam sittings know their seats, their invigilators and who scheduled them.

Revision ID: d7e8f9a0b1c2
Revises: c6d7e8f9a0b1
"""

import sqlalchemy as sa
from alembic import op

revision = "d7e8f9a0b1c2"
down_revision = "c6d7e8f9a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("calendar_connections",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("access_token_encrypted", sa.String(length=2000)),
        sa.Column("refresh_token_encrypted", sa.Text()),
        sa.Column("external_calendar_id", sa.String(length=300)),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(length=300)),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "provider")
    )
    op.create_table("calendar_sync_records",
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("external_event_id", sa.String(length=200), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connection_id"], ["calendar_connections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("connection_id", "source_type", "source_id")
    )
    op.add_column("exam_sessions", sa.Column("seats", sa.Integer()))
    op.add_column("exam_sessions", sa.Column("invigilator_ids", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("exam_sessions", sa.Column("scheduled_by", sa.Uuid()))
    op.create_foreign_key(None, "exam_sessions", "users", ["scheduled_by"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_column("exam_sessions", "scheduled_by")
    op.drop_column("exam_sessions", "invigilator_ids")
    op.drop_column("exam_sessions", "seats")
    op.drop_table("calendar_sync_records")
    op.drop_table("calendar_connections")
