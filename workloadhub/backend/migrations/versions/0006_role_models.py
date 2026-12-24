"""role models: widen ML task names (grading, extension_demand, week_pressure, exam_slot, login_anomaly)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-05 11:40:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("model_versions", "ml_predictions")
NEW_TASKS = ("grading", "extension_demand", "week_pressure", "exam_slot", "login_anomaly")


def upgrade() -> None:
    for t in TABLES:
        op.alter_column(t, "task", existing_type=sa.String(12), type_=sa.String(30), existing_nullable=False)


def downgrade() -> None:
    # Rows for the role models don't fit the old width; remove them first (predictions, then versions).
    bind = op.get_bind()
    for t in ("ml_predictions", "model_versions"):
        bind.execute(sa.text(f"DELETE FROM {t} WHERE task = ANY(:tasks)"), {"tasks": list(NEW_TASKS)})
    for t in TABLES:
        op.alter_column(t, "task", existing_type=sa.String(30), type_=sa.String(12), existing_nullable=False)
