"""F09 project milestone prerequisites."""

import sqlalchemy as sa
from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "milestone_dependencies",
        sa.Column("milestone_id", sa.Uuid(), sa.ForeignKey("milestones.id", ondelete="CASCADE"), primary_key=True),
        sa.Column(
            "depends_on_id", sa.Uuid(), sa.ForeignKey("milestones.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.CheckConstraint("milestone_id <> depends_on_id", name="milestone_not_self"),
    )
    op.create_index("ix_milestone_dependencies_depends_on_id", "milestone_dependencies", ["depends_on_id"])


def downgrade() -> None:
    op.drop_table("milestone_dependencies")
