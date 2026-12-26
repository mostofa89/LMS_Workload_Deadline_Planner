"""A person's own Google or Outlook calendar, and what was sent there (feature 24)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, Timestamps, UUIDPk


class CalendarConnection(UUIDPk, Timestamps, Base):
    __tablename__ = "calendar_connections"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))  # google | microsoft (adapters)
    simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(String(2000))  # simulated adapter only
    # Live providers: only the long-lived refresh token is stored (encrypted); access tokens are
    # fetched per sync and never persisted.
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text)
    # The dedicated calendar this app created in the user's account (events only ever go there).
    external_calendar_id: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), default="active")  # active|revoked|error
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))


class CalendarSyncRecord(UUIDPk, Timestamps, Base):
    """One row per (connection, source item): prevents duplicate events."""

    __tablename__ = "calendar_sync_records"
    __table_args__ = (UniqueConstraint("connection_id", "source_type", "source_id"),)
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("calendar_connections.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(20))  # assessment | study_block | card
    source_id: Mapped[uuid.UUID] = mapped_column()
    external_event_id: Mapped[str] = mapped_column(String(200))
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="synced")  # synced | canceled
