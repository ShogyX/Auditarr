"""v1.10 — ``integration_file_sync_cursors`` for tick-based *arr file polling.

Sonarr / Radarr (and future *arr-shaped sources) expose ``/api/v3/history``
endpoints that record every grab / import / delete / rename event with a
monotonically-increasing ``id``. This migration adds a per-integration
cursor row so the scheduled poller can ask "what changed since I last
looked?" without re-scanning the full history every tick.

Schema:

* ``integration_id`` — FK to ``integrations.id``, unique. One cursor per
  integration; no duplicates.
* ``last_history_id`` — high-water-mark of the upstream's ``history.id``
  the poller has applied. ``NULL`` means "never polled yet" and the next
  tick records the current head without applying any events (so a new
  cursor doesn't replay months of history on first run).
* ``last_synced_at`` — when the most recent successful tick ran.
* ``last_status`` — short enum: ``"idle"`` (never polled),
  ``"ok"`` (last tick succeeded), ``"error"`` (last tick failed).
* ``last_error`` — error detail when ``last_status="error"``.
* ``events_imported`` / ``events_deleted`` — counters for the most recent
  tick so the operator can see "the last poll picked up 3 new files".
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0037_file_sync_cursors"
down_revision: str | None = "0036_tag_definitions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_file_sync_cursors",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "integration_id",
            sa.String(length=36),
            sa.ForeignKey("integrations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("last_history_id", sa.BigInteger(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'idle'"),
        ),
        sa.Column("last_error", sa.String(length=512), nullable=True),
        sa.Column(
            "events_imported",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "events_deleted",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "integration_id",
            name="uq_integration_file_sync_cursors_integration",
        ),
    )


def downgrade() -> None:
    op.drop_table("integration_file_sync_cursors")
