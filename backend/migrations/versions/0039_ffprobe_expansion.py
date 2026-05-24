"""v1.10 sweep — extra ffprobe-derived columns on ``media_files``.

The operator-supplied rule catalog (163 rules) references ffprobe fields
the v1.9 schema didn't capture: stream profile / level / bit-depth,
pix_fmt + derived chroma, color metadata, field order, frame-rate mode,
sample / display aspect ratios, HDR / DV side-data flags, and a handful
of audio + track-count summaries. Adding these as real columns means
rules can match against them with the standard ``{field, op, value}``
DSL — no JSON-path predicates against ``probe``.

All columns are nullable: existing rows keep working untouched, and a
re-probe (Files → row → "Re-probe", or a library scan) fills them in
for files that were probed before this migration.

Column reference — each entry maps to a Scanner-Gaps row in the rules
spreadsheet, with the per-rule count in parens:

* ``video_profile`` (24) — H.264 Baseline/Main/High/Hi10P/HEVC Main/
  Main10/RExt/DV profile sub-IDs.
* ``audio_profile`` (8)  — AAC-LC vs HE-AAC, DTS-HD MA / DTS:X / DTS-ES.
* ``video_level`` (4)    — H.264/HEVC level (5.1, 6.2 etc.).
* ``bit_depth`` (6)      — bits per raw sample, 8 / 10 / 12.
* ``pix_fmt`` (2)        — authoritative source of bit-depth + chroma.
* ``color_transfer`` (5) — smpte2084 = HDR10/DV, arib-std-b67 = HLG.
* ``color_primaries`` (3)— bt2020 vs bt709.
* ``chroma_subsampling`` (4) — derived from pix_fmt; 4:2:0 / 4:2:2 / 4:4:4.
* ``field_order`` (3)    — progressive / tt / bb / tb / bt.
* ``framerate_mode`` (2) — cfr / vfr (derived from r_frame_rate vs avg).
* ``sample_aspect_ratio`` (3) — anamorphic detection.
* ``display_aspect_ratio`` (1).
* ``is_hdr10`` / ``is_hlg`` / ``is_hdr10plus`` / ``is_dovi`` — HDR flags.
* ``dovi_profile`` (12)  — DV profile id from side_data.
* ``dovi_bl_compat_id`` (4) — distinguishes DV 8.1 / 8.2 / 8.4.
* ``dovi_el_present`` (2) — dual-layer DV (P7).
* ``dovi_rpu_present`` (1) — DV is meaningless without RPU.
* ``audio_channels`` (4) — channel count for multi-track audits.
* ``audio_channel_layout`` (2) — layout vs channel count consistency.
* ``audio_sample_rate`` (1).
* ``audio_count`` (1) / ``subtitle_count`` (1) / ``video_track_count`` (1)
  — track-count summaries for multi-track rules.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0039_ffprobe_expansion"
down_revision: str | None = "0038_rule_client_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


NEW_COLUMNS: tuple[tuple[str, sa.types.TypeEngine, bool], ...] = (
    # (name, sa type, nullable)
    ("video_profile", sa.String(64), True),
    ("audio_profile", sa.String(64), True),
    # ``video_level`` is stored as Integer — ffprobe returns the
    # encoder's level value as an integer (e.g. 42 for H.264 4.2).
    # Numeric storage lets the rule catalog do gte / lt comparisons.
    ("video_level", sa.Integer(), True),
    ("bit_depth", sa.Integer(), True),
    ("pix_fmt", sa.String(32), True),
    ("color_transfer", sa.String(32), True),
    ("color_primaries", sa.String(32), True),
    ("chroma_subsampling", sa.String(16), True),
    ("field_order", sa.String(16), True),
    ("framerate_mode", sa.String(8), True),
    ("sample_aspect_ratio", sa.String(16), True),
    ("display_aspect_ratio", sa.String(16), True),
    ("is_hdr10", sa.Boolean(), True),
    ("is_hlg", sa.Boolean(), True),
    ("is_hdr10plus", sa.Boolean(), True),
    ("is_dovi", sa.Boolean(), True),
    ("dovi_profile", sa.Integer(), True),
    ("dovi_bl_compat_id", sa.Integer(), True),
    ("dovi_el_present", sa.Boolean(), True),
    ("dovi_rpu_present", sa.Boolean(), True),
    ("audio_channels", sa.Integer(), True),
    ("audio_channel_layout", sa.String(32), True),
    ("audio_sample_rate", sa.Integer(), True),
    ("audio_count", sa.Integer(), True),
    ("subtitle_count", sa.Integer(), True),
    ("video_track_count", sa.Integer(), True),
)


def upgrade() -> None:
    for name, sa_type, nullable in NEW_COLUMNS:
        op.add_column(
            "media_files",
            sa.Column(name, sa_type, nullable=nullable),
        )


def downgrade() -> None:
    for name, _, _ in reversed(NEW_COLUMNS):
        op.drop_column("media_files", name)
