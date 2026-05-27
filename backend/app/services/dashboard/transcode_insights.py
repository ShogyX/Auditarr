"""v1.11.1 — Silently-costing card aggregates.

Four breakdowns over ``playback_events`` for the trailing
``range_days`` window:

  * top video codecs causing transcodes
    (GROUP BY PlaybackEvent.source_codec)
  * top audio codecs causing transcodes
    (JOIN MediaFile, GROUP BY MediaFile.audio_codec — the event
    table doesn't carry an audio_codec column itself)
  * top devices triggering transcodes + each device's most-common
    transcode reasons
    (GROUP BY device_kind COALESCE'd with device_name)
  * top transcode reasons across all devices
    (GROUP BY reason_code)

Plus:

  * direct-played vs transcoded counts in the window
  * average ``source_bitrate_kbps`` split by decision

All queries are single COUNT/AVG/GROUP-BY against the event
table; cheap at 100k-event scale on the (started_at, decision)
composite the v1.11 PR A landed.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Iterable

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaFile
from app.models.playback import PlaybackEvent
from app.schemas.dashboard import (
    BitrateSplitRead,
    CodecCountRead,
    DeviceTranscodesRead,
    ReasonCountRead,
    TranscodeInsightsRead,
)


class TranscodeInsightsService:
    """Compute the dashboard Silently-costing card breakdowns."""

    # Cap per-section size so the response stays under a few KB
    # even on chatty fixtures.
    _TOP_LIMIT = 5

    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def summary(self, *, days: int = 30) -> TranscodeInsightsRead:
        days = max(1, min(days, 365))
        since = _dt.datetime.now(_dt.UTC) - _dt.timedelta(days=days)

        # 1. Overall direct-play vs transcode totals. Two scalars,
        #    one round-trip.
        totals = await self._totals_by_decision(since)

        # 2. Top video codecs (source_codec on the event itself).
        top_video = await self._top_codecs(
            since, column=PlaybackEvent.source_codec
        )

        # 3. Top audio codecs — event row doesn't carry one, so
        #    join MediaFile.audio_codec. Events whose media_file_id
        #    didn't resolve (rare; bare-Plex paths) drop out of the
        #    audio breakdown.
        top_audio = await self._top_audio_codecs(since)

        # 4. Top devices + each device's top reasons.
        top_devices = await self._top_devices(since)

        # 5. Top transcode reasons overall.
        top_reasons = await self._top_reasons(since)

        # 6. Average bitrate split by decision. Two AVGs, one
        #    round-trip.
        bitrate_split = await self._avg_bitrate_split(since)

        return TranscodeInsightsRead(
            range_days=days,
            transcode_total=totals.get("transcode", 0),
            direct_play_total=totals.get("direct_play", 0),
            top_video_codecs=top_video,
            top_audio_codecs=top_audio,
            top_devices=top_devices,
            top_reasons=top_reasons,
            avg_bitrate_kbps=bitrate_split,
        )

    # ── Helpers ──────────────────────────────────────────────────

    async def _totals_by_decision(
        self, since: _dt.datetime
    ) -> dict[str, int]:
        stmt = (
            select(
                PlaybackEvent.decision,
                func.count(PlaybackEvent.id),
            )
            .where(PlaybackEvent.started_at >= since)
            .group_by(PlaybackEvent.decision)
        )
        rows = (await self._session.execute(stmt)).all()
        return {str(decision): int(count) for decision, count in rows}

    async def _top_codecs(
        self, since: _dt.datetime, *, column
    ) -> list[CodecCountRead]:
        stmt = (
            select(column, func.count(PlaybackEvent.id).label("c"))
            .where(
                PlaybackEvent.decision == "transcode",
                PlaybackEvent.started_at >= since,
                column.is_not(None),
            )
            .group_by(column)
            .order_by(desc("c"))
            .limit(self._TOP_LIMIT)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            CodecCountRead(codec=str(codec), count=int(count))
            for codec, count in rows
            if codec
        ]

    async def _top_audio_codecs(
        self, since: _dt.datetime
    ) -> list[CodecCountRead]:
        # Join MediaFile.audio_codec — the event table doesn't have
        # an audio codec column of its own. Events where the join
        # falls through (NULL media_file_id) drop out of this
        # breakdown; the operator usually wants "which codecs in MY
        # library are forcing transcodes" anyway.
        stmt = (
            select(
                MediaFile.audio_codec,
                func.count(PlaybackEvent.id).label("c"),
            )
            .join(MediaFile, MediaFile.id == PlaybackEvent.media_file_id)
            .where(
                PlaybackEvent.decision == "transcode",
                PlaybackEvent.started_at >= since,
                MediaFile.audio_codec.is_not(None),
            )
            .group_by(MediaFile.audio_codec)
            .order_by(desc("c"))
            .limit(self._TOP_LIMIT)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            CodecCountRead(codec=str(codec), count=int(count))
            for codec, count in rows
            if codec
        ]

    async def _top_devices(
        self, since: _dt.datetime
    ) -> list[DeviceTranscodesRead]:
        # Group by device_kind (preferred, stable across Plex
        # builds); fall back to device_name when device_kind is
        # null. The COALESCE happens in Python after the SQL
        # returns both — keeps the SQL portable across SQLite
        # (which is fussy about COALESCE in GROUP BY).
        stmt = (
            select(
                PlaybackEvent.device_kind,
                PlaybackEvent.device_name,
                func.count(PlaybackEvent.id).label("c"),
            )
            .where(
                PlaybackEvent.decision == "transcode",
                PlaybackEvent.started_at >= since,
            )
            .group_by(
                PlaybackEvent.device_kind, PlaybackEvent.device_name
            )
            .order_by(desc("c"))
        )
        all_rows = (await self._session.execute(stmt)).all()

        # Re-aggregate to the canonical device label (kind or name
        # when kind is null). Multiple (kind, name) pairs that
        # resolve to the same label collapse into one entry.
        per_device: dict[str, int] = {}
        for kind, name, count in all_rows:
            label = _device_label(kind, name)
            if not label:
                continue
            per_device[label] = per_device.get(label, 0) + int(count)
        # Take top N by count.
        top_pairs = sorted(
            per_device.items(), key=lambda kv: kv[1], reverse=True
        )[: self._TOP_LIMIT]

        # For each top device, pull its top reasons in a single
        # bounded follow-up query (still bounded by ``_TOP_LIMIT``
        # → at most 5 follow-ups, each returning ≤ 3 rows).
        out: list[DeviceTranscodesRead] = []
        for device_label, count in top_pairs:
            reasons = await self._top_reasons_for_device(
                since, device_label=device_label, limit=3
            )
            out.append(
                DeviceTranscodesRead(
                    device=device_label,
                    count=int(count),
                    top_reasons=reasons,
                )
            )
        return out

    async def _top_reasons_for_device(
        self,
        since: _dt.datetime,
        *,
        device_label: str,
        limit: int = 3,
    ) -> list[str]:
        # Match either device_kind OR device_name to the label.
        # The label collapses both in the parent query, so either
        # side may carry the value.
        stmt = (
            select(PlaybackEvent.reason_code, func.count(PlaybackEvent.id))
            .where(
                PlaybackEvent.decision == "transcode",
                PlaybackEvent.started_at >= since,
                PlaybackEvent.reason_code.is_not(None),
                (
                    (PlaybackEvent.device_kind == device_label)
                    | (PlaybackEvent.device_name == device_label)
                ),
            )
            .group_by(PlaybackEvent.reason_code)
            .order_by(desc(func.count(PlaybackEvent.id)))
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [str(r) for (r, _c) in rows if r]

    async def _top_reasons(
        self, since: _dt.datetime
    ) -> list[ReasonCountRead]:
        stmt = (
            select(
                PlaybackEvent.reason_code,
                func.count(PlaybackEvent.id).label("c"),
            )
            .where(
                PlaybackEvent.decision == "transcode",
                PlaybackEvent.started_at >= since,
                PlaybackEvent.reason_code.is_not(None),
            )
            .group_by(PlaybackEvent.reason_code)
            .order_by(desc("c"))
            .limit(self._TOP_LIMIT)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            ReasonCountRead(reason=str(reason), count=int(count))
            for reason, count in rows
            if reason
        ]

    async def _avg_bitrate_split(
        self, since: _dt.datetime
    ) -> BitrateSplitRead:
        stmt = (
            select(
                PlaybackEvent.decision,
                func.avg(PlaybackEvent.source_bitrate_kbps),
            )
            .where(
                PlaybackEvent.started_at >= since,
                PlaybackEvent.source_bitrate_kbps.is_not(None),
            )
            .group_by(PlaybackEvent.decision)
        )
        rows = (await self._session.execute(stmt)).all()
        by_decision = {
            str(d): (int(avg) if avg is not None else None) for d, avg in rows
        }
        return BitrateSplitRead(
            direct_play_kbps=by_decision.get("direct_play"),
            transcode_kbps=by_decision.get("transcode"),
        )


def _device_label(
    kind: str | None, name: str | None
) -> str | None:
    """Canonical label for a (device_kind, device_name) pair.

    Prefer ``device_kind`` because it's coarser and stable across
    Plex client builds; ``device_name`` can carry per-install
    suffixes (e.g. "Living Room Apple TV") that would explode the
    groupings. Fall back to ``device_name`` when ``kind`` is
    null, and to None when both are absent.
    """
    if kind:
        return str(kind).strip() or None
    if name:
        return str(name).strip() or None
    return None


__all__ = ["TranscodeInsightsService"]
