"""v1.10 — ``rules.client_scope`` for Plex / Jellyfin rule splitting.

The new catalog imported from the rules-spreadsheet has rules where the
Plex severity and the Jellyfin severity disagree (``audio.opus`` is a
possible transcode on Plex but direct-plays on Jellyfin; ``subtitle.ass``
always transcodes on Plex but Possible on Jellyfin; etc.). The cleanest
way to express that in the existing rule schema is to ship two builtin
rows — one per client — and tag each row with the client it applies to,
then filter at evaluation time using the operator's
``rules.client_target`` runtime setting.

Schema:

* ``client_scope`` — nullable ``String(16)``, one of ``"plex"`` |
  ``"jellyfin"`` |  ``"both"`` | ``NULL``. ``NULL`` and ``"both"`` are
  treated as universal (always evaluated regardless of the operator's
  setting). The rule engine filters out rows whose scope contradicts
  the current ``client_target``.
* Default value ``NULL`` so the column is purely additive — every
  existing operator-authored rule keeps firing.

Indexed because the rules engine queries enabled rules on every scan
+ per-file evaluation; with a few hundred rows the index cost is
trivial and saves a sequential scan when the filter is active.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0038_rule_client_scope"
down_revision: str | None = "0037_file_sync_cursors"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "rules",
        sa.Column("client_scope", sa.String(length=16), nullable=True),
    )
    op.create_index(
        "ix_rules_client_scope", "rules", ["client_scope"]
    )


def downgrade() -> None:
    op.drop_index("ix_rules_client_scope", table_name="rules")
    op.drop_column("rules", "client_scope")
