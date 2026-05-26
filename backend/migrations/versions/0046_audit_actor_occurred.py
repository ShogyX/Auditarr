"""v1.11 — composite (actor_id, occurred_at) index on audit_log.

The audit viewer's most-common filter combination is
``WHERE actor_id = ? AND occurred_at >= ? AND occurred_at <= ?``
ordered by ``id DESC``. The schema already has
``ix_audit_log_actor_action`` (actor_id + action) and
``ix_audit_log_occurred_at`` (single-column). For the date-range
+ actor predicate the planner picks the actor index and applies
the date filter as a row-by-row check; on installs with heavy
audit traffic the rejection rate dominates load time.

Adding ``(actor_id, occurred_at)`` lets the planner serve both
predicates from one index. The existing indexes stay because
they continue to cover the actor+action and pure date-range
queries respectively.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "0046_audit_actor_occurred"
down_revision: str | None = "0045_media_lib_sev_rank_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_audit_log_actor_occurred",
        "audit_log",
        ["actor_id", "occurred_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_audit_log_actor_occurred",
        table_name="audit_log",
    )
