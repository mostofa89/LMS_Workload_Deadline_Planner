"""Add project roles and project group conversations.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("boards", sa.Column("role_requirements", sa.JSON(), server_default="[]", nullable=False))
    op.add_column("board_members", sa.Column("role", sa.String(length=60), server_default="Member", nullable=False))
    op.add_column("conversations", sa.Column("board_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_conversations_board_id_boards",
        "conversations",
        "boards",
        ["board_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_conversations_board_id", "conversations", ["board_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_conversations_board_id", table_name="conversations")
    op.drop_constraint("fk_conversations_board_id_boards", "conversations", type_="foreignkey")
    op.drop_column("conversations", "board_id")
    op.drop_column("board_members", "role")
    op.drop_column("boards", "role_requirements")
