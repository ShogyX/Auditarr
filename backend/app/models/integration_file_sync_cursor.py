"""Per-integration cursor for tick-based *arr file polling.

Backs the v1.10 file-sync feature that lets Sonarr / Radarr
integrations pick up new / upgraded / deleted files without the
operator configuring webhooks. The cursor records the high-water-
mark ``history.id`` the poller has applied; subsequent ticks
fetch only newer events.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.storage.base import Base, TimestampMixin


class IntegrationFileSyncCursor(Base, TimestampMixin):
    __tablename__ = "integration_file_sync_cursors"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    integration_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("integrations.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    last_history_id: Mapped[int | None] = mapped_column(
        BigInteger(), nullable=True
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="idle"
    )
    last_error: Mapped[str | None] = mapped_column(String(512), nullable=True)
    events_imported: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=0
    )
    events_deleted: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=0
    )
