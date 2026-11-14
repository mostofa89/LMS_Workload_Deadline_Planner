"""Routes for the signed-in user (/me), user administration, roles, grants and guardian links."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.controllers import (
    actions,
    queries,
)
from app.controllers.controllers import get_setting
from app.controllers.domains import (
    access_control,
    advising,
    identity,
    self_signup,
)
from app.controllers.permissions import (
    CAPABILITIES,
    Principal,
)
from app.database import get_db
from app.models.models import (
    GuardianInvite,
    RegistrationKey,
    Role,
    User,
    UserRole,
)
from app.security import get_principal, require
from app.utils import (
    NotFound,
    Page,
    PageParams,
    apply_sort,
    paginate,
)
from app.views import schemas
from app.views.dependencies import (
    _link,
    _scope_in_institution,
    _target,
)
from app.views.serializers import (
    _grant_out,
    _grants,
    _invite_out,
    _key_out,
    _link_out,
    _role_out,
    _user_out,
)

# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
# Controllers: profile, preferences, users, roles, grants, advisor and guardian links.
router = APIRouter(tags=["users"])


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
@router.post("/users/{user_id}/mfa-reset", status_code=204)
def mfa_reset(
    user_id: uuid.UUID,
    body: schemas.MfaResetIn,
    p: Principal = Depends(require("mfa.reset")),
    db: Session = Depends(get_db),
) -> Response:
    identity.admin_reset_mfa(db, p.user, _target(db, p, user_id), body.reason, p.ip)
    db.commit()
    return Response(status_code=204)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/capabilities", response_model=list[schemas.CapabilityOut])
def capabilities(_: Principal = Depends(get_principal)) -> list[schemas.CapabilityOut]:
    return [schemas.CapabilityOut(key=k, description=d) for k, d in CAPABILITIES.items()]


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/users", response_model=Page[schemas.UserOut])
def list_users(
    params: PageParams = Depends(), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Page[schemas.UserOut]:
    stmt = queries.users_stmt(p, params.q)
    stmt = apply_sort(stmt, params.sort, {"name": User.full_name, "email": User.email}, User.full_name)
    rows, total = paginate(db, stmt, params)
    if actions.record_user_search(db, p, params.q):
        db.commit()
    return Page(items=[_user_out(u) for u in rows], total=total, limit=params.limit, offset=params.offset)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.post("/users", response_model=schemas.UserOut, status_code=201)
def create_user(
    body: schemas.UserCreateIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.UserOut:
    # Invitation = an email-confirmation link that also sets the first
    # password; the admin never sees or chooses a password.
    u = access_control.create_user(db, p, body.email, body.full_name, body.timezone, body.role_key)
    db.commit()
    db.refresh(u)
    return _user_out(u)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.patch("/users/{user_id}/status", response_model=schemas.UserOut)
def set_status(
    user_id: uuid.UUID,
    body: schemas.UserStatusIn,
    p: Principal = Depends(require("user.manage")),
    db: Session = Depends(get_db),
) -> schemas.UserOut:
    u = _target(db, p, user_id)
    access_control.set_status(db, p, u, body.status, body.reason)
    db.commit()
    return _user_out(u)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/users/{user_id}/roles", response_model=list[schemas.GrantOut])
def user_grants(
    user_id: uuid.UUID, p: Principal = Depends(require("role.manage")), db: Session = Depends(get_db)
) -> list[schemas.GrantOut]:
    return _grants(_target(db, p, user_id))


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.post("/users/{user_id}/roles", response_model=schemas.GrantOut, status_code=201)
def add_grant(
    user_id: uuid.UUID,
    body: schemas.GrantIn,
    p: Principal = Depends(require("role.manage")),
    db: Session = Depends(get_db),
) -> schemas.GrantOut:
    g = access_control.grant_role(
        db, p, _target(db, p, user_id), body.role_key, body.scope_type, body.scope_id, body.granted_capabilities
    )
    db.commit()
    return _grant_out(g)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.delete("/users/{user_id}/roles/{grant_id}", status_code=204)
def remove_grant(
    user_id: uuid.UUID,
    grant_id: uuid.UUID,
    p: Principal = Depends(require("role.manage")),
    db: Session = Depends(get_db),
) -> Response:
    g = db.get(UserRole, grant_id)
    if g is None or g.user_id != _target(db, p, user_id).id:
        raise NotFound()
    access_control.revoke_grant(db, p, g)
    db.commit()
    return Response(status_code=204)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.get("/roles", response_model=list[schemas.RoleOut])
def list_roles(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.RoleOut]:
    return [_role_out(r) for r in queries.visible_roles(db, p)]


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.post("/roles", response_model=schemas.RoleOut, status_code=201)
def create_role(
    body: schemas.RoleIn, p: Principal = Depends(require("role.manage")), db: Session = Depends(get_db)
) -> schemas.RoleOut:
    r = access_control.create_custom_role(
        db, p, body.key, body.name, body.description, body.default_scope, body.capabilities
    )
    db.commit()
    return _role_out(r)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@router.put("/roles/{role_id}/capabilities", response_model=schemas.RoleOut)
def set_role_caps(
    role_id: uuid.UUID,
    body: schemas.RoleCapsIn,
    p: Principal = Depends(require("role.manage")),
    db: Session = Depends(get_db),
) -> schemas.RoleOut:
    r = db.get(Role, role_id)
    if r is None:
        raise NotFound()
    access_control.set_role_caps(db, p, r, body.capabilities)
    db.commit()
    return _role_out(r)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@router.get("/me", response_model=schemas.MeOut)
def me(p: Principal = Depends(get_principal)) -> schemas.MeOut:
    u = p.user
    return schemas.MeOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        photo_url=u.photo_url,
        phone=u.phone,
        timezone=u.timezone,
        locale=u.locale,
        roles=sorted(p.role_keys),
        capabilities=sorted({c for g in p.grants for c in g.caps}),
        grants=_grants(u),
        institution_id=u.institution_id,
    )


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@router.patch("/me", response_model=schemas.MeOut)
def update_me(
    body: schemas.ProfileIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MeOut:
    for k, val in body.model_dump(exclude_unset=True).items():
        setattr(p.user, k, val)
    db.commit()
    return me(p)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@router.get("/me/preferences", response_model=schemas.PreferencesModel)
def get_prefs(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.PreferencesModel:
    pref = identity.preferences(db, p.id)
    db.commit()
    return schemas.PreferencesModel.model_validate(pref, from_attributes=True)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
@router.put("/me/preferences", response_model=schemas.PreferencesModel)
def put_prefs(
    body: schemas.PreferencesModel, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.PreferencesModel:
    pref = identity.preferences(db, p.id)
    for k, val in body.model_dump().items():
        setattr(pref, k, val)
    db.commit()
    return body


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.post("/advisor-assignments", status_code=201)
def assign_advisor(
    body: schemas.AdvisorAssignIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> dict[str, str]:
    a = advising.assign_advisor(db, p, body.advisor_id, body.student_id)
    db.commit()
    return {"id": str(a.id)}


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/guardian-links", response_model=schemas.GuardianLinkOut, status_code=201)
def create_link(
    body: schemas.GuardianLinkIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = self_signup.create_guardian_link(
        db, p, body.guardian_id, body.student_id, body.permitted_fields, body.notify
    )
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/guardian-links", response_model=list[schemas.GuardianLinkOut])
def my_links(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.GuardianLinkOut]:
    return [_link_out(db, link) for link in queries.visible_guardian_links(db, p)]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/guardian-links/{link_id}/consent", response_model=schemas.GuardianLinkOut)
def consent(
    link_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = _link(db, link_id)
    self_signup.consent_guardian_link(db, p, link)
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/guardian-links/{link_id}/verify", response_model=schemas.GuardianLinkOut)
def verify(
    link_id: uuid.UUID, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = _link(db, link_id)
    student = db.get(User, link.student_id)
    if student is None or student.institution_id != p.institution_id:
        raise NotFound()
    self_signup.verify_guardian_link(db, p, link)
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/guardian-links/{link_id}/revoke", response_model=schemas.GuardianLinkOut)
def revoke_link(
    link_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = _link(db, link_id)
    self_signup.revoke_guardian_link(db, p, link)
    db.commit()
    return _link_out(db, link)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/admin/registration-keys", response_model=list[schemas.RegistrationKeyOut])
def list_keys(
    p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> list[schemas.RegistrationKeyOut]:
    return [_key_out(k) for k in queries.institution_registration_keys(db, p)]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/admin/registration-keys", response_model=schemas.RegistrationKeyCreatedOut, status_code=201)
def issue_key(
    body: schemas.RegistrationKeyIn, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.RegistrationKeyCreatedOut:
    if body.scope_id is not None and not _scope_in_institution(db, body.scope_type, body.scope_id, p.institution_id):
        raise NotFound()
    k, raw = self_signup.issue_registration_key(
        db,
        institution_id=p.institution_id,
        role_key=body.role_key,
        scope_type=body.scope_type,
        scope_id=body.scope_id,
        label=body.label,
        max_uses=body.max_uses,
        expires_in_days=body.expires_in_days,
        actor_id=p.id,
        ip=p.ip,
        actor=p,
    )
    db.commit()
    db.refresh(k)
    return schemas.RegistrationKeyCreatedOut(**_key_out(k).model_dump(), key=raw)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/admin/registration-keys/{key_id}/revoke", response_model=schemas.RegistrationKeyOut)
def revoke_key(
    key_id: uuid.UUID, p: Principal = Depends(require("user.manage")), db: Session = Depends(get_db)
) -> schemas.RegistrationKeyOut:
    k = db.get(RegistrationKey, key_id)
    if k is None or k.institution_id != p.institution_id:
        raise NotFound()
    self_signup.revoke_registration_key(db, k, p.id, p.ip)
    db.commit()
    return _key_out(k)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/me/guardian-invites/options", response_model=list[str])
def invite_field_options(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[str]:
    """Fields the institution allows a guardian link to expose (the policy ceiling)."""

    return sorted(get_setting(db, p.institution_id, "guardian.allowed_fields"))


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.get("/me/guardian-invites", response_model=list[schemas.GuardianInviteOut])
def my_invites(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.GuardianInviteOut]:
    return [_invite_out(i) for i in queries.my_guardian_invites(db, p)]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/me/guardian-invites", response_model=schemas.GuardianInviteCreatedOut, status_code=201)
def create_invite(
    body: schemas.GuardianInviteIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianInviteCreatedOut:
    inv, raw = self_signup.create_guardian_invite(db, p, body.permitted_fields, body.notify)
    db.commit()
    return schemas.GuardianInviteCreatedOut(**_invite_out(inv).model_dump(), code=raw)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/me/guardian-invites/{invite_id}/revoke", response_model=schemas.GuardianInviteOut)
def revoke_invite(
    invite_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianInviteOut:
    inv = db.get(GuardianInvite, invite_id)
    if inv is None:
        raise NotFound()
    self_signup.revoke_guardian_invite(db, p, inv)
    db.commit()
    return _invite_out(inv)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
@router.post("/me/guardian-links/redeem", response_model=schemas.GuardianLinkOut, status_code=201)
def redeem_invite(
    body: schemas.RedeemCodeIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianLinkOut:
    link = self_signup.redeem_guardian_invite(db, p, body.code)
    db.commit()
    return _link_out(db, link)
