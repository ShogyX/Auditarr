"""v1.11.1 — Reclaimable storage preview.

Powers the Dashboard's Reclaimable card interactive picker:
operator picks a target codec / container / bitrate + filters
the source pool by current codec / container / min size / min
bitrate; we estimate how many bytes a re-encode would reclaim
and return the candidate file list.

The reclaim math is intentionally simple:

    est_new_size_bytes = duration_seconds * target_bitrate_kbps *
                         1000 / 8
    reclaim_bytes      = max(0, current_size - est_new_size)

This treats target_bitrate_kbps as the COMBINED video+audio
target — the operator's number on the picker. It ignores
encoding overhead + container muxing weight, which on real
ffmpeg runs costs ~1-3% of the file. For a dashboard preview
that's well under the noise floor; the actual reclaim a
``queue_optimization`` action achieves is the source of truth.

Files missing ``duration_seconds`` or ``bitrate_kbps`` drop out
of the candidate pool entirely — without those we can't estimate
the new size. That's also the right behaviour because the
optimization profile wouldn't be able to transcode them either.
"""

from __future__ import annotations

from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaFile
from app.schemas.dashboard import (
    ReclaimPreviewRead,
    ReclaimPreviewRequest,
    ReclaimPreviewSampleRead,
)


class ReclaimPreviewService:
    """Compute the reclaim estimate + a sample candidate list."""

    # Cap the response sample size so the dashboard payload stays
    # under a few KB. The aggregate counts still cover the full
    # candidate set.
    _SAMPLE_LIMIT = 20

    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def preview(
        self, body: ReclaimPreviewRequest
    ) -> ReclaimPreviewRead:
        target_bitrate_kbps = body.target_bitrate_kbps
        if target_bitrate_kbps <= 0:
            # Nonsensical target — return an empty preview rather
            # than dividing by zero. The schema validator should
            # have caught this but defending here keeps the
            # service self-contained.
            return ReclaimPreviewRead(
                candidate_count=0,
                total_current_bytes=0,
                total_target_bytes=0,
                est_reclaim_bytes=0,
                target_codec=body.target_codec,
                target_container=body.target_container,
                target_bitrate_kbps=target_bitrate_kbps,
                samples=[],
            )

        # Build the filter once + reuse for both the aggregate and
        # the sample queries.
        conditions = [
            MediaFile.category == "media",
            MediaFile.duration_seconds.is_not(None),
            MediaFile.bitrate_kbps.is_not(None),
            MediaFile.size_bytes.is_not(None),
        ]
        if body.source_codecs:
            conditions.append(
                MediaFile.video_codec.in_(
                    [c.lower() for c in body.source_codecs]
                )
            )
        if body.containers:
            conditions.append(
                MediaFile.container.in_(
                    [c.lower() for c in body.containers]
                )
            )
        if body.min_size_bytes is not None:
            conditions.append(MediaFile.size_bytes >= body.min_size_bytes)
        if body.min_bitrate_kbps is not None:
            conditions.append(
                MediaFile.bitrate_kbps >= body.min_bitrate_kbps
            )
        # Only files whose CURRENT bitrate is above the target —
        # transcoding to a higher bitrate would inflate the file,
        # which is the opposite of "reclaim". The operator can still
        # target a higher bitrate for codec changes that produce
        # smaller files at the same bitrate (H264 → HEVC etc.), but
        # in that case they should also set the target bitrate
        # appropriately.
        conditions.append(MediaFile.bitrate_kbps > target_bitrate_kbps)

        # est_new_size_bytes for a candidate, computed in SQL so the
        # SUM is one round-trip:
        #
        #   est_new = duration * target_bitrate_kbps * 1000 / 8
        #          = duration * target_bitrate_kbps * 125
        est_new_size = (
            MediaFile.duration_seconds
            * target_bitrate_kbps
            * 125
        )
        # reclaim per row = max(0, size - est_new). At the SQL level
        # the filter ``bitrate_kbps > target`` guarantees est_new <
        # size for every row (modulo edge cases on tiny files), so
        # we can skip the SQL-side max(); the few negative rows are
        # noise we'd clamp below.

        agg_stmt = select(
            func.count(MediaFile.id),
            func.coalesce(func.sum(MediaFile.size_bytes), 0),
            func.coalesce(func.sum(est_new_size), 0),
        ).where(and_(*conditions))
        count, total_current, total_target = (
            await self._session.execute(agg_stmt)
        ).one()
        candidate_count = int(count)
        total_current_bytes = int(total_current)
        total_target_bytes = int(total_target)
        est_reclaim_bytes = max(0, total_current_bytes - total_target_bytes)

        # Sample list — biggest reclaim opportunities first so the
        # operator sees the fattest files at the top.
        sample_stmt = (
            select(
                MediaFile.id,
                MediaFile.path,
                MediaFile.filename,
                MediaFile.size_bytes,
                MediaFile.video_codec,
                MediaFile.container,
                MediaFile.bitrate_kbps,
                MediaFile.duration_seconds,
                est_new_size.label("est_new"),
            )
            .where(and_(*conditions))
            .order_by(desc(MediaFile.size_bytes - est_new_size))
            .limit(self._SAMPLE_LIMIT)
        )
        samples: list[ReclaimPreviewSampleRead] = []
        for row in (await self._session.execute(sample_stmt)).all():
            current_size = int(row.size_bytes or 0)
            est_size = int(row.est_new or 0)
            samples.append(
                ReclaimPreviewSampleRead(
                    media_file_id=row.id,
                    path=row.path,
                    filename=row.filename,
                    current_size_bytes=current_size,
                    est_new_size_bytes=est_size,
                    est_reclaim_bytes=max(0, current_size - est_size),
                    source_codec=row.video_codec,
                    container=row.container,
                    source_bitrate_kbps=int(row.bitrate_kbps or 0),
                )
            )

        return ReclaimPreviewRead(
            candidate_count=candidate_count,
            total_current_bytes=total_current_bytes,
            total_target_bytes=total_target_bytes,
            est_reclaim_bytes=est_reclaim_bytes,
            target_codec=body.target_codec,
            target_container=body.target_container,
            target_bitrate_kbps=target_bitrate_kbps,
            samples=samples,
        )


__all__ = ["ReclaimPreviewService"]
