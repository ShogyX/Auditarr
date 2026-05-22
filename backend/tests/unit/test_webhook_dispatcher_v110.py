"""v1.10 webhook dispatcher contract tests.

Two behaviours land in v1.10 that need pinning:

1. Bazarr is now a receiver kind. Its subtitle events
   (``download``, ``upgrade``, ``manual``, ``upload``, ``score``)
   map to ``reprobe`` actions; the extractor anchors the reprobe
   on the video path Bazarr sends.

2. The default ``_noop_reprobe`` handler no longer silently
   returns on unknown paths. When the file isn't in our DB, the
   handler finds the covering library and kicks a folder-scoped
   scan of the parent directory. This is the v1.10 fix that
   eliminates "noise" from forgotten full-library scans.
"""

from __future__ import annotations

import pytest

from app.services.webhook_dispatcher import (
    _ACTIONS,
    _EXTRACTORS,
    _extract_bazarr,
)


def test_bazarr_extractor_anchors_on_video_path() -> None:
    """The video ``path`` field is the canonical anchor — that's
    where Bazarr placed the subtitle sidecar, so a partial scan of
    that file's parent will pick the subtitle up."""
    event, paths = _extract_bazarr(
        {
            "event": "download",
            "path": "/media/movies/Inception (2010)/Inception.mkv",
            "subtitles": "/media/movies/Inception (2010)/Inception.en.srt",
        }
    )
    assert event == "download"
    # Video first, sidecar second — we feed both to the reprobe
    # handler; the folder-scoped scan walks the directory both
    # share.
    assert paths == [
        "/media/movies/Inception (2010)/Inception.mkv",
        "/media/movies/Inception (2010)/Inception.en.srt",
    ]


def test_bazarr_extractor_handles_sidecar_only_payload() -> None:
    """Some older Bazarr custom-notification configs only send the
    sidecar. The extractor must still work — anchoring on the
    sidecar means the folder-scoped scan walks the same directory
    the video lives in."""
    event, paths = _extract_bazarr(
        {
            "notification": "upgrade",
            "subtitles": "/media/tv/Show/S01/episode.eng.srt",
        }
    )
    assert event == "upgrade"
    assert paths == ["/media/tv/Show/S01/episode.eng.srt"]


def test_bazarr_extractor_emits_empty_when_no_paths() -> None:
    """If Bazarr fires a notification without a path (test ping,
    misconfigured template), the extractor returns an empty list
    so the dispatcher's "ignored if no paths" branch kicks in."""
    event, paths = _extract_bazarr({"event": "download"})
    assert event == "download"
    assert paths == []


@pytest.mark.parametrize(
    "event",
    ["download", "upgrade", "manual", "upload", "score"],
)
def test_bazarr_events_map_to_reprobe(event: str) -> None:
    """Every Bazarr subtitle event we recognise maps to reprobe.
    A "remove subtitle" event is intentionally absent — the
    sidecar disappearing doesn't make the video orphaned, and
    we don't model individual subtitle rows."""
    assert _ACTIONS[("bazarr", event)] == "reprobe"


def test_bazarr_is_registered_as_an_extractor() -> None:
    """The dispatcher's main loop fetches an extractor by kind.
    Without this registration the bazarr kind would log a
    'unknown_kind' warning and ignore the payload."""
    assert "bazarr" in _EXTRACTORS
    assert _EXTRACTORS["bazarr"] is _extract_bazarr
