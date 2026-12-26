import json
from datetime import timedelta
import pytest
from sqlalchemy import select
from app import models as m
from app.controllers import controls, security
from app.deploy import bootstrap, SetupError
from tests.test_deploy import credentials


def test_private_invites(db, client, capsys):
    roles = (
        "student",
        "instructor",
        "teaching_assistant",
        "advisor",
        "admin",
        "superadmin",
        "coordinator",
        "registrar",
        "department_head",
        "support",
    )
    keys = {r: security.role_prefix(r) + "-" + security.human_code(6) for r in roles}
    env = credentials() | {"BOOTSTRAP_INVITATIONS": json.dumps(keys)}
    bootstrap(db, env)
    db.commit()
    bootstrap(db, env)
    db.commit()
    rows = db.scalars(select(m.RegistrationKey)).all()
    assert len(rows) == len(roles)
    for row in rows:
        raw = keys[row.role_key]
        assert row.max_uses == 1 and row.uses == 0
        assert row.key_hash == controls.registration_key_digest(raw)
        assert row.key_hint == raw[-4:]
        assert row.expires_at - row.created_at <= timedelta(
            days=2 if row.role_key in ("superadmin", "admin") else 14, minutes=1
        )
    assert len(db.scalars(select(m.User)).all()) == 1
    data = client.get("/api/v1/auth/signup/options").json()
    assert data["institutions"][0]["students_open"]
    log = capsys.readouterr()
    for secret in list(keys.values()) + [env["BOOTSTRAP_ADMIN_PASSWORD"]]:
        assert secret not in str(data) + log.err + log.out


@pytest.mark.parametrize(
    "invalid", ['{"admin":"no"}', "[]", "not-json", '{"unlisted":1}', '{"student":null}']
)
def test_invalid_invites_rollback(db, invalid):
    with pytest.raises(SetupError):
        with db.begin():
            bootstrap(db, credentials() | {"BOOTSTRAP_INVITATIONS": invalid})
    assert not db.scalar(select(m.User.id))
    assert not db.scalar(select(m.Institution.id))
