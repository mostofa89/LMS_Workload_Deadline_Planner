"""Settings from the environment (pydantic-settings). Production refuses unsafe values."""

from __future__ import annotations

import secrets
import warnings
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Application settings.
#
# All secrets come from the environment (see .env.example). Nothing secret is
# committed. Production refuses to boot with placeholder or weak secrets.

PLACEHOLDER_MARKERS = ("change-me", "placeholder", "example", "xxxxx")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LMS_", env_file=".env", extra="ignore")

    env: Literal["development", "test", "production"] = "development"
    app_name: str = "LMS Workload & Deadline Planner"
    public_app_url: str = "http://localhost:3000"

    database_url: str = "postgresql+psycopg://lms:lms@localhost:5432/lms"
    redis_url: str = "redis://localhost:6379/0"
    # Connection budget: (API processes x (pool + overflow)) + workers must stay
    # below PostgreSQL max_connections (or put PgBouncer in front).
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)

    jwt_secret: SecretStr | None = None
    jwt_issuer: str = "lms-planner"
    jwt_audience: str = "lms-planner-web"
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_days: int = Field(default=7, ge=1, le=30)
    mfa_token_minutes: int = Field(default=5, ge=1, le=15)
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt TOTP secrets and
    # third-party OAuth tokens at rest.
    encryption_key: SecretStr | None = None
    # Pepper for HMAC hashing of refresh tokens, reset tokens, recovery codes.
    token_pepper: SecretStr | None = None

    allowed_origins: list[str] = ["http://localhost:5173"]
    cookie_secure: bool = True
    cookie_domain: str | None = None

    # 2FA is optional for every user by default (spec: "Optional 2FA").
    # Deployments can make it mandatory per role, e.g. ["admin"].
    mfa_required_roles: list[str] = []
    mfa_email_otp_enabled: bool = True
    mfa_sms_otp_enabled: bool = False

    login_free_attempts: int = 3
    login_lockout_threshold: int = 10
    login_lockout_minutes: int = 15
    login_max_delay_seconds: int = 60
    password_reset_minutes: int = 30
    email_verification_hours: int = Field(default=48, ge=1, le=168)
    # Accounts must confirm their email before password sign-in.
    require_email_verification: bool = True
    password_min_length: int = 12

    email_provider: Literal["simulated", "smtp"] = "simulated"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str = "no-reply@example.edu"
    sms_provider: Literal["simulated"] = "simulated"
    calendar_provider: Literal["simulated"] = "simulated"

    # Sign in with Google (OpenID Connect) and real Google Calendar sync. Both stay "not configured"
    # until a client ID and secret from Google Cloud Console are set. See docs/oauth-setup.md.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    # Sign in with Apple. Needs an Apple Developer account: Team ID, Services ID (the client id),
    # Key ID and the contents of the .p8 private key. Apple only redirects to HTTPS domains.
    apple_team_id: str | None = None
    apple_client_id: str | None = None
    apple_key_id: str | None = None
    apple_private_key: SecretStr | None = None

    ai_provider: Literal["none", "anthropic"] = "none"
    ai_api_key: SecretStr | None = None
    ai_model: str = "claude-sonnet-5-5"
    ai_timeout_seconds: float = 8.0

    # Per-role model chat (see app/controllers/model_chat.py). Answers come from an open-source model
    # served locally by Ollama; when Ollama isn't reachable the chat falls back to rule-based answers.
    chat_provider: Literal["ollama", "none"] = "ollama"
    chat_ollama_url: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:3b"
    chat_timeout_seconds: float = 60.0
    chat_per_minute: int = 20  # questions per user per minute

    upload_dir: str = "/var/lib/lms/uploads"
    # Versioned ML artifacts (joblib, SHA-256 verified on load).
    model_dir: str = "/var/lib/lms/models"
    report_dir: str = "/var/lib/lms/reports"
    # Run background tasks inline instead of on a Celery worker (always on in tests). Handy for a
    # single-process development setup; production uses workers.
    tasks_eager: bool = False
    max_upload_mb: int = 10
    max_request_mb: int = 12

    # Request-volume limits (see the RATELIMIT section of app/middleware.py), shared through Redis.
    rate_limit_enabled: bool = True
    rate_limit_api_per_minute: int = 600  # per access token, or per IP when anonymous
    rate_limit_ip_per_minute: int = 6000  # ceiling per IP across all tokens (campus NAT)
    rate_limit_auth_per_minute: int = 120  # state-changing /auth calls per IP (campus NAT tolerant)
    rate_limit_email_per_address: int = 3  # reset / verification / OTP emails per address per window
    rate_limit_email_per_ip: int = 30
    rate_limit_email_window_s: int = 900

    expose_metrics: bool = True
    log_level: str = "INFO"
    # One-click demo sign-in for the seeded demo personas (POST /auth/demo-token). Development and
    # test only: production refuses to start with it on.
    demo_mode: bool = False

    @model_validator(mode="after")
    def _local_dirs_in_development(self) -> Settings:
        """Outside production, the /var/lib/lms defaults (meant for the containers) fall back to the project's
        own .uploads/.models/.reports folders, so files written by one process are found by the others."""
        if self.env != "production":
            from pathlib import Path

            root = Path(__file__).resolve().parents[2]
            for field, folder in (("upload_dir", ".uploads"), ("model_dir", ".models"), ("report_dir", ".reports")):
                if getattr(self, field) == f"/var/lib/lms/{folder[1:]}":
                    setattr(self, field, str(root / folder))
        return self

    @model_validator(mode="after")
    def _check_secrets(self) -> Settings:
        def weak(v: SecretStr | None, min_len: int) -> bool:
            if v is None:
                return True
            raw = v.get_secret_value()
            return len(raw) < min_len or any(m in raw.lower() for m in PLACEHOLDER_MARKERS)

        if self.env == "production":
            problems = []
            if weak(self.jwt_secret, 32):
                problems.append("LMS_JWT_SECRET")
            if weak(self.encryption_key, 32):
                problems.append("LMS_ENCRYPTION_KEY")
            if weak(self.token_pepper, 32):
                problems.append("LMS_TOKEN_PEPPER")
            if not self.cookie_secure:
                problems.append("LMS_COOKIE_SECURE must be true")
            if any(o == "*" for o in self.allowed_origins):
                problems.append("LMS_ALLOWED_ORIGINS must not contain '*'")
            if self.demo_mode:
                problems.append("LMS_DEMO_MODE must be false")
            if problems:
                raise ValueError("Refusing to start in production; fix: " + ", ".join(problems))
        else:
            # Development/test only: ephemeral secrets so the app can boot.
            if self.jwt_secret is None:
                warnings.warn("LMS_JWT_SECRET not set; using an ephemeral dev secret", stacklevel=2)
                self.jwt_secret = SecretStr(secrets.token_urlsafe(48))
            if self.token_pepper is None:
                self.token_pepper = SecretStr(secrets.token_urlsafe(48))
            if self.encryption_key is None:
                from cryptography.fernet import Fernet

                self.encryption_key = SecretStr(Fernet.generate_key().decode())
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
