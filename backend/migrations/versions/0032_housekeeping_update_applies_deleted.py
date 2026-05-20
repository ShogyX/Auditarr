"""v1.9.x — add ``update_applies_deleted`` to ``housekeeping_runs``.

The housekeeping service now also trims terminal-state ``update_apply``
rows alongside the other audit tables (deliveries, checks, evaluations,
job runs). The history row needs an extra counter so the Settings page
"Last run — deleted N rows" surfaces apply-row trims too.

Column is NOT NULL with ``server_default="0"`` so existing rows backfill
to zero on upgrade — every pre-existing run trivially deleted zero apply
rows because the trim didn't exist yet.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0032_housekeeping_update_applies_deleted"
down_revision: str | None = "0031_updater_commit_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "housekeeping_runs",
        sa.Column(
            "update_applies_deleted",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    op.drop_column("housekeeping_runs", "update_applies_deleted")
