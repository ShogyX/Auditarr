"""v1.11 — FK constraint on ``playback_events.reconciled_with_session_id``.

The column existed since Stage 16 (v1.9 OP-10) as a plain
``String(36)`` reference to ``playback_sessions.id``. Deleting a
session left dangling references in ``playback_events`` — silently
breaking the analyzer's reconciliation-target lookup (the playback
drawer's "look up the session this event reconciled into" path
would 404 on click-through).

This migration:
  1. Nulls out any orphaned references so the new constraint can
     be applied without a violation.
  2. Adds a ``FOREIGN KEY`` with ``ON DELETE SET NULL`` so future
     session deletes preserve the event row (per caveat 4) while
     removing the broken reference.

Reversible: the down-migration drops the FK and leaves the column
as a bare ``VARCHAR``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0047_playback_event_recon_fk"
down_revision: str | None = "0046_audit_actor_occurred"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Null out orphans so the FK can be added without violation.
    op.execute(
        sa.text(
            "UPDATE playback_events "
            "SET reconciled_with_session_id = NULL "
            "WHERE reconciled_with_session_id IS NOT NULL "
            "AND reconciled_with_session_id NOT IN "
            "(SELECT id FROM playback_sessions)"
        )
    )

    # 2. Add the FK. Use ``batch_alter_table`` so the operation
    #    works on SQLite (which requires a table copy to add a
    #    FK after the fact). Postgres applies it in-place.
    is_sqlite = bind.dialect.name == "sqlite"
    if is_sqlite:
        with op.batch_alter_table("playback_events") as batch:
            batch.create_foreign_key(
                "fk_playback_events_recon_session",
                "playback_sessions",
                ["reconciled_with_session_id"],
                ["id"],
                ondelete="SET NULL",
            )
    else:
        op.create_foreign_key(
            "fk_playback_events_recon_session",
            "playback_events",
            "playback_sessions",
            ["reconciled_with_session_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if is_sqlite:
        with op.batch_alter_table("playback_events") as batch:
            batch.drop_constraint(
                "fk_playback_events_recon_session", type_="foreignkey"
            )
    else:
        op.drop_constraint(
            "fk_playback_events_recon_session",
            "playback_events",
            type_="foreignkey",
        )
