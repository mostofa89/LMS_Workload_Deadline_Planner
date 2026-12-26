"""The finer permissions: what each role holds, where, and how they follow the 12 main ones."""

from __future__ import annotations

import uuid

import pytest

from app.controllers.security import (
    DEFAULT_ROLE_CAPS,
    FINER,
    KNOWN_CAPABILITIES,
    SYSTEM_ROLES,
    TA_CAPS,
    NotFound,
    PermissionDenied,
    academic_principal,
    require_section,
)
from app.models import PermissionOverride
from app.views.schemas import Principal as Identity


@pytest.fixture
def caller(db):
    def load(user):
        db.flush()
        return academic_principal(db, Identity(id=user.id, email=user.email, roles=[], capabilities=set(),
                                               institution_id=user.institution_id, session_id=uuid.uuid4()))

    return load


def test_every_built_in_role_has_its_finer_permissions():
    assert set(DEFAULT_ROLE_CAPS) == set(SYSTEM_ROLES)
    assert set(FINER) <= KNOWN_CAPABILITIES


def test_a_permission_counts_only_in_its_scope(world, db, caller):
    ivan = caller(world.instructor)
    assert ivan.holds("submission.grade") and not ivan.has("submission.grade")
    assert require_section(db, ivan, "submission.grade", world.s1.id).section_id == world.s1.id
    with pytest.raises(PermissionDenied):
        require_section(db, ivan, "submission.grade", world.s2.id)
    with pytest.raises(NotFound):  # another institution's section doesn't exist for them
        require_section(db, caller(world.foreign), "course.read", world.s1.id)


def test_switching_a_main_permission_off_takes_the_finer_ones_away(world, db, caller):
    change = PermissionOverride(institution_id=world.inst.id, role_key="instructor", overrides={"courses.write": False})
    db.add(change)
    held = caller(world.instructor).caps
    assert not held & FINER["courses.write"] and "submission.read" in held

    change.overrides = {"submission.grade": True, "courses.write": False}
    assert caller(world.instructor).caps & FINER["courses.write"] == {"submission.grade"}


def test_a_grant_can_be_narrowed_with_main_or_finer_permissions(world, caller):
    assert caller(world.ta).caps == {"course.read", "assessment.read", "submission.read"}
    grant = world.ta.roles[0]
    grant.granted_capabilities = ["courses.read"]
    assert caller(world.ta).caps == TA_CAPS & FINER["courses.read"]
    grant.granted_capabilities = ["courses.write", "admin.manage"]
    assert "submission.grade" in caller(world.ta).caps and "admin.manage" not in caller(world.ta).caps
