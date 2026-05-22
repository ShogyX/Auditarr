"""v1.10 — operator-context table for the proactive suggestion engine.

Adds ``operator_context``: one row per Auditarr install (id =
``"default"``) carrying the operator-supplied server specs, the
auto-approval policy, the AI prompt customization, and the auto-
derived ``known_clients`` snapshot the engine reads.

Seeded with the default singleton row on upgrade so the proactive
engine + the AI suggestion service can always read a row without
guarding against NULL on first run.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0034_operator_context"
down_revision: str | None = "0033_library_auto_scan_enabled"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "operator_context",
        sa.Column("id", sa.String(length=36), primary_key=True),
        # Server specs (all nullable — operator-supplied)
        sa.Column("max_upload_mbps", sa.Integer(), nullable=True),
        sa.Column("transcoder_hw", sa.String(length=32), nullable=True),
        sa.Column(
            "transcoder_hw_model", sa.String(length=64), nullable=True
        ),
        sa.Column("concurrent_users_avg", sa.Integer(), nullable=True),
        # Auto-approval policy
        sa.Column(
            "auto_approve_suggestions",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "auto_approve_routing_target",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'in_process'"),
        ),
        sa.Column(
            "auto_approve_max_concurrent_items",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("2"),
        ),
        # AI customization
        sa.Column("ai_system_prompt", sa.Text(), nullable=True),
        sa.Column("ai_extra_context", sa.Text(), nullable=True),
        # Auto-derived client snapshot
        sa.Column(
            "known_clients",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column(
            "last_analyzed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        # TimestampMixin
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
    )

    # Seed the singleton row so callers never have to guard
    # against NULL on first read. The repository's ``get`` is
    # the single point of truth for "the operator context";
    # seeding here makes that lookup work on a fresh install
    # without an extra "if not exists" check on the hot path.
    op.execute(
        "INSERT INTO operator_context (id) VALUES ('default')"
    )


def downgrade() -> None:
    op.drop_table("operator_context")
