"""The command that creates an administrator for an institution without one."""

import sys
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app import recover_admin as command
from app.controllers import controls
from app.controllers.security import AppError
from app.database import Base
from app.main import app
from app.models import Institution, Record, User, UserPreferences, UserRole
from tests.postgres import temporary_server

EMAIL, PASSWORD = "owner@example.org", "Correct-Horse-Battery-42"


def rows(db) -> list[int]:
    return [db.scalar(select(func.count()).select_from(t)) for t in (User, UserRole, UserPreferences, Record, Institution)]


@pytest.fixture
def terminal(monkeypatch, db_factory):
    """Answers the questions of the command: the visible ones, then the password twice."""
    def answer(*visible, passwords=(PASSWORD, PASSWORD)):
        typed, hidden = iter(visible), iter(passwords)
        monkeypatch.setattr(sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
        monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
        monkeypatch.setattr(command, "getpass", lambda prompt="": next(hidden))
        monkeypatch.setattr(command, "SessionLocal", db_factory)
        with warnings.catch_warnings():
            command.main()

    return answer


def test_creates_one_administrator_who_can_sign_in(client, db, institution, account, terminal, capsys):
    account("sam", "student")
    account("other", "admin", tenant=_other(db).id)  # an administrator somewhere else doesn't count
    before = rows(db)
    terminal(institution.name, "Owner@Example.org")

    assert [after - old for after, old in zip(rows(db), before)] == [1, 1, 1, 2, 0]
    user = db.scalar(select(User).where(User.email == EMAIL))
    assert (user.institution_id, [(g.role.key, g.scope_type) for g in user.roles]) == (
        institution.id, [("admin", "institution")])
    signed_in = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()
    assert signed_in["status"] == "authenticated"
    made = client.post("/api/v1/app/registration-keys", json={"role": "student"},
                       headers={"Authorization": f"Bearer {signed_in['access_token']}"})
    assert made.is_success

    audit = db.scalars(select(Record).where(Record.target_id == user.id, Record.category == "access")).all()
    assert {r.action for r in audit} == {"access.admin_recovered", "access.role_granted"}
    assert {(r.institution_id, r.actor_id) for r in audit} == {(institution.id, None)}
    shown = capsys.readouterr()
    for text in (shown.out, shown.err, *(f"{r.summary}{r.meta}" for r in audit)):
        assert PASSWORD not in text and user.password_hash not in text

    with pytest.raises(SystemExit, match="already has an administrator: ow•••@example.org"):
        terminal(institution.name, "second@example.org")


def _other(db) -> Institution:
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    return other


@pytest.mark.parametrize("role,status", [("admin", "active"), ("superadmin", "active"), ("admin", "disabled")])
def test_refuses_if_there_is_an_administrator(db, institution, account, terminal, role, status):
    db.get(User, account("boss", role).id).status = status
    db.commit()
    before = rows(db)
    with pytest.raises(SystemExit, match="Nothing was changed. Test University already has an administrator"):
        terminal(institution.name, EMAIL)
    with pytest.raises(AppError, match="already has an administrator"):  # checked again when it is saved
        controls.recover_admin(db, institution.id, EMAIL, PASSWORD)
    assert rows(db) == before


@pytest.mark.parametrize("answers,passwords,message", [
    (("Nowhere",), (), "Type exactly one name"),
    (("Test University", "not-an-email"), (), "Nothing was changed"),
    (("Test University", EMAIL), (PASSWORD, PASSWORD + "!"), "don't match"),
    (("Test University", EMAIL), ("Too-Short-1", "Too-Short-1"), "at least 20 characters"),
    (("Test University", EMAIL), ("a" * 30, "a" * 30), "10 of them different"),
    (("Test University", EMAIL), ("owner-Battery-Staple-42",) * 2, "contains your email username"),
    (("Test University", "SAM@example.com"), (PASSWORD, PASSWORD), "already exists"),  # never promotes someone
])
def test_a_wrong_answer_changes_nothing(db, institution, account, terminal, answers, passwords, message):
    account("sam", "student")
    before = rows(db)
    with pytest.raises(SystemExit, match=message):
        terminal(*answers, passwords=passwords)
    assert rows(db) == before


def test_a_failure_halfway_undoes_everything(db, institution, terminal, monkeypatch, capsys):
    def broken(*args, **kwargs):
        raise RuntimeError(f"failed with {PASSWORD}")

    monkeypatch.setattr(controls, "_record_admin", broken)  # the last step
    before = rows(db)
    with pytest.raises(SystemExit) as stopped:
        terminal(institution.name, EMAIL)
    assert "RuntimeError" in str(stopped.value) and PASSWORD not in str(stopped.value) + capsys.readouterr().out
    assert rows(db) == before


def test_needs_a_terminal_and_has_no_web_address(monkeypatch):
    monkeypatch.setattr(sys, "stdin", type("Pipe", (), {"isatty": lambda self: False})())
    with pytest.raises(SystemExit, match="terminal"):
        command.main()
    assert not [path for path in app.openapi()["paths"] if "recover" in path and "admin" in path]


def test_two_runs_at_once_create_one_administrator(tmp_path):
    with temporary_server(tmp_path) as url:
        engine = create_engine(url)
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine, autoflush=False)
        with session.begin() as db:
            controls.ensure_system_roles(db)
            db.add(Institution(name="Test University"))
        with session() as db:
            institution_id = db.scalar(select(Institution.id))

        def run(n: int) -> bool:
            try:
                with session.begin() as db:
                    controls.recover_admin(db, institution_id, f"owner{n}@example.org", PASSWORD)
                return True
            except AppError as exc:
                return exc.code != "ADMIN_EXISTS"

        with ThreadPoolExecutor(4) as pool:
            assert sorted(pool.map(run, range(4))) == [False, False, False, True]
        with session() as db:
            assert len(controls.administrators(db, institution_id)) == 1
        engine.dispose()
