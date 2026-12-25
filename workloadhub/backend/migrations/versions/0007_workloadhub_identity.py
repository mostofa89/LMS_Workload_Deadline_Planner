"""WorkloadHub identity: role keys, user profile fields, per-role permission overrides

- Built-in role keys follow the WorkloadHub UI: course_coordinator -> coordinator, academic_advisor -> advisor,
  guardian -> parent, system_admin -> admin, helpdesk -> support. The `superadmin` role is created by
  `python -m app.seed roles` (run by the migrate step).
- users: department, avatar_initials, title, external_id, last_active_at.
- permission_overrides: per-institution capability changes to built-in roles.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-05 23:50:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RENAMES = {
    "course_coordinator": "coordinator",
    "academic_advisor": "advisor",
    "guardian": "parent",
    "system_admin": "admin",
    "helpdesk": "support",
}


def _rename(old_to_new: dict[str, str]) -> None:
    bind = op.get_bind()
    for old, new in old_to_new.items():
        clash = bind.execute(
            sa.text(
                "SELECT r1.institution_id FROM roles r1 JOIN roles r2 "
                "ON r1.institution_id IS NOT DISTINCT FROM r2.institution_id "
                "WHERE r1.key = :old AND r1.is_system AND r2.key = :new"
            ),
            {"old": old, "new": new},
        ).first()
        if clash is not None:
            raise RuntimeError(
                f"Cannot rename built-in role {old!r} to {new!r}: a role with key {new!r} already exists. "
                "Rename that custom role first; nothing was changed."
            )
        bind.execute(sa.text("UPDATE roles SET key = :new WHERE key = :old AND is_system"), {"old": old, "new": new})
        bind.execute(
            sa.text("UPDATE registration_keys SET role_key = :new WHERE role_key = :old"), {"old": old, "new": new}
        )


def upgrade() -> None:
    _rename(RENAMES)
    op.add_column("users", sa.Column("department", sa.String(120), nullable=False, server_default=""))
    op.add_column("users", sa.Column("avatar_initials", sa.String(8), nullable=False, server_default=""))
    op.add_column("users", sa.Column("title", sa.String(200), nullable=False, server_default=""))
    op.add_column("users", sa.Column("external_id", sa.String(40), nullable=True))
    op.add_column("users", sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_users_department"), "users", ["department"])
    # Initials for existing users (first letters of the first two words of the name).
    op.execute(
        "UPDATE users SET avatar_initials = upper(left(split_part(full_name, ' ', 1), 1) "
        "|| left(split_part(full_name, ' ', 2), 1))"
    )
    op.create_table(
        "permission_overrides",
        sa.Column("institution_id", sa.Uuid(), nullable=False),
        sa.Column("role_key", sa.String(60), nullable=False),
        sa.Column("overrides", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
            name=op.f("fk_permission_overrides_institution_id_institutions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f("fk_permission_overrides_updated_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("institution_id", "role_key", name=op.f("pk_permission_overrides")),
    )


def downgrade() -> None:
    op.drop_table("permission_overrides")
    op.drop_index(op.f("ix_users_department"), table_name="users")
    for col in ("last_active_at", "external_id", "title", "avatar_initials", "department"):
        op.drop_column("users", col)
    op.execute("DELETE FROM roles WHERE key = 'superadmin' AND is_system")
    _rename({v: k for k, v in RENAMES.items()})
