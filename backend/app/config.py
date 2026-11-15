"""Application settings, read from LMS_* environment variables (and .env). Production refuses unsafe values."""

from __future__ import annotations

import secrets
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_MARKERS = ("change-me", "placeholder", "example", "xxxxx")
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LMS_", env_file=".env", extra="ignore")

    # --- Application ----------------------------------------------------------------------------
    env: Literal["development", "test", "production"] = "development"
    app_name: str = "WorkloadHub API"
    public_app_url: str = "http://localhost:3000"
    log_level: str = "INFO"
    expose_metrics: bool = True
    # One-click demo sign-in for seeded personas. Production refuses to start with it on.
    demo_mode: bool = False
    # Passkeys (WebAuthn). The relying-party ID defaults to the host of public_app_url; the accepted origins are
    # public_app_url plus allowed_origins. Changing the RP ID later makes existing passkeys unusable.
    webauthn_rp_id: str | None = None
    webauthn_rp_name: str = "WorkloadHub"

    # --- Database -------------------------------------------------------------------------------
    database_url: str = "postgresql+psycopg://lms:lms@localhost:5432/lms"
    # (API processes x (pool + overflow)) + worker must stay below PostgreSQL max_connections.
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)

    # --- Tokens and cryptography ----------------------------------------------------------------
    jwt_secret: SecretStr | None = None
    jwt_issuer: str = "lms-planner"
    jwt_audience: str = "lms-planner-web"
    access_token_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_days: int = Field(default=7, ge=1, le=30)
    mfa_token_minutes: int = Field(default=5, ge=1, le=15)
    # Fernet key: encrypts TOTP secrets and third-party OAuth tokens at rest.
    encryption_key: SecretStr | None = None
    # HMAC pepper for refresh tokens, reset tokens, recovery codes and codes sent by email.
    token_pepper: SecretStr | None = None

    # --- Browser security -----------------------------------------------------------------------
    allowed_origins: list[str] = ["http://localhost:3000"]
    cookie_secure: bool = True
    cookie_domain: str | None = None

    # --- Sign-in policy -------------------------------------------------------------------------
    mfa_required_roles: list[str] = []
    mfa_email_otp_enabled: bool = True
    mfa_sms_otp_enabled: bool = False
    login_free_attempts: int = 3
    login_lockout_threshold: int = 10
    login_lockout_minutes: int = 15
    login_max_delay_seconds: int = 60
    password_reset_minutes: int = 30
    password_min_length: int = 12
    require_email_verification: bool = True
    email_verification_hours: int = Field(default=48, ge=1, le=168)

    # --- Email ----------------------------------------------------------------------------------
    email_provider: Literal["simulated", "smtp"] = "simulated"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str = "no-reply@example.edu"

    # --- Single sign-on and calendar sync (see docs/oauth-setup.md) -----------------------------
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    apple_team_id: str | None = None
    apple_client_id: str | None = None
    apple_key_id: str | None = None
    apple_private_key: SecretStr | None = None

    # --- Per-role model chat (Ollama, open-source model) ----------------------------------------
    chat_provider: Literal["ollama", "none"] = "ollama"
    chat_ollama_url: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:3b"
    chat_timeout_seconds: float = 60.0
    chat_per_minute: int = 20

    # --- Files ----------------------------------------------------------------------------------
    upload_dir: str = "/var/lib/lms/uploads"
    model_dir: str = "/var/lib/lms/models"
    report_dir: str = "/var/lib/lms/reports"
    max_upload_mb: int = 10
    max_request_mb: int = 12

    # --- Request-volume limits (per API process) ------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_api_per_minute: int = 600
    rate_limit_auth_per_minute: int = 120
    rate_limit_email_per_address: int = 3
    rate_limit_email_per_ip: int = 30
    rate_limit_email_window_s: int = 900

    # --- Background worker ----------------------------------------------------------------------
    worker_tick_seconds: float = 15.0

    @field_validator("jwt_secret", "token_pepper", "encryption_key", mode="before")
    @classmethod
    def _blank_secret_is_unset(cls, value: object) -> object:
        """`LMS_JWT_SECRET=` (an empty line in a .env file) means "not set", never "use an empty key"."""
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _local_dirs_outside_production(self) -> Settings:
        """Outside production the container paths fall back to the project's .uploads/.models/.reports."""
        if self.env != "production":
            for field, folder in (("upload_dir", ".uploads"), ("model_dir", ".models"), ("report_dir", ".reports")):
                if getattr(self, field) == f"/var/lib/lms/{folder[1:]}":
                    setattr(self, field, str(PROJECT_ROOT / folder))
        return self

    @model_validator(mode="after")
    def _check_secrets(self) -> Settings:
        def weak(value: SecretStr | None) -> bool:
            if value is None:
                return True
            raw = value.get_secret_value()
            return len(raw) < 32 or any(m in raw.lower() for m in PLACEHOLDER_MARKERS)

        if self.env == "production":
            problems = [
                name
                for name, value in (
                    ("LMS_JWT_SECRET", self.jwt_secret),
                    ("LMS_ENCRYPTION_KEY", self.encryption_key),
                    ("LMS_TOKEN_PEPPER", self.token_pepper),
                )
                if weak(value)
            ]
            if not self.cookie_secure:
                problems.append("LMS_COOKIE_SECURE must be true")
            if "*" in self.allowed_origins:
                problems.append("LMS_ALLOWED_ORIGINS must not contain '*'")
            if self.demo_mode:
                problems.append("LMS_DEMO_MODE must be false")
            if problems:
                raise ValueError("Refusing to start in production; fix: " + ", ".join(problems))
            return self
        # Development and test only: ephemeral secrets so the app can boot.
        if self.jwt_secret is None:
            warnings.warn("LMS_JWT_SECRET not set; using an ephemeral development secret", stacklevel=2)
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
