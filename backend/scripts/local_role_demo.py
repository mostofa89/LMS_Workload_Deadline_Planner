"""Run from backend with python -m scripts.local_role_demo. Never point this at a live service."""
import getpass
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path


def main():
    if os.getenv("RENDER") or os.getenv("ENV", "").lower() == "production" or not sys.stdin.isatty():
        raise SystemExit("Use an interactive local development terminal.")
    if any(p.exists() for p in (Path(".env"), Path("../.env"))):
        raise SystemExit("Use a clean checkout without .env files.")
    with tempfile.TemporaryDirectory(prefix="dx-sample-") as folder:
        database = Path(folder) / "sample.db"
        os.environ.update(
            ENV="development", DEMO_MODE="true", DATABASE_URL=f"sqlite:///{database}",
            JWT_SECRET=secrets.token_urlsafe(48), TOKEN_PEPPER=secrets.token_urlsafe(48),
            ENCRYPTION_KEY=secrets.token_urlsafe(48), SMTP_HOST="", RESEND_API_KEY="", BREVO_API_KEY="",
            GOOGLE_CLIENT_ID="", APPLE_CLIENT_ID="", CHAT_PROVIDER="none",
            COOKIE_SECURE="false", COOKIE_DOMAIN="", PUBLIC_APP_URL="http://localhost:3000",
            API_PUBLIC_URL="http://127.0.0.1:8080", UPLOAD_DIR=folder, MODEL_DIR=folder,
            REQUIRE_EMAIL_VERIFICATION="true",
        )
        from sqlalchemy import select
        from app import models as m
        from app.config import settings
        from app.controllers import controls, security
        from app.database import Base, SessionLocal, engine
        from app.deploy import _initial_invitations
        from scripts.seed_demo import seed
        import uvicorn
        if not settings.demo_allowed or engine.dialect.name != "sqlite" or engine.url.database != str(database):
            raise SystemExit("Demo isolation check failed.")
        if settings.smtp_host or settings.brevo_api_key.get_secret_value() or settings.resend_api_key.get_secret_value():
            raise SystemExit("External mail must be disabled.")
        raw = getpass.getpass("Paste single-line demo role JSON (hidden), or Enter to generate temporary keys: ")
        if raw:
            try:
                if set(json.loads(raw)) != set(security.SIGNUP_KEY_ROLES):
                    raise ValueError
            except (ValueError, TypeError):
                raise SystemExit("Expected all eleven signup roles.") from None
        else:
            raw = json.dumps({r: security.role_prefix(r) + "-" + security.human_code(6)
                              for r in security.SIGNUP_KEY_ROLES})
        Base.metadata.create_all(engine)
        with SessionLocal.begin() as db:
            controls.ensure_system_roles(db)
            seed(db, secrets.token_urlsafe(24))
            home = db.scalar(select(m.Institution).where(m.Institution.domain == controls.SAMPLE_DOMAIN))
            home.settings = {**(home.settings or {}), "signup.student_key_required": True}
            _initial_invitations(db, home.id, raw)
            for role in controls.demo_roles():
                if not db.scalar(select(m.User.id).where(m.User.institution_id == home.id,
                                                        m.User.email == f"{role}1@example.com")):
                    raise SystemExit(f"Missing sample account for {role}")
            print("Student signup institution:", home.name)
        print("Use fictitious addresses only. Confirmation codes appear locally. Stop to discard data.")
        uvicorn.run("app.main:app", host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
