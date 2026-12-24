"""Live calendar providers (F24): encrypted refresh token and the app-created calendar's id.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("calendar_connections", sa.Column("refresh_token_encrypted", sa.Text(), nullable=True))
    op.add_column("calendar_connections", sa.Column("external_calendar_id", sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column("calendar_connections", "external_calendar_id")
    op.drop_column("calendar_connections", "refresh_token_encrypted")
