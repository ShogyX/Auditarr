"""v1.10 sweep — ``tag_definitions`` registry table.

The tag catalog previously surfaced only names that already had a row in
``media_tags`` — i.e. names already applied to a real file. That made it
impossible for an operator to *register* a new tag from the Settings →
Tags page or from the rule builder without first running a rule that
applied it.

This migration adds a thin ``tag_definitions`` registry table:

* one row per known tag name (case-preserving, unique)
* ``source`` column mirrors ``media_tags.source`` so the existing
  delete-by-source workflow keeps working
* ``description`` is free-text shown in the management table

The ``GET /tags`` endpoint unions ``media_tags.name`` with
``tag_definitions.name``; ``POST /tags`` inserts here. The registry
entries are independent from ``media_tags`` rows — removing a
definition does not unlink it from files, and vice versa.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0036_tag_definitions"
down_revision: str | None = "0035_rule_origin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tag_definitions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "source",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'manual'"),
        ),
        sa.Column("description", sa.String(length=255), nullable=True),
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
        sa.UniqueConstraint("name", name="uq_tag_definitions_name"),
    )
    op.create_index(
        "ix_tag_definitions_name", "tag_definitions", ["name"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_tag_definitions_name", table_name="tag_definitions")
    op.drop_table("tag_definitions")
