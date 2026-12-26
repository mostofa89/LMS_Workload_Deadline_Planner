"""Alerts, support given to students, risk scores and reports (features 18, 22, 23 and 29)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, Timestamps, UUIDPk


class EscalationAlert(UUIDPk, Timestamps, Base):
    """A rule-based alert about a student. Supports human review only."""

    __tablename__ = "escalation_alerts"
    __table_args__ = (Index("ix_alerts_student", "student_id", "created_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rule_key: Mapped[str] = mapped_column(String(40))  # missed | repeated_missed | at_risk
    level: Mapped[str] = mapped_column(String(12))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    recipient_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    run_key: Mapped[str] = mapped_column(String(160), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | acknowledged


class AdvisorIntervention(UUIDPk, Timestamps, Base):
    __tablename__ = "advisor_interventions"
    __table_args__ = (Index("ix_interventions_student_created", "student_id", "created_at"),)
    advisor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(String(300))
    notes: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(String(12), default="pending")
    follow_up_on: Mapped[date | None] = mapped_column(Date)
    # The risk level shown to the advisor when they acted (for later review).
    risk_level_at_time: Mapped[str | None] = mapped_column(String(10))


class StudentRiskScore(UUIDPk, Timestamps, Base):
    __tablename__ = "student_risk_scores"
    __table_args__ = (Index("ix_student_risk_scores_student_computed", "student_id", "computed_at"),)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    institution_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institutions.id", ondelete="CASCADE"))
    level: Mapped[str] = mapped_column(String(8))  # low | medium | high
    probability_high: Mapped[float | None] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(14))
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportExport(UUIDPk, Timestamps, Base):
    __tablename__ = "report_exports"
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    file_format: Mapped[str] = mapped_column(String(5))  # xlsx | pdf
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued|ready|failed
    row_count: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String(300))
    error: Mapped[str | None] = mapped_column(String(300))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
