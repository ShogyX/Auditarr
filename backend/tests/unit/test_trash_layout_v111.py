"""v1.11 — same-filesystem trash layout for media deletes.

Pins the trash layout invariants:

  1. ``derive_library_root`` reconstructs the library root by stripping
     ``relative_path`` from ``path`` so the trash dir lands inside the
     library — i.e. on the same filesystem as the source file. Falls
     back to the file's parent if ``relative_path`` is missing/inconsistent.
  2. ``move_media_to_trash`` uses ``os.rename`` (NOT ``shutil.move``),
     so a cross-filesystem move raises ``TrashCrossFsError`` instead of
     silently copying the payload through the container's rootfs.
  3. Missing source → ``moved=False``, no exception (matches operator
     intent: the row is what's being removed; the file was already
     gone).
  4. The bucket layout preserves ``relative_path`` underneath the slug
     directory so a forensic restore is a simple ``mv`` back.
"""

from __future__ import annotations

import errno
import os
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import pytest

from app.services.trash_layout import (
    TrashCrossFsError,
    derive_library_root,
    fresh_bucket_slug,
    move_media_to_trash,
)


@dataclass
class FakeMedia:
    """Minimal stand-in for app.models.media.MediaFile.

    The helper only reads three attributes (id, path, relative_path),
    so we don't need to spin up SQLAlchemy / a session to test it.
    """

    id: str
    path: str
    relative_path: str


def test_derive_library_root_strips_relative_path() -> None:
    """The library root is whatever remains after removing the trailing
    ``relative_path`` from the absolute ``path``. This is what gives us
    the same-filesystem guarantee: the trash dir lives at this root,
    which is by construction on the source file's filesystem."""
    m = FakeMedia(
        id="m1",
        path="/mnt/NAS-Pool/movies/Batman/Batman.mkv",
        relative_path="movies/Batman/Batman.mkv",
    )
    assert derive_library_root(m) == Path("/mnt/NAS-Pool")


def test_derive_library_root_falls_back_to_parent_when_relative_missing() -> None:
    """Legacy rows that predate ``relative_path``'s NOT NULL constraint
    can still produce a trash root: use the file's parent. That's
    guaranteed to be on the same filesystem as the file itself."""
    m = FakeMedia(
        id="m2",
        path="/mnt/NAS-Pool/movies/odd.mkv",
        relative_path="",
    )
    assert derive_library_root(m) == Path("/mnt/NAS-Pool/movies")


def test_derive_library_root_falls_back_on_mismatch() -> None:
    """If ``relative_path`` doesn't actually appear at the tail of
    ``path`` (someone moved the file out-of-band, or a rename mid-scan
    left the row inconsistent), prefer the file's parent over a
    nonsensical stripped root."""
    m = FakeMedia(
        id="m3",
        path="/mnt/NAS-Pool/movies/renamed.mkv",
        relative_path="oldname.mkv",
    )
    assert derive_library_root(m) == Path("/mnt/NAS-Pool/movies")


def test_move_media_to_trash_uses_rename_and_preserves_relative_path(
    tmp_path: Path,
) -> None:
    """Happy path: same-fs rename, file ends up under
    ``<library_root>/.auditarr-trash/<date>/<slug>/<relative_path>``."""
    lib = tmp_path / "lib"
    lib.mkdir()
    src = lib / "sub" / "movie.mkv"
    src.parent.mkdir()
    src.write_bytes(b"payload")

    m = FakeMedia(
        id="m4",
        path=str(src),
        relative_path="sub/movie.mkv",
    )
    slug = fresh_bucket_slug()
    result = move_media_to_trash(m, bucket_slug=slug)

    assert result.moved is True
    assert result.dest is not None
    assert result.dest.exists()
    assert not src.exists()
    # Layout: <lib>/.auditarr-trash/<date>/<slug>/sub/movie.mkv
    rel = result.dest.relative_to(lib / ".auditarr-trash")
    assert rel.parts[-2:] == ("sub", "movie.mkv")
    assert rel.parts[1] == slug


def test_move_media_to_trash_returns_not_moved_when_source_missing(
    tmp_path: Path,
) -> None:
    """If the file vanished between the DB read and the move (another
    operator deleted it, a scan reaped an orphan, …), the move is a
    no-op and the row delete still proceeds. No exception raised."""
    m = FakeMedia(
        id="m5",
        path=str(tmp_path / "lib" / "ghost.mkv"),
        relative_path="ghost.mkv",
    )
    result = move_media_to_trash(m, bucket_slug=fresh_bucket_slug())
    assert result.moved is False
    assert result.dest is None


def test_move_media_to_trash_raises_cross_fs_error_on_exdev(
    tmp_path: Path,
) -> None:
    """If ``os.rename`` would cross a filesystem boundary, the helper
    must surface ``TrashCrossFsError`` — NOT fall back to a copy. That
    fallback is exactly the bug v1.11 fixes (4 GB rename silently
    became 4 GB copy through the container's 16 GB rootfs).

    We can't easily mount a real second filesystem under pytest, so we
    monkeypatch ``os.rename`` to raise EXDEV and assert the wrapping
    behaviour.
    """
    lib = tmp_path / "lib"
    lib.mkdir()
    src = lib / "movie.mkv"
    src.write_bytes(b"payload")

    m = FakeMedia(id="m6", path=str(src), relative_path="movie.mkv")

    def fake_rename(_src: str, _dst: str) -> None:
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    with patch.object(os, "rename", side_effect=fake_rename):
        with pytest.raises(TrashCrossFsError) as exc_info:
            move_media_to_trash(m, bucket_slug=fresh_bucket_slug())

    # Source must still be on disk — we refused to move it, did NOT
    # copy + unlink. The whole point of the EXDEV check is to keep
    # the media payload off the container's filesystem.
    assert src.exists()
    assert exc_info.value.errno == errno.EXDEV
    assert "different filesystem" in str(exc_info.value)


def test_move_media_to_trash_propagates_other_oserror(tmp_path: Path) -> None:
    """Non-EXDEV OS errors (EROFS, EACCES, ENOSPC, …) bubble up
    unchanged so the caller can inspect ``errno`` and surface a
    matching operator message."""
    lib = tmp_path / "lib"
    lib.mkdir()
    src = lib / "movie.mkv"
    src.write_bytes(b"payload")

    m = FakeMedia(id="m7", path=str(src), relative_path="movie.mkv")

    def fake_rename(_src: str, _dst: str) -> None:
        raise OSError(errno.EROFS, "Read-only file system")

    with patch.object(os, "rename", side_effect=fake_rename):
        with pytest.raises(OSError) as exc_info:
            move_media_to_trash(m, bucket_slug=fresh_bucket_slug())

    # Not wrapped — caller relies on errno for the diagnostic message.
    assert not isinstance(exc_info.value, TrashCrossFsError)
    assert exc_info.value.errno == errno.EROFS
