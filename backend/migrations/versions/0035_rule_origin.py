"""v1.10 — ``origin`` column on ``rules`` for proactive-engine accounting.

Adds ``origin`` (String(32), NOT NULL, default ``'manual'``, indexed). Set
to ``'proactive_auto'`` by :class:`~app.services.proactive.auto_approval.
ProactiveAutoApprovalService` when it deploys a suggestion automatically,
``'proactive_manual'`` when the operator clicks Deploy on a proactive
suggestion in the dashboard, and stays ``'manual'`` for everything else
(including operator-authored rules and the builtin seed — builtin is
already discriminated via ``is_builtin=True``).

The auto-approval pipeline previously identified its own rules by
checking ``Rule.name LIKE 'Proactive:%'``, which broke any time the
operator manually deployed one of those suggestions (manual deploys
don't add the prefix). The dedicated column lets the cap check
distinguish ``proactive_auto`` rows from everything else without a
string-prefix heuristic.

Backfill: every existing row keeps the default ``'manual'``. Builtin
rules retain ``is_builtin=True`` and pick up ``origin='manual'`` —
that's fine; the auto-approval cap counts only ``proactive_auto``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0035_rule_origin"
down_revision: str | None = "0034_operator_context"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "rules",
        sa.Column(
            "origin",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'manual'"),
        ),
    )
    op.create_index("ix_rules_origin", "rules", ["origin"])


def downgrade() -> None:
    op.drop_index("ix_rules_origin", table_name="rules")
    op.drop_column("rules", "origin")
