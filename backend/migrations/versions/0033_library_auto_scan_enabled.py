"""v1.10 — add ``auto_scan_enabled`` to ``libraries``.

The Files-page scan-noise audit found that operator-created
``Schedule`` rows fire via the per-minute cron tick with no
library-level kill switch. Adding an explicit
``auto_scan_enabled`` boolean per library closes that gap: the
schedule executor will refuse to scan a library unless the flag
is on, and webhook-triggered partial scans honour the same gate.

Defaults to ``False`` for every existing row + every new row. The
operator flips it per library they want auto-scanned. Manual
``POST /scans/libraries/{id}`` requests bypass the flag so on-
demand scanning is always available.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0033_library_auto_scan_enabled"
down_revision: str | None = "0032_hk_update_applies_col"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "libraries",
        sa.Column(
            "auto_scan_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("libraries", "auto_scan_enabled")
