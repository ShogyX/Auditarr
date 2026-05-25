"""v1.11 — per-extension probe override on media_extension_rules.

The Libraries-page extension filter needs to let operators decide
which file types ``ffprobe`` actually inspects. The existing
``disposition`` column controls what to do with the file AFTER it's
classified (ignore / stats_only / malicious / accepted), but none of
those touch the probe step — that's gated entirely by the static
``classify().category == "media"`` check in ``classifier.py``.

This migration adds a nullable ``probe_override`` column:

* ``NULL``   — fall back to the static classifier (existing behaviour)
* ``"force"`` — always probe, even if classifier says non-media
* ``"skip"`` — never probe, even if classifier says media (counted
                + logged on the scan run; ``MediaFile`` row still
                created so the file is visible in the index)

The column is plain ``String(8)`` rather than an enum so adding a
fifth override later is a code change in one place.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0041_extension_probe_override"
down_revision: str | None = "0040_scanner_full_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "media_extension_rules",
        sa.Column("probe_override", sa.String(length=8), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("media_extension_rules", "probe_override")
