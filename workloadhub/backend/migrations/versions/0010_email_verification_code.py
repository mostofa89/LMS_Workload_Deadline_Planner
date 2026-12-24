"""Email verification by code: a hashed 6-digit code and a wrong-attempt counter on each verification token.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("email_verification_tokens", sa.Column("code_hash", sa.String(length=64), nullable=True))
    op.add_column(
        "email_verification_tokens",
        sa.Column("code_attempts", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("email_verification_tokens", "code_attempts")
    op.drop_column("email_verification_tokens", "code_hash")
