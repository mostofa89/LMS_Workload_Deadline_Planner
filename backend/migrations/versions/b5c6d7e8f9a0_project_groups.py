"""Boards can belong to a group project, with roles for its members. Cards get a description, a priority and a place in
their column.

Revision ID: b5c6d7e8f9a0
Revises: a4b5c6d7e8f0
"""

import sqlalchemy as sa
from alembic import op

revision = "b5c6d7e8f9a0"
down_revision = "a4b5c6d7e8f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("board_members", sa.Column("role", sa.String(length=60), server_default="Member", nullable=False))
    op.add_column("project_boards", sa.Column("assessment_id", sa.Uuid()))
    op.add_column("project_boards", sa.Column("created_by", sa.Uuid()))
    op.add_column("project_boards", sa.Column("role_requirements", sa.JSON(), server_default="[]", nullable=False))
    op.create_index("ix_project_boards_assessment_id", "project_boards", ["assessment_id"])
    op.create_foreign_key(None, "project_boards", "users", ["created_by"], ["id"], ondelete="SET NULL")
    op.create_foreign_key(None, "project_boards", "assessments", ["assessment_id"], ["id"], ondelete="SET NULL")
    op.add_column("project_cards", sa.Column("description", sa.Text(), server_default="", nullable=False))
    op.add_column("project_cards", sa.Column("priority", sa.String(length=10), server_default="medium", nullable=False))
    op.add_column("project_cards", sa.Column("position", sa.Integer(), server_default="0", nullable=False))


def downgrade() -> None:
    op.drop_column("project_cards", "position")
    op.drop_column("project_cards", "priority")
    op.drop_column("project_cards", "description")
    op.drop_index("ix_project_boards_assessment_id", table_name="project_boards")
    op.drop_column("project_boards", "role_requirements")
    op.drop_column("project_boards", "created_by")
    op.drop_column("project_boards", "assessment_id")
    op.drop_column("board_members", "role")
