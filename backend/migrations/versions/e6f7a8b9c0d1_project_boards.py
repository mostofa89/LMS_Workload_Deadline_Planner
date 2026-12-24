"""Feature 19 project boards, cards, activity and files."""

import sqlalchemy as sa
from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def timestamps():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade():
    op.create_table(
        "project_boards",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("section_id", sa.Uuid(), sa.ForeignKey("sections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("columns", sa.JSON(), nullable=False),
        *timestamps(),
    )
    op.create_table(
        "board_members",
        sa.Column("board_id", sa.Uuid(), sa.ForeignKey("project_boards.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "project_cards",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("board_id", sa.Uuid(), sa.ForeignKey("project_boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("column_id", sa.String(36), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("assignee_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("estimated_hours", sa.Float(), nullable=False),
        sa.Column("labels", sa.JSON(), nullable=False),
        sa.Column("checklist", sa.JSON(), nullable=False),
        *timestamps(),
    )
    op.create_table(
        "board_activity",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("board_id", sa.Uuid(), sa.ForeignKey("project_boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        # Retain the original identifier and title after a card is deleted.
        sa.Column("card_id", sa.Uuid()),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "card_attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("card_id", sa.Uuid(), sa.ForeignKey("project_cards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
    )
    for table, field in [
        ("project_boards", "section_id"), ("board_members", "user_id"),
        ("project_cards", "board_id"), ("project_cards", "due_at"),
        ("board_activity", "board_id"), ("card_attachments", "card_id"),
    ]:
        op.create_index(f"ix_{table}_{field}", table, [field])


def downgrade():
    for table in ("card_attachments", "board_activity", "project_cards", "board_members", "project_boards"):
        op.drop_table(table)
