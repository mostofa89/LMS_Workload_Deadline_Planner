"""Creates an administrator for an institution that has none. Run `python -m app.recover_admin` from backend/.

It asks for everything, so the password never appears in the command, the shell history or a log. It changes
nothing else, and refuses if the institution already has an administrator. docs/DEPLOYMENT.md has the steps."""
import re
import sys
import warnings
from getpass import GetPassWarning, getpass

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select

from app.controllers import controls
from app.controllers.security import AppError
from app.database import SessionLocal
from app.models import Institution


def main() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run this in a terminal, because it asks for a password.")
    warnings.simplefilter("error", GetPassWarning)  # stop instead of showing the password
    try:
        _recover()
    except (AppError, EmailNotValidError) as exc:
        raise SystemExit(f"Nothing was changed. {exc}") from None
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nNothing was changed.") from None
    except Exception as exc:  # a database error can show the values it was given
        raise SystemExit(f"Nothing was changed ({type(exc).__name__}). Check DATABASE_URL and that the database "
                         "has the newest tables.") from None


def _recover() -> None:
    with SessionLocal() as db:
        url = db.get_bind().engine.url
        print(f"Database: {url.database} on {url.host}\nInstitutions:")
        institutions = db.scalars(select(Institution).order_by(Institution.name)).all()
        for item in institutions:
            print(f"  {item.name}  (ID {item.id})")
        wanted = input("Type the name or ID of the institution: ").strip()
        found = [item for item in institutions if wanted in (item.name, str(item.id))]
        if len(found) != 1:
            raise SystemExit("Nothing was changed. Type exactly one name from the list, or its ID.")
        institution_id, name = found[0].id, found[0].name
        existing = controls.administrators(db, institution_id)
        if existing:
            people = ", ".join(re.sub(r"^(.{2}).*(@.*)$", r"\1•••\2", user.email) for user in existing)
            raise SystemExit(f"Nothing was changed. {name} already has an administrator: {people}")

    email = validate_email(input("Email of the new administrator: "), check_deliverability=False).normalized
    password = getpass("New password, at least 20 characters (not shown): ")
    if len(password) < 20 or len(set(password)) < 10:  # as in deploy.py: administrators have no second step
        raise SystemExit("Nothing was changed. Use at least 20 characters, 10 of them different.")
    if getpass("Repeat the password: ") != password:
        raise SystemExit("Nothing was changed. The passwords don't match.")
    with SessionLocal.begin() as db:  # all of it is saved, or nothing
        controls.recover_admin(db, institution_id, email, password)
    print(f"Done. {name} has an administrator. Sign in on the website with that email and password.")


if __name__ == "__main__":
    main()
