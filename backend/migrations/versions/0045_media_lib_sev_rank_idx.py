"""v1.11 — composite (library_id, severity_rank) index on media_files.

The Files page's dominant query is
``SELECT … FROM media_files WHERE library_id = :id ORDER BY
severity_rank DESC, path``. The schema already has indexes on
``(library_id, category)`` and ``(library_id, severity)`` — both
useful for their respective filters — but no index that lines up
with the ``severity_rank`` numeric sort that drives the table's
default order. Postgres consequently can't use an index for the
order-by; it heap-scans the library's partition and sorts the
matching rows in memory.

This migration adds the missing index. The Files page hits the
underlying query on every page load + every column-filter
change, so the win compounds as a library scales past ~100k rows.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "0045_media_lib_sev_rank_idx"
down_revision: str | None = "0044_drop_drain_vt_sched"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_media_files_library_severity_rank",
        "media_files",
        ["library_id", "severity_rank"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_media_files_library_severity_rank",
        table_name="media_files",
    )
