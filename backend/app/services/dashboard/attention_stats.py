"""v1.11.1 — Needs-attention card extra counters.

Three COUNT(*) aggregates wrapped in one service so the dashboard
card renders without a per-counter round-trip:

  * executables_count   — files whose extension is in the
                           operator's executable allow-list (or
                           the seeded default).
  * vt_suspicious_count — files whose ``vt_status`` is
                           ``malicious`` or ``suspicious`` per
                           addendum B.4.
  * junk_unknown_count  — files in the ``junk`` or ``unknown``
                           category.

The queries are pure SQL so they're fast at 100k-row scale
(indexed COUNTs against ``media_files``); no Python-side scan
the way the foreign-audio surface needs.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaFile
from app.schemas.dashboard import AttentionStatsRead
from app.services.media.classifier import EXECUTABLE_EXTS


class AttentionStatsService:
    """Compute the dashboard's extra Needs-attention counters."""

    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session

    async def summary(
        self, *, executable_exts: set[str] | None = None
    ) -> AttentionStatsRead:
        """Return the three counters as one batched response.

        ``executable_exts`` lets the caller plug in the operator's
        per-install hash-worker allow-list (the runtime setting
        ``hash_extensions_allow``). Falls back to the static
        ``classifier.EXECUTABLE_EXTS`` seed so the dashboard
        works pre-configuration.
        """
        exts = executable_exts or set(EXECUTABLE_EXTS)
        # Lowercase + stripped — the scanner stores extension
        # values without the leading dot, lowercased.
        exts_normalized = {e.lower().lstrip(".") for e in exts if e}

        # 1. Executables — extension match against the allow-list.
        if exts_normalized:
            executables_q = select(func.count()).select_from(MediaFile).where(
                MediaFile.extension.in_(exts_normalized)
            )
            executables_count = int(
                (await self._session.execute(executables_q)).scalar_one() or 0
            )
        else:
            executables_count = 0

        # 2. VT-flagged — vt_status in the two non-clean terminals.
        vt_q = select(func.count()).select_from(MediaFile).where(
            MediaFile.vt_status.in_(("malicious", "suspicious"))
        )
        vt_suspicious_count = int(
            (await self._session.execute(vt_q)).scalar_one() or 0
        )

        # 3. Junk / Unknown — the classifier's two "operator
        #    probably wants to deal with this" buckets.
        junk_q = select(func.count()).select_from(MediaFile).where(
            MediaFile.category.in_(("junk", "unknown"))
        )
        junk_unknown_count = int(
            (await self._session.execute(junk_q)).scalar_one() or 0
        )

        return AttentionStatsRead(
            executables_count=executables_count,
            vt_suspicious_count=vt_suspicious_count,
            junk_unknown_count=junk_unknown_count,
        )


__all__ = ["AttentionStatsService"]
