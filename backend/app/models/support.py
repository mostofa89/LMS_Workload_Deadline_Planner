"""Support tickets, and the runs of the background jobs (features 25 and 28)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, Timestamps, UUIDPk


class JobRun(UUIDPk, Base):
    """(job_name, run_key) is unique: a job for a given period runs once even
    if the scheduler fires twice or a worker retries after a crash."""

    __tablename__ = "job_runs"
    __table_args__ = (UniqueConstraint("job_name", "run_key"),)
    job_name: Mapped[str] = mapped_column(String(60))
    run_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), default="running")  # running|succeeded|failed
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(String(300))


class SupportTicket(UUIDPk, Timestamps, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        Index("ix_support_tickets_inst_status", "institution_id", "status", "created_at"),
        Index("ix_support_tickets_requester", "requester_id"),
    )
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"))
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    category: Mapped[str] = mapped_column(String(20), default="other")
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    status: Mapped[str] = mapped_column(String(12), default="open")
    subject: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    # Optional links for extension disputes (the dispute itself stays on the extension).
    extension_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("extension_requests.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(default=1)

    events: Mapped[list[TicketEvent]] = relationship(
        cascade="all, delete-orphan", order_by="TicketEvent.created_at", lazy="selectin"
    )


class TicketEvent(UUIDPk, Timestamps, Base):
    """kind: created | comment | status | assigned | priority. `internal`
    comments are visible to support staff only, never to the requester."""

    __tablename__ = "ticket_events"
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(12))
    body: Mapped[str] = mapped_column(Text, default="")
    from_value: Mapped[str | None] = mapped_column(String(40))
    to_value: Mapped[str | None] = mapped_column(String(40))
    internal: Mapped[bool] = mapped_column(default=False)
