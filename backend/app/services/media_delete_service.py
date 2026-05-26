"""Operator-initiated media file deletion (v1.9 Stage 2.4).

Distinct from the rule-engine's hard-delete path in
``rules_service._hard_delete_media``:

- The rule path is triggered automatically by a matched Delete
  action; the actor is the rules engine (``actor_label="rules"``).
- This service is triggered by a human admin clicking Delete on the
  Files page; the actor is that admin (``actor_id`` set on every
  audit entry).

Both honour the same "trash means recoverable" promise, but this
service uses a date-bucketed trash layout (``trash/YYYY-MM-DD/<uuid>/
<original-relative-path>``) so an operator browsing trash can
distinguish what they removed when, and a Stage 2.6 factory-reset
can purge it cleanly.

Two modes:
  - ``remove_from_disk=False`` (default, safe): index-only delete.
    The ``MediaFile`` row is removed but the file on disk is
    untouched. The next scan will re-index it unless the operator
    has set up a path-rule disposition to keep it out.
  - ``remove_from_disk=True`` (destructive): the file is moved to
    the trash directory before the row is deleted.

Each deletion emits ``media.deleted`` so the UI's
``invalidateRelated(qc, "media")`` graph refreshes immediately.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.logging import get_logger
from app.events.types import MEDIA_DELETED
from app.services.audit_service import AuditService
from app.services.repositories import MediaRepository
from app.services.trash_layout import (
    TrashCrossFsError,
    fresh_bucket_slug,
    move_media_to_trash,
)

if TYPE_CHECKING:
    from app.core.settings import Settings
    from app.events.bus import EventBus
    from app.models.media import MediaFile
    from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger("auditarr.media.delete", category="media")


@dataclass(slots=True)
class DeleteResult:
    """Per-file outcome of an operator delete."""

    media_id: str
    path: str
    """Original on-disk path at the time of delete."""
    removed_from_disk: bool
    """True iff the file was moved to the trash directory."""
    trash_path: str | None
    """Where the file landed inside the trash dir, if moved.

    ``None`` for index-only deletes and for files that were already
    missing on disk when the delete ran (which is logged as a
    warning, not a failure — the operator wanted the row gone, and
    the row is gone).
    """


class MediaDeleteOSError(Exception):
    """Raised when ``remove_from_disk=True`` and the OS rejects the
    move-to-trash. The router translates this to 422 so the operator
    sees the actual filesystem reason (EROFS / EACCES / EXDEV / …)
    instead of a generic 500.

    Common causes:
      * The library root is read-only (NAS share mounted ro).
      * The systemd unit's ProtectSystem / ReadWritePaths doesn't list
        the library root, so the kernel returns EROFS even on a
        writable filesystem.
      * The auditarr user doesn't own the file or its parent
        directory and so cannot unlink it.
      * v1.11: EXDEV — the library root is on a different filesystem
        than the source file (rare, only happens with union mounts /
        per-subdir bind mounts). The trash layout deliberately won't
        copy across filesystems; the operator must reorganise the
        library or use ``remove_from_disk=false``.

    Suggest in the message that the operator either fix the
    underlying permission or re-issue the delete with
    ``remove_from_disk=false`` (drops only the index row).
    """

    def __init__(self, *, media_id: str, path: str, os_error: OSError) -> None:
        self.media_id = media_id
        self.path = path
        self.os_error = os_error
        self.errno = getattr(os_error, "errno", None)
        super().__init__(self._detail())

    def _detail(self) -> str:
        from errno import errorcode

        code = errorcode.get(self.errno) if self.errno is not None else None
        code_str = f" ({code})" if code else ""
        # TrashCrossFsError already carries a precise, operator-friendly
        # message; surface that verbatim rather than wrapping it.
        if isinstance(self.os_error, TrashCrossFsError):
            return str(self.os_error)
        return (
            f"Could not remove {self.path!r} from disk{code_str}: "
            f"{self.os_error.strerror or self.os_error!s}. Either fix the "
            "filesystem permission (the library root must be writable by "
            "the auditarr user, and its mount root must appear in the API "
            "service's ReadWritePaths), or retry the delete with "
            "remove_from_disk=false to drop only the index row."
        )


class MediaDeleteService:
    """Operator-initiated single + bulk file deletion."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings,
        event_bus: EventBus | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._bus = event_bus
        self._media = MediaRepository(session)
        self._audit = AuditService(session)

    async def delete_one(
        self,
        media_id: str,
        *,
        actor_id: str | None,
        remove_from_disk: bool,
        reason: str | None,
    ) -> DeleteResult:
        """Delete a single media file. Raises ``LookupError`` if the
        ``media_id`` is unknown — the router translates that to 404."""
        record = await self._media.get(media_id)
        if record is None:
            raise LookupError(media_id)
        return await self._delete_record(
            record,
            actor_id=actor_id,
            remove_from_disk=remove_from_disk,
            reason=reason,
            bucket_slug=None,
        )

    async def bulk_delete(
        self,
        media_ids: list[str],
        *,
        actor_id: str | None,
        remove_from_disk: bool,
        reason: str | None,
    ) -> list[DeleteResult]:
        """Delete a list of media files. Each id is processed
        independently; an unknown id is silently skipped (the caller
        will see fewer results than ids supplied, which is the same
        signal a row that's already gone produces).

        All disk-side deletes for one bulk call share a single trash
        bucket slug. v1.11: the bucket *directory* now lives inside
        each file's own library root (so the rename is same-fs and
        never copies through the container), but the slug is shared
        so an operator viewing trash sees the whole batch grouped by
        the same uuid even when files spanned multiple libraries.
        """
        bucket_slug = fresh_bucket_slug() if remove_from_disk else None
        results: list[DeleteResult] = []
        for media_id in media_ids:
            record = await self._media.get(media_id)
            if record is None:
                # Silently skip — see docstring.
                continue
            results.append(
                await self._delete_record(
                    record,
                    actor_id=actor_id,
                    remove_from_disk=remove_from_disk,
                    reason=reason,
                    bucket_slug=bucket_slug,
                )
            )
        return results

    # ── Internals ──────────────────────────────────────────────

    async def _delete_record(
        self,
        record: MediaFile,
        *,
        actor_id: str | None,
        remove_from_disk: bool,
        reason: str | None,
        bucket_slug: str | None,
    ) -> DeleteResult:
        trash_path: Path | None = None
        moved = False

        if remove_from_disk:
            slug = bucket_slug or fresh_bucket_slug()
            try:
                outcome = move_media_to_trash(record, bucket_slug=slug)
            except OSError as exc:
                # v1.11 layout change: the trash dir lives inside the
                # source file's library root, so the rename is always
                # same-fs and the container's rootfs is never touched.
                # Failures that land here are now: EROFS (library root
                # is read-only), EACCES (auditarr user can't write the
                # library root), or EXDEV (library root crosses a
                # filesystem boundary mid-tree — rare, only union/bind
                # mounts). All three want the same operator response:
                # fix the perms or use index-only delete.
                log.error(
                    "media.operator_delete.move_failed",
                    media_file_id=record.id,
                    error=str(exc),
                    errno=getattr(exc, "errno", None),
                )
                raise MediaDeleteOSError(
                    media_id=record.id,
                    path=record.path,
                    os_error=exc,
                ) from exc
            if outcome.moved and outcome.dest is not None:
                trash_path = outcome.dest
                moved = True
                log.info(
                    "media.operator_delete.moved_to_trash",
                    media_file_id=record.id,
                    src=record.path,
                    dst=str(outcome.dest),
                    actor_id=actor_id,
                )
            else:
                # File already gone from disk. The row remains
                # ours to remove — that's still useful (an orphan
                # cleanup), but the trash_path stays None so the
                # audit row is honest about it.
                log.warning(
                    "media.operator_delete.source_missing",
                    media_file_id=record.id,
                    path=record.path,
                )

        # v1.11 — delete + flush BEFORE the audit log + bus emit.
        # Pre-fix the ordering was audit → emit → delete: a
        # downstream DB failure (FK constraint, in-flight
        # ``InFailedSqlTransaction`` recovery, etc.) would roll
        # back the audit row at request-end but the WebSocket
        # broadcast had ALREADY fired — the dashboard showed a
        # "file deleted" toast for a row that's still in the
        # table on the next refresh. Now the delete is committed
        # to the session and flushed against the DB FIRST; only
        # if that succeeds do we record the audit entry and emit
        # the event.
        #
        # Capture the values we need for audit + event before the
        # session deletes the record — accessing attributes on a
        # deleted ORM instance after the flush triggers a
        # lazy-load against an unloadable PK and fails.
        record_id = record.id
        record_path = record.path
        await self._session.delete(record)
        await self._session.flush()

        await self._audit.record(
            action="file.deleted",
            actor_id=actor_id,
            actor_label="operator",
            target_type="media_file",
            target_id=record_id,
            metadata={
                "path": record_path,
                "reason": reason,
                "remove_from_disk": remove_from_disk,
                "trash_path": str(trash_path) if trash_path else None,
            },
        )

        if self._bus is not None:
            await self._bus.emit(
                MEDIA_DELETED,
                {
                    "id": record_id,
                    "path": record_path,
                    "reason": reason,
                    "remove_from_disk": remove_from_disk,
                },
                source="media.delete_service",
            )

        return DeleteResult(
            media_id=record_id,
            path=record_path,
            removed_from_disk=moved,
            trash_path=str(trash_path) if trash_path else None,
        )


__all__ = ["MediaDeleteService", "DeleteResult", "MediaDeleteOSError"]
