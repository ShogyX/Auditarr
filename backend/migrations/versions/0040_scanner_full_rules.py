"""v1.10 sweep — final ffprobe-derived columns for the full rule catalog.

PR #89 added the most-used fields (profile / level / pix_fmt / HDR / DV /
audio basics). This migration adds the long-tail fields the remaining
rules in the operator-supplied catalog need, plus a handful of
derived-consistency booleans the ffprobe parser can compute cheaply.

Three groups:

**Group A — raw probe extracts** (extend the ffprobe parser to read
these out of the existing JSON payload; no extra invocations required):

* ``start_time_seconds``           Float — ``format.start_time``.
* ``video_stream_duration_seconds`` Float — ``streams[video].duration``.
* ``embedded_title``               String(512) — ``format.tags.title``.
* ``has_max_cll`` / ``has_mastering_display`` Boolean — HDR static
  metadata presence (side_data: ``Content Light Level Metadata`` /
  ``Mastering display metadata``).
* ``dovi_dm_version``              Integer — DOVI side_data ``dv_dm_version_id``.
* ``dovi_fel``                     Boolean — DOVI side_data ``dv_el_preset_flag``
  (1 = FEL, 0 = MEL when an EL is present).
* ``audio_is_atmos``               Boolean — heuristic: codec is
  ``eac3`` / ``truehd`` AND profile / channel_layout signals JOC /
  Atmos (Plex/Jellyfin both ship Atmos-aware bitstreams when set).
* ``audio_bitrate_kbps``           Integer — ``streams[audio].bit_rate``.
* ``has_forced_subtitle`` / ``has_default_subtitle`` Boolean — any
  subtitle stream's ``disposition.forced`` / ``disposition.default``.
* ``subtitle_encoding``            String(32) — external SRT encoding
  (chardet best-effort; only meaningful for ``extension == 'srt'``).
* ``has_index``                    Boolean — MP4 has ``moov`` atom
  (probe failure on missing atom means False).
* ``moov_at_end``                  Boolean — MP4 atom layout — ``moov``
  trails ``mdat``. Causes seek-time latency on streaming clients.
* ``has_attached_pic_video``       Boolean — any video stream has
  ``disposition.attached_pic == 1`` (an embedded thumbnail
  misclassified as a video track).
* ``has_empty_stream``             Boolean — any stream has
  ``nb_frames == 0`` (empty audio / subtitle track).

**Group B — derived consistency flags** (parser computes from existing
fields; bool ``true`` means consistent, ``false`` means mismatch):

* ``bit_depth_consistent`` — ``profile`` declared bit depth matches
  ``pix_fmt`` derived bit depth.
* ``chroma_consistent`` — ``profile`` chroma matches ``pix_fmt`` chroma.
* ``dar_consistent`` — ``width * sar`` aspect close (within 5%) to
  declared ``display_aspect_ratio``.
* ``width_mod2`` / ``height_mod2`` — width / height divisible by 2.
* ``duration_consistent`` — ``format.duration`` ≈ stream duration
  (within 2s).
* ``is_telecine_suspect`` — interlaced + framerate ~29.97.

**Group C — bitrate threshold convenience field:**

* ``bitrate_mbps``                 Integer — derived from ``bitrate_kbps``,
  exposed so the catalog's ``bitrate_mbps > N`` rule reads naturally.

All columns are nullable so the migration is purely additive and
existing rows survive untouched until a rescan / re-probe runs.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0040_scanner_full_rules"
down_revision: str | None = "0039_ffprobe_expansion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


NEW_COLUMNS: tuple[tuple[str, sa.types.TypeEngine, bool], ...] = (
    # Group A — raw probe extracts
    ("start_time_seconds", sa.Float(), True),
    ("video_stream_duration_seconds", sa.Float(), True),
    ("embedded_title", sa.String(512), True),
    ("has_max_cll", sa.Boolean(), True),
    ("has_mastering_display", sa.Boolean(), True),
    ("dovi_dm_version", sa.Integer(), True),
    ("dovi_fel", sa.Boolean(), True),
    ("audio_is_atmos", sa.Boolean(), True),
    ("audio_bitrate_kbps", sa.Integer(), True),
    ("has_forced_subtitle", sa.Boolean(), True),
    ("has_default_subtitle", sa.Boolean(), True),
    ("subtitle_encoding", sa.String(32), True),
    ("has_index", sa.Boolean(), True),
    ("moov_at_end", sa.Boolean(), True),
    ("has_attached_pic_video", sa.Boolean(), True),
    ("has_empty_stream", sa.Boolean(), True),
    # Group B — derived consistency
    ("bit_depth_consistent", sa.Boolean(), True),
    ("chroma_consistent", sa.Boolean(), True),
    ("dar_consistent", sa.Boolean(), True),
    ("width_mod2", sa.Boolean(), True),
    ("height_mod2", sa.Boolean(), True),
    ("duration_consistent", sa.Boolean(), True),
    ("is_telecine_suspect", sa.Boolean(), True),
    # Group C — bitrate convenience (Mbps view of bitrate_kbps)
    ("bitrate_mbps", sa.Integer(), True),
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
