"""v1.11 — widen audio_channel_layout + normalize scanner-set severities.

Two unrelated fixes that both surfaced in the same scan-failure
investigation:

1. ``media_files.audio_channel_layout`` was ``String(32)``.
   ffprobe emits verbose channel-layout strings on some 7.1.2
   Atmos sources (``"8 channels (FL+FR+FC+LFE+SL+SR+TFL+TFR)"`` =
   39 chars) that overflow the limit and abort the scanner's
   whole-batch INSERT with ``StringDataRightTruncationError``.
   Widening to 128 covers every layout ffprobe is known to emit.

2. The scanner's extension-rule dispositions stamped
   non-canonical severity ranks onto ``media_files``:
     * ``stats_only`` → severity='info', rank=1
     * ``accepted``   → severity='ok',   rank=0
     * ``malicious``  → severity='crit', rank=5
   Operators were seeing 17k+ subtitle files flagged ``info`` on
   the Files page with no rule attached — exactly the noise the
   rule engine is supposed to gate. The companion scanner change
   stops doing this; this migration normalizes existing rows to
   canonical ranks so the dashboard counts + sidebar badges
   recover without waiting for a full re-scan.

Reset rules:
  * Any file where ``severity='info' AND rank IN (1,)`` AND no
    enabled ``rule_evaluations`` row exists → reset to
    ``severity='ok', rank=10`` (the model default).
  * Any file where ``severity='ok' AND rank=0`` → bump rank to 10
    so the canonical scale is preserved.
  * Any file where ``severity='crit' AND rank=5`` → bump rank to
    100 so dashboard's ``severity_rank >= 40`` issues-open
    threshold actually surfaces malicious files (rank=5 was below
    the ``ok=10`` floor).

The down-migration is a no-op for the data changes — restoring
the previous non-canonical ranks would silently break the
dashboard counters again.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0049_audio_layout_and_severity_normalize"
down_revision: str | None = "0048_seed_eval_all_sched"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── 1. widen audio_channel_layout ──────────────────────────
    # SQLite doesn't support ``ALTER COLUMN`` directly; use
    # ``batch_alter_table`` which alembic rewrites as a
    # create-new-table + copy on that dialect. Postgres alters
    # in place.
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("media_files") as batch:
            batch.alter_column(
                "audio_channel_layout",
                existing_type=sa.String(length=32),
                type_=sa.String(length=128),
                existing_nullable=True,
            )
    else:
        op.alter_column(
            "media_files",
            "audio_channel_layout",
            existing_type=sa.String(length=32),
            type_=sa.String(length=128),
            existing_nullable=True,
        )

    # ── 2. normalize non-canonical severity ranks ──────────────
    # Reset stats_only-induced ``info`` rank=1 rows back to the
    # model default UNLESS a rule actually fired for that file.
    op.execute(
        sa.text(
            """
            UPDATE media_files
               SET severity = 'ok', severity_rank = 10
             WHERE severity = 'info'
               AND severity_rank = 1
               AND id NOT IN (
                   SELECT DISTINCT media_file_id
                     FROM rule_evaluations
               )
            """
        )
    )

    # Bump accepted-induced rank=0 → 10 (canonical ok).
    op.execute(
        sa.text(
            """
            UPDATE media_files
               SET severity_rank = 10
             WHERE severity = 'ok'
               AND severity_rank = 0
            """
        )
    )

    # Bump malicious-induced rank=5 → 100 (canonical crit) so the
    # dashboard's issues-open count actually surfaces these.
    op.execute(
        sa.text(
            """
            UPDATE media_files
               SET severity_rank = 100
             WHERE severity = 'crit'
               AND severity_rank = 5
            """
        )
    )


def downgrade() -> None:
    # Narrowing audio_channel_layout would now truncate the same
    # rows that motivated the widen; the column shrinks back but
    # the operator must accept truncation of any 33+ char row.
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("media_files") as batch:
            batch.alter_column(
                "audio_channel_layout",
                existing_type=sa.String(length=128),
                type_=sa.String(length=32),
                existing_nullable=True,
            )
    else:
        op.alter_column(
            "media_files",
            "audio_channel_layout",
            existing_type=sa.String(length=128),
            type_=sa.String(length=32),
            existing_nullable=True,
        )
    # The severity-rank rewrites are not reversed — restoring the
    # prior non-canonical ranks would silently break the
    # dashboard counters again. See module docstring.
