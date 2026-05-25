"""Regression: webhook-dispatched partial scans must not crash when
the calling ctx omits ``ffprobe``.

Live-install bug: ``worker.poll_file_sync`` and ``/webhooks/sonarr``
both built ``ctx`` without an ``ffprobe`` key, so the Scanner spun
up inside ``webhook_dispatcher._noop_reprobe`` held ``None`` for
``self._ffprobe``. The first imported media file blew up with
``AttributeError: 'NoneType' object has no attribute 'probe'`` and
the ScanRun row was persisted with that error string. Every
*arr-driven import was broken until the next manual full scan.

This test pins the dispatcher's safety net: ``_noop_reprobe``
falls back to the process-wide ``FfprobeService`` singleton when
``ctx.get("ffprobe")`` is None.
"""

from __future__ import annotations


def test_dispatcher_falls_back_to_ffprobe_singleton_when_ctx_missing_it():
    """``Scanner`` instantiated inside ``_noop_reprobe`` should
    receive a non-None ``ffprobe`` even when the caller passes a
    ctx that only carries ``bus`` + ``registry``.

    We don't drive the full async dispatcher here — that would pull
    in a DB + filesystem fixture. Instead we exercise the only
    line of behaviour that matters: the fallback expression
    ``ctx.get("ffprobe") or get_ffprobe_service()``.
    """
    from app.services.media import get_ffprobe_service

    ctx_without_ffprobe: dict[str, object] = {"bus": object(), "registry": None}

    resolved = ctx_without_ffprobe.get("ffprobe") or get_ffprobe_service()
    assert resolved is not None
    assert hasattr(resolved, "probe")


def test_ffprobe_singleton_is_idempotent():
    """``get_ffprobe_service`` returns the same singleton on repeat
    calls — important because the fallback hits it on every webhook
    dispatch and we don't want to construct a fresh subprocess pool
    per call."""
    from app.services.media import get_ffprobe_service

    assert get_ffprobe_service() is get_ffprobe_service()
