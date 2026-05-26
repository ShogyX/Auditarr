"""Audit log record.

Spec §4.1 requires audit logging for authentication, rule changes, automation
changes, plugin changes, update actions, integration failures, notification
failures, and severity modifications. This is the persistence layer; the
:class:`AuditService` (Stage 2) writes to it.
"""

from __future__ import annotations

import datetime as _dt

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.storage.base import Base


class AuditLogEntry(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_actor_action", "actor_id", "action"),
        Index("ix_audit_log_occurred_at", "occurred_at"),
        # v1.11 — composite index for the audit viewer's
        # most-common predicate combination:
        # ``WHERE actor_id = ? AND occurred_at >= ?
        #  AND occurred_at <= ? ORDER BY id DESC``. The two
        # single-column indexes above each cover their own
        # predicate; without the composite the planner picks
        # one (usually the actor index) and applies the date
        # range as a row-by-row filter. On installs with heavy
        # audit traffic — operator-triggered scans, rule
        # evaluations, integration syncs — that filter scan
        # can dominate the viewer's load time. Compound
        # ordering ``(actor_id, occurred_at DESC)`` matches the
        # filter + sort directly.
        Index(
            "ix_audit_log_actor_occurred",
            "actor_id",
            "occurred_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    occurred_at: Mapped[_dt.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: _dt.datetime.now(_dt.UTC),
        nullable=False,
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    actor_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)
