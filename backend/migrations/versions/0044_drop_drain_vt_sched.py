"""v1.11 — remove orphan ``drain_vt_queue`` Automation schedules.

The VT queue drain is no longer Automation-managed. PR #106 added a
``drain_vt_queue_tick`` cron that runs every minute regardless of
whether an Automation row exists, and PR #107 (this PR) moves the
batch cap into the VirusTotal integration's ``lookups_per_minute``
config option. The job is no longer registered with the
:class:`JobCatalogue`, so any existing ``schedules.job_kind =
'drain_vt_queue'`` row would fail every tick with a
``catalogue.require`` exception — noisy and unactionable.

This migration deletes those rows. No-op when no such schedule
exists (typical on fresh installs).

Reversible: the down-migration is a no-op because we'd need to
reconstruct the operator's prior config to recreate the schedule
— better to ask the operator to set ``lookups_per_minute`` on the
VT integration if they downgrade.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0044_drop_drain_vt_sched"
down_revision: str | None = "0043_extension_category_override"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("DELETE FROM schedules WHERE job_kind = 'drain_vt_queue'")
    )


def downgrade() -> None:
    # See module docstring — restoring the operator's prior schedule
    # would require remembering their cron + args, which the deletion
    # doesn't preserve. The downgrade is intentionally a no-op.
    pass
