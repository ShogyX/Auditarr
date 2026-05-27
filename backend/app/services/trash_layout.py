"""Same-filesystem trash layout for media deletes (v1.11).

The two delete paths — :class:`MediaDeleteService` (operator click on the
Files page) and :meth:`RulesService._hard_delete_media` (rule action) —
historically rooted their trash at ``data_dir/trash``. On a typical
Auditarr install that's the API container's own filesystem (~16 GB) and
the library volumes live elsewhere (NAS / SMB / bind mount). When the
trash dir is on a different filesystem than the source file, Python's
``shutil.move`` silently falls back from ``os.rename`` to a copy + unlink
— which pulls the entire media payload through the container's root
filesystem. For a 4 GB movie that's a 4 GB write into a 16 GB rootfs;
for a 50 GB remux it's a guaranteed ``ENOSPC`` and a wedged container.

The fix: root the trash directory **on the same filesystem as the source
file**. Each library gets its own ``<library_root>/.auditarr-trash/``
directory; the actual move becomes a fast ``os.rename`` (no data copy)
and the container's rootfs is never touched.

What "same filesystem" means here:
  We derive the library root from the ``MediaFile`` row itself by
  stripping its ``relative_path`` from ``path``. That's robust to
  in-flight DB sessions (no extra query) and matches the path the
  scanner indexed. The downside is that it assumes the library root is
  one filesystem — if an operator has stitched libraries together with
  union mounts or per-subdir bind mounts, ``os.rename`` will raise
  EXDEV and we surface that loudly rather than silently re-introducing
  the copy-through-container bug.

What we deliberately do NOT do:
  * Fall back to ``shutil.move`` on EXDEV. That's the bug we're fixing.
  * Walk ``st_dev`` ancestors to find a writable boundary. Library root
    is the right boundary semantically (it's what the operator manages
    and what factory-reset wouldn't touch anyway).
  * Allocate a global trash dir on the container. Factory reset still
    cleans up the legacy ``data_dir/trash`` for installs that ran on
    older code, but no new trash lands there.
"""

from __future__ import annotations

import datetime as _dt
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.models.media import MediaFile

log = get_logger("auditarr.trash", category="media")


TRASH_DIR_NAME = ".auditarr-trash"


class TrashCrossFsError(OSError):
    """Raised when a move-to-trash would cross a filesystem boundary.

    The hard rule: deletes must never copy file content. If the library
    root resolves to a path whose filesystem differs from the source
    file's (e.g. a union mount whose component dirs are on different
    devices), we abort instead of letting ``shutil.move`` silently fall
    back to copy+unlink. The caller surfaces this to the operator with
    a message that explains how to fix it (move library root, or use
    index-only delete).
    """


def derive_library_root(media: "MediaFile") -> Path:
    """Return the absolute on-disk root of the library this file belongs to.

    The MediaFile row stores both the absolute ``path`` the scanner saw
    and the library-relative ``relative_path``. The root is whatever's
    left after stripping the relative part:

        path          = /mnt/NAS-Pool/movies/Batman/Batman.mkv
        relative_path = movies/Batman/Batman.mkv
        → library_root = /mnt/NAS-Pool

    If ``relative_path`` is empty (legacy rows seeded before that column
    was mandatory), we fall back to the file's parent directory — that
    still keeps the trash on the same filesystem as the source, which
    is the load-bearing invariant.
    """
    src = Path(media.path)
    rel = (media.relative_path or "").lstrip("/")
    if not rel:
        return src.parent
    if not media.path.endswith(rel):
        # Row is inconsistent (relative_path doesn't match the tail of
        # path). Best-effort fallback to the file's parent so the move
        # still doesn't cross filesystems — the bucket layout below
        # tolerates this because it doesn't recompute relative_path
        # from the trash root.
        log.warning(
            "trash.layout.relative_path_mismatch",
            media_file_id=media.id,
            path=media.path,
            relative_path=media.relative_path,
        )
        return src.parent
    return Path(media.path[: -len(rel)].rstrip("/") or "/")


def bucket_dir_for(library_root: Path, *, bucket_slug: str) -> Path:
    """Compose the bucket directory for one batch of deletes inside a library.

    Layout: ``<library_root>/.auditarr-trash/<YYYY-MM-DD>/<bucket_slug>/``

    The slug is supplied by the caller so a bulk-delete spanning many
    files (and possibly many libraries) can share one bucket name —
    operators see one logical batch even when files were spread across
    mount points.
    """
    today = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%d")
    return library_root / TRASH_DIR_NAME / today / bucket_slug


@dataclass(slots=True)
class TrashMoveResult:
    """Outcome of a single move-to-trash."""

    moved: bool
    """True iff the rename completed. False means the source was missing
    when the move started — caller still proceeds with the row delete
    so an orphan cleanup doesn't leave the index out of sync."""

    dest: Path | None
    """The on-disk destination, or ``None`` when ``moved`` is False."""


def fresh_bucket_slug() -> str:
    """Return a new uuid4 string suitable as a bucket name."""
    return str(uuid.uuid4())


def move_media_to_trash(
    media: "MediaFile", *, bucket_slug: str
) -> TrashMoveResult:
    """Move ``media.path`` into its library's same-filesystem trash dir.

    Uses ``os.rename`` directly (not ``shutil.move``) so a cross-fs
    attempt raises ``OSError(EXDEV)`` instead of falling back to a
    copy. Callers catch ``TrashCrossFsError`` to surface a precise
    message to the operator; any other ``OSError`` (read-only mount,
    EACCES, etc.) bubbles up unchanged.

    The dest layout preserves the file's relative path inside the
    library so a forensic restore is a simple ``mv`` back:

        <library_root>/.auditarr-trash/<date>/<slug>/<relative_path>

    Returns a :class:`TrashMoveResult` describing the outcome — moved /
    not-moved (source-missing) and the on-disk destination.
    """
    src = Path(media.path)
    if not src.exists():
        return TrashMoveResult(moved=False, dest=None)

    library_root = derive_library_root(media)
    bucket = bucket_dir_for(library_root, bucket_slug=bucket_slug)
    rel = (media.relative_path or src.name).lstrip("/")
    dest = bucket / rel

    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(str(src), str(dest))
    except OSError as exc:
        if getattr(exc, "errno", None) == 18:  # EXDEV
            raise TrashCrossFsError(
                exc.errno,
                (
                    f"Refusing to move {src!s} to {dest!s}: the library "
                    "root is on a different filesystem than the source "
                    "file. The container will not copy media payloads "
                    "across filesystems. Move the library root onto the "
                    "same volume, or retry the delete with "
                    "remove_from_disk=false to drop only the index row."
                ),
            ) from exc
        raise
    return TrashMoveResult(moved=True, dest=dest)


__all__ = [
    "TRASH_DIR_NAME",
    "TrashCrossFsError",
    "TrashMoveResult",
    "bucket_dir_for",
    "derive_library_root",
    "fresh_bucket_slug",
    "move_media_to_trash",
]
