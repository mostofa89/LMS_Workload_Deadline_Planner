"""Application settings, read from the environment and `.env`."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PUBLISHED_JWT_SECRET = "insecure-dev-secret-key-for-jwt-signing-minimum-32-bytes!!"  # an old default: never use it


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Absolute paths so settings load the same whether you start from the repo root or backend/.
        env_file=(_REPO_ROOT / ".env", _REPO_ROOT / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,  # a start-up error must not print the other settings
    )

    env: str = "development"  # development | test | production
    app_name: str = "Deadline X"
    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5433/lms_workload_planner"
    public_app_url: str = "http://localhost:3000"  # the web app (Next.js dev server)
    api_public_url: str = "http://localhost:8080"  # this API, as the browser reaches it (Apple posts back here)

    #---email settings
    apps_script_url: str = ""
    apps_script_secret: SecretStr = SecretStr("")
    brevo_api_key: SecretStr = SecretStr("")
    resend_api_key: SecretStr = SecretStr("")
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    email_from: str = "noreply@example.com"
    # ---- secrets: no defaults, only from the environment or .env
    jwt_secret: SecretStr
    jwt_audience: str = "lms-workload-planner"
    jwt_issuer: str = "lms-api"
    encryption_key: SecretStr
    token_pepper: SecretStr = SecretStr("token-pepper-default-secret-string")

    # ---- passwords and sessions
    password_min_length: int = 8
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cookie_secure: bool = False
    cookie_domain: str | None = None

    # ---- sign-in throttling: the first `login_free_attempts` failures are free, then each failure
    # doubles the wait (capped at `login_max_delay_seconds`); `login_lockout_threshold` failures
    # within `login_lockout_minutes` lock the account key for that long.
    login_free_attempts: int = 3
    login_max_delay_seconds: int = 30
    login_lockout_threshold: int = 10
    login_lockout_minutes: int = 15

    # ---- two-step verification. The spec allows 2FA to be mandatory for staff roles; per the
    # project's policy it is required for every staff role except registrar and TA. Values are
    # ROLE KEYS (see SYSTEM_ROLES in app/controllers/security.py) — display names like
    # "support / help desk" or "department head" would never match and silently disable 2FA.
    mfa_token_minutes: int = 5
    mfa_email_otp_enabled: bool = True
    mfa_required_roles: list[str] = [
        "admin",
        "superadmin",
        "instructor",
        "support",
        "advisor",
        "department_head",
        "coordinator",
        "exam_controller",
    ]
    # Users with one of these roles sign in with the first factor only, even if they have set up an
    # authenticator app. Superadmins are never exempt. Set to [] to ask administrators again.
    mfa_exempt_roles: list[str] = ["admin"]

    # Sign in without a password: as a sample person of scripts/seed_demo.py, or with the simulated Google / Apple
    # provider. Works only in development and test (see `demo_allowed`).
    demo_mode: bool = False

    # ---- email verification and password reset
    require_email_verification: bool = True
    email_verification_hours: int = 48
    password_reset_minutes: int = 30

    # ---- sign in with Google / Apple (OpenID Connect). A provider is offered only when its
    # credentials are set. Register these redirect URIs with the provider:
    #   Google: {public_app_url}/sso/callback/google
    #   Apple:  {api_public_url}/api/v1/auth/sso/apple/return
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    apple_client_id: str = ""  # the Services ID
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_private_key: SecretStr = SecretStr("")  # contents of the .p8 key file
    sso_signup_minutes: int = 20

    # Files that people upload; served only through the API, never directly.
    upload_dir: str = str(_REPO_ROOT / ".uploads")
    max_upload_mb: int = 10

    # Bigger requests are refused before they are read. Leaves room for a file of `max_upload_mb` and its form.
    max_request_mb: int = 12
    # Requests a minute for each signed-in session, or for each address when signed out. 0 turns the limit off.
    api_requests_per_minute: int = 600

    # Trained prediction models (feature 32). Each file is checked against its SHA-256 before it is loaded.
    model_dir: str = str(_REPO_ROOT / ".models")
    # Questions about a prediction: a model on this computer ("ollama serve"), or "none" for the built-in answers.
    chat_provider: Literal["ollama", "none"] = "ollama"
    chat_ollama_url: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:3b"
    chat_timeout_seconds: float = 60.0
    chat_per_minute: int = 20

    @field_validator("jwt_secret", "encryption_key")
    @classmethod
    def require_own_secret(cls, value: SecretStr, info: ValidationInfo) -> SecretStr:
        """The app doesn't start with a missing, short or published secret."""
        secret = value.get_secret_value()
        if len(secret) < 32 or secret == _PUBLISHED_JWT_SECRET:
            raise ValueError(f"Set {str(info.field_name).upper()} in .env to your own random value of at least "
                             "32 characters (see .env.example), then open a new terminal: an open one can keep the old "
                             "value.")
        return value

    @field_validator("DATABASE_URL", mode="after")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Accept friendly spellings and make sure the right driver is used.

        - `file:/path/to.db` (or `file:///path`) -> a SQLite file database, e.g. the
          project's `db/custom.db`;
        - `postgresql://` / `postgres://` -> the psycopg3 driver.
        """
        if value.startswith("file:"):
            rest = value[len("file:"):]
            slashes = len(rest) - len(rest.lstrip("/"))
            if slashes == 2 and rest.strip():
                path = str(_REPO_ROOT / rest.lstrip("/"))      # file://rel/path -> repo root
            elif rest.strip():
                path = "/" + rest.lstrip("/")                  # file:/abs or file:///abs
            else:
                path = str(_REPO_ROOT / "db" / "custom.db")    # bare `file:` -> default
            return f"sqlite:///{path}"
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+psycopg://", 1)
        return value

    @property
    def demo_allowed(self) -> bool:
        """Whether people may sign in without a password. Never in production, or with an `ENV` that isn't known."""
        return self.demo_mode and self.env in ("development", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings: Settings = get_settings()