"""Stage 08 (v1.7) — Plex transcode hand-off endpoint shape.

Plan §459:
    Mock the Plex endpoint; assert the body shape matches the
    documented endpoint contract.

Addendum B.6:
    The supported endpoint is
    ``/library/optimize?itemKey=/library/metadata/{ratingKey}`` with body params
    ``targetTagID`` (1=Original, 2=Mobile, 3=TV) and
    ``videoQuality`` / ``videoResolution``. Smart playlists at
    ``/playlists/all?playlistType=video&smart=1``. The
    implementer does NOT invent or guess endpoints.

This file pins the request shapes for all three Stage 08 Plex
methods plus the smart-playlist enumeration, and ensures the
implementation never strays beyond the addendum's whitelisted
endpoints.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.integrations.types import (
    IntegrationConfig,
    TranscodeJobSpec,
)
from plugins.plex.backend import PLEX_BUILTIN_TARGETS, PlexProvider


# ── Helpers ────────────────────────────────────────────────────


def _provider() -> PlexProvider:
    return PlexProvider(log=None)


def _config(base_url: str = "http://plex.test:32400") -> IntegrationConfig:
    return IntegrationConfig(
        integration_id="ig-plex",
        name="plex-1",
        kind="plex",
        options={"base_url": base_url, "verify_ssl": False},
        secrets={"token": "test-token"},
    )


def _job_spec(**overrides: Any) -> TranscodeJobSpec:
    defaults = dict(
        item_id="opt-1",
        input_path="/movies/example.mkv",
        transcode_scope="video_and_audio",
        video_codec="libx265",
        audio_codec="copy",
        container="mkv",
        metadata={
            "ratingKey": "12345",
            "provider_profile_id": "2",  # Mobile
        },
    )
    defaults.update(overrides)
    return TranscodeJobSpec(**defaults)  # type: ignore[arg-type]


class _MockTransport(httpx.AsyncBaseTransport):
    def __init__(self, handlers: list[tuple[str, Any]]) -> None:
        self._handlers = handlers
        self.requests: list[httpx.Request] = []

    async def handle_async_request(
        self, request: httpx.Request
    ) -> httpx.Response:
        self.requests.append(request)
        for pat, fac in self._handlers:
            if pat in str(request.url.path):
                if callable(fac):
                    return fac(request)
                return fac
        return httpx.Response(404, content=b'{"error":"unhandled"}')


def _install_transport(
    monkeypatch: pytest.MonkeyPatch, transport: _MockTransport
) -> None:
    real_client = httpx.AsyncClient

    def _patched(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr("plugins.plex.backend.httpx.AsyncClient", _patched)



# Plex 1.40 removed the per-item Optimize Versions endpoint. The
# provider version-probes via ``/identity`` before submitting and
# routes 1.40+ through the PlayQueueGenerator API. For tests that
# exercise the LEGACY submit path we mock /identity with a
# pre-1.40 version so the code reaches
# ``PUT /library/metadata/{rk}/optimize``. The 1.40+ generator
# tests use ``_pms_140_identity_handler()``.
_LEGACY_VERSION_PAYLOAD = json.dumps(
    {"MediaContainer": {"version": "1.39.2.10000-pretend-legacy"}}
).encode()


def _identity_handler(
    version_payload: bytes = _LEGACY_VERSION_PAYLOAD,
) -> tuple[str, httpx.Response]:
    return ("/identity", httpx.Response(200, content=version_payload))


def _pms_140_identity_handler() -> tuple[str, httpx.Response]:
    return (
        "/identity",
        httpx.Response(
            200,
            content=json.dumps(
                {"MediaContainer": {"version": "1.43.2.10687-563d026ea"}}
            ).encode(),
        ),
    )


# ── Built-in target constants pinned ───────────────────────────


def test_builtin_targets_match_addendum_B6() -> None:
    """Addendum B.6 specifies these exact IDs and names. Pin them
    so a typo can't break Plex's documented contract."""
    ids = {t[0] for t in PLEX_BUILTIN_TARGETS}
    assert ids == {"1", "2", "3"}
    names = {t[1] for t in PLEX_BUILTIN_TARGETS}
    assert names == {"Original Quality", "Mobile", "TV"}


# ── submit_transcode_job ───────────────────────────────────────


@pytest.mark.asyncio
async def test_submit_rejects_when_auto_lookup_cannot_find_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stage 08 (v1.7) — when no ratingKey is supplied, the
    provider auto-resolves it by walking Plex's library sections
    and matching on ``Media.Part.file``. When no match is found
    (operator hasn't configured path_mappings correctly, or the
    file isn't in Plex at all), submission is rejected with an
    operator-actionable message pointing at path_mappings."""
    # No video sections returned → auto-lookup fails fast.
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/sections",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {"MediaContainer": {"Directory": []}}
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(
        _config(),
        _job_spec(metadata={"provider_profile_id": "2"}),
    )
    assert result.status == "rejected"
    assert "auto-lookup" in (result.detail or "").lower()
    assert "path_mappings" in (result.detail or "")
    # The provider DID call /library/sections (that's the
    # documented endpoint for the lookup) but did NOT hit the
    # optimize endpoint, because the lookup failed first.
    paths_called = {r.url.path for r in transport.requests}
    assert "/library/sections" in paths_called
    assert "/library/metadata/12345/optimize" not in paths_called


@pytest.mark.asyncio
async def test_submit_rejects_without_provider_profile_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport([])
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(
        _config(),
        _job_spec(metadata={"ratingKey": "12345"}),
    )
    assert result.status == "rejected"
    assert "target" in (result.detail or "").lower()


@pytest.mark.asyncio
async def test_submit_calls_documented_optimize_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PMS < 1.40 legacy path: ``PUT /library/metadata/{rk}/
    optimize?targetTagID=N``. Pin the URL + key params explicitly
    so a regression can't silently re-point us at the wrong
    endpoint (e.g. ``/library/optimize``, which is the DB-vacuum
    handler — that re-pointing was the symptom of PR #64's
    misfix and the user-visible "optimize triggered database
    optimization" bug)."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "accepted"

    paths = [r.url.path for r in transport.requests]
    assert "/identity" in paths
    assert "/library/metadata/12345/optimize" in paths
    # Never the DB-vacuum endpoint.
    assert "/library/optimize" not in paths

    optimize_reqs = [
        r for r in transport.requests
        if r.url.path == "/library/metadata/12345/optimize"
    ]
    assert len(optimize_reqs) == 1
    req = optimize_reqs[0]
    assert req.method == "PUT"
    assert req.url.params["targetTagID"] == "2"
    assert req.url.params["async"] == "1"
    assert "X-Plex-Token" in req.headers


@pytest.mark.asyncio
async def test_submit_forwards_video_quality_and_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``videoQuality`` and ``videoResolution`` overrides pass
    through to the legacy optimize endpoint as documented in
    addendum B.6."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    spec = _job_spec(
        metadata={
            "ratingKey": "12345",
            "provider_profile_id": "2",
            "video_quality": "90",
            "video_resolution": "1920x1080",
        }
    )
    await _provider().submit_transcode_job(_config(), spec)

    optimize_reqs = [
        r for r in transport.requests
        if r.url.path == "/library/metadata/12345/optimize"
    ]
    assert len(optimize_reqs) == 1
    req = optimize_reqs[0]
    assert req.url.params["videoQuality"] == "90"
    assert req.url.params["videoResolution"] == "1920x1080"


@pytest.mark.asyncio
async def test_submit_returns_synthetic_job_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plex's optimize endpoint doesn't return a job id, so we
    synthesize ``plex:<ratingKey>:<targetID>`` for poller use."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.upstream_job_id == "plex:12345:2"


@pytest.mark.asyncio
async def test_submit_handles_4xx_5xx_as_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(401, content=b"unauthorized"),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "error"
    assert "401" in (result.detail or "")


@pytest.mark.asyncio
async def test_submit_returns_rejected_for_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LOG-AUDIT-2: a 403 is a permanent failure (token lacks the
    manage claim, server forbids the operation). Must map to
    ``rejected`` so the worker doesn't retry forever."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(403, content=b"forbidden"),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "rejected"
    assert "403" in (result.detail or "")


@pytest.mark.asyncio
async def test_submit_returns_rejected_for_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LOG-AUDIT-2: a 404 means the ratingKey doesn't exist on this
    Plex server (operator pinned a stale ID, item was deleted, etc.).
    Permanent — ``rejected`` — so the worker fails the item terminally
    and the operator sees an actionable error rather than retry spam."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(404, content=b"not found"),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "rejected"
    assert "404" in (result.detail or "")


# ── PMS 1.40+ PlayQueueGenerator submit path ───────────────────


def _section_meta_handler(rk: str = "12345", section_uuid: str = "aaa", section_id: int = 7):
    """Mock ``/library/metadata/{rk}`` returning the library section
    UUID + id, which the provider needs to build the URI."""
    return (
        f"/library/metadata/{rk}",
        httpx.Response(
            200,
            content=json.dumps({
                "MediaContainer": {
                    "librarySectionUUID": section_uuid,
                    "librarySectionID": section_id,
                    "Metadata": [{"ratingKey": rk}],
                }
            }).encode(),
        ),
    )


def _bpl_handler(bpl_id: int = 3369):
    """Mock ``/playlists?type=42`` returning the Background
    Processing playlist key Plex uses to hold conversion
    generators."""
    return (
        "/playlists",
        httpx.Response(
            200,
            content=json.dumps({
                "MediaContainer": {
                    "size": 1,
                    "Metadata": [{
                        "ratingKey": str(bpl_id),
                        "key": f"/playlists/{bpl_id}/items",
                        "title": "Background Processing List",
                        "playlistType": "backgroundProcessing",
                    }],
                }
            }).encode(),
        ),
    )


def _tags_handler():
    """Mock ``/library/tags?type=42`` returning the per-server
    media-processing-target tag ids. Mobile=1, TV=2, Original=3
    matches every Plex install I've seen but the provider
    discovers them dynamically rather than hardcoding."""
    return (
        "/library/tags",
        httpx.Response(
            200,
            content=json.dumps({
                "MediaContainer": {
                    "Tag": [
                        {"id": 1, "tag": "Optimized for Mobile"},
                        {"id": 2, "tag": "Optimized for TV"},
                        {"id": 3, "tag": "Original Quality"},
                    ]
                }
            }).encode(),
        ),
    )


def _generators_handler(bpl_id: int = 3369, generator_id: int | None = 211, uri: str | None = None):
    """Mock ``/playlists/{bpl}/generators`` returning a recently
    created generator that matches the submission URI. The provider
    reads this AFTER PUTting to find the auto-assigned generator id."""
    gens: list[dict[str, Any]] = []
    if generator_id is not None:
        gens.append({
            "id": generator_id,
            "playlistID": bpl_id,
            "uri": uri or "",
            "type": 42,
        })
    return (
        f"/playlists/{bpl_id}/generators",
        httpx.Response(
            200,
            content=json.dumps(
                {"MediaContainer": {"size": len(gens), "PlayQueueGenerator": gens}}
            ).encode(),
        ),
    )


def _put_items_handler(bpl_id: int = 3369):
    """Mock the actual submit endpoint
    ``PUT /playlists/{bpl}/items``. Plex returns 200 with the
    BPL's metadata when accepted."""
    return (
        f"/playlists/{bpl_id}/items",
        httpx.Response(
            200,
            content=json.dumps({
                "MediaContainer": {
                    "Metadata": [{"ratingKey": str(bpl_id)}],
                }
            }).encode(),
        ),
    )


@pytest.mark.asyncio
async def test_submit_on_pms_1_40_plus_uses_play_queue_generator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PMS 1.40+ removed the legacy per-item ``/library/metadata/
    {rk}/optimize`` endpoint but kept the underlying Optimizer
    subsystem alive — driven by the PlayQueueGenerator API used
    by Plex's mobile sync. The provider version-probes via
    ``/identity``, sees 1.40+, and routes the submission through
    ``PUT /playlists/{bpl}/items?Item[type]=42&...`` with the
    ``library://<sectionUUID>/item/<urlencoded>`` URI shape.

    Pins everything that's load-bearing for the 1.40+ path:
    the version probe runs, the BPL is looked up dynamically,
    the section UUID is read from the metadata endpoint, the
    target tag id is resolved from /library/tags?type=42, and
    the submit URL never falls back to ``/library/optimize``
    (which is the DB vacuum)."""
    # v1.10 — the URI is built RAW now and urlencode at the
    # send site does the single-pass encoding. Prior code double-
    # encoded ``%`` -> ``%25``. The mock generator-list endpoint
    # returns the raw form here so the URI-equality fallback in
    # the correlator can match. (The primary match is by the
    # correlation token embedded in Item[title], but that token
    # is generated at submit time inside the provider; the mock
    # falls through to the URI-equality path which is the same
    # behavior real PMS exhibits on builds that don't echo
    # titles into the generator listing.)
    uri = "library://aaa/item//library/metadata/12345"
    # Handler ordering matters: the mock walks the list and
    # returns the first ``pat in path`` substring match. The
    # generators / items endpoints both have ``/playlists`` in
    # them, so we sort more-specific patterns FIRST and let
    # ``/playlists`` (the BPL list endpoint) fall through last.
    transport = _MockTransport(
        [
            _pms_140_identity_handler(),
            _section_meta_handler(),
            _tags_handler(),
            _generators_handler(uri=uri),       # /playlists/3369/generators
            _put_items_handler(),                # /playlists/3369/items
            _bpl_handler(),                      # /playlists?type=42 (general)
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())

    assert result.status == "accepted"
    assert result.upstream_job_id is not None
    assert result.upstream_job_id.startswith("plex-gen:")
    # plex-gen:<bpl_path>:<gen_id>:<rk>
    parts = result.upstream_job_id.split(":")
    assert parts[1] == "/playlists/3369"
    assert parts[2] == "211"
    assert parts[3] == "12345"

    paths = [r.url.path for r in transport.requests]
    # Critical regression guard: NEVER hits /library/optimize on
    # PMS 1.40+ (that triggers the database vacuum task).
    assert "/library/optimize" not in paths
    # All the version-detect + lookup steps fired.
    assert "/identity" in paths
    assert "/library/metadata/12345" in paths
    assert "/playlists" in paths
    assert "/library/tags" in paths
    # And the actual submit landed.
    put_reqs = [
        r for r in transport.requests
        if r.url.path == "/playlists/3369/items" and r.method == "PUT"
    ]
    assert len(put_reqs) == 1
    qs = put_reqs[0].url.params
    assert qs["Item[type]"] == "42"
    assert qs["Item[Location][uri]"] == (
        "library://aaa/item//library/metadata/12345"
    ) or qs["Item[Location][uri]"] == (
        "library://aaa/item/%2Flibrary%2Fmetadata%2F12345"
    )
    # v1.11 — the job spec sets ``provider_profile_id="2"`` which
    # PLEX_BUILTIN_TARGETS maps to the canonical label "Mobile".
    # The resolver name-matches against the per-server tag list and
    # picks "Optimized for Mobile" → tag id ``1`` on this server.
    # Pre-v1.11 the resolver did numeric match first and would have
    # returned id ``2`` here (which on a real PMS is TV, not Mobile)
    # — that was the bug routing every "Original Quality" pick to
    # Mobile on the live install.
    assert qs["Item[targetTagID]"] == "1"


@pytest.mark.asyncio
async def test_poll_on_pms_1_40_returns_running_when_state_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The poller reads
    ``/playlists/{bpl}/items/{gen}/items`` and watches the
    ``processingState`` field for terminal transitions. While
    ``pending`` (the initial state) or otherwise non-terminal,
    we report ``running`` with a progress estimate sourced from
    ``/transcode/sessions``.
    """
    items_handler = (
        "/playlists/3369/items/211/items",
        httpx.Response(
            200,
            content=json.dumps({
                "MediaContainer": {
                    "Metadata": [{"processingState": "pending", "ratingKey": "12345"}],
                }
            }).encode(),
        ),
    )
    sessions_handler = (
        "/transcode/sessions",
        httpx.Response(
            200,
            content=json.dumps({
                "MediaContainer": {
                    "TranscodeSession": [
                        {"context": "static", "progress": 42.5, "videoDecision": "transcode"}
                    ],
                }
            }).encode(),
        ),
    )
    transport = _MockTransport([items_handler, sessions_handler])
    _install_transport(monkeypatch, transport)

    status = await _provider().get_transcode_job_status(
        _config(), "plex-gen:/playlists/3369:211:12345"
    )
    assert status.status == "running"
    assert status.progress_pct == 42


@pytest.mark.asyncio
async def test_poll_on_pms_1_40_returns_completed_when_generator_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plex removes the generator from the BPL once the
    transcode finishes. We treat 404 on the items endpoint as
    the terminal "Plex finished it" signal."""
    transport = _MockTransport(
        [
            (
                "/playlists/3369/items/211/items",
                httpx.Response(404, content=b"not found"),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex-gen:/playlists/3369:211:12345"
    )
    assert status.status == "completed"


@pytest.mark.asyncio
async def test_poll_on_pms_1_40_returns_failed_when_state_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ``processingState=failed`` item is terminal as
    ``failed`` — Plex's worker hit an ffmpeg error and gave up;
    the operator needs to check PMS logs."""
    transport = _MockTransport(
        [
            (
                "/playlists/3369/items/211/items",
                httpx.Response(
                    200,
                    content=json.dumps({
                        "MediaContainer": {
                            "Metadata": [{"processingState": "failed", "ratingKey": "12345"}],
                        }
                    }).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex-gen:/playlists/3369:211:12345"
    )
    assert status.status == "failed"


@pytest.mark.asyncio
async def test_poll_surfaces_processing_error_inline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v1.11 — when Plex stamps a ``processingError`` on the
    generator item we surface that string in the status detail
    instead of telling the operator to grep PMS logs. This is the
    "bad metadata" symptom path: Plex couldn't read the file's
    HDR metadata for the chosen target and aborted.

    Also covers the case where Plex sets ``processingError``
    WITHOUT moving processingState to ``failed`` — we treat the
    error as terminal so the queue doesn't sit in ``running``
    forever waiting for a state Plex will never set."""
    transport = _MockTransport(
        [
            (
                "/playlists/3369/items/211/items",
                httpx.Response(
                    200,
                    content=json.dumps({
                        "MediaContainer": {
                            "Metadata": [{
                                # No processingState — Plex stamped the
                                # error but never moved past pending.
                                "ratingKey": "12345",
                                "processingError": "Bad metadata for transcode target",
                            }],
                        }
                    }).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex-gen:/playlists/3369:211:12345"
    )
    assert status.status == "failed"
    assert "Bad metadata for transcode target" in (status.detail or "")


@pytest.mark.asyncio
async def test_poll_failed_state_includes_processing_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Plex DOES move to ``processingState=failed`` AND has
    a ``processingError``, the error string is the operator-
    visible detail (instead of the generic "check the PMS logs"
    fallback)."""
    transport = _MockTransport(
        [
            (
                "/playlists/3369/items/211/items",
                httpx.Response(
                    200,
                    content=json.dumps({
                        "MediaContainer": {
                            "Metadata": [{
                                "processingState": "failed",
                                "ratingKey": "12345",
                                "processingError": "ffmpeg exited with status 1",
                            }],
                        }
                    }).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex-gen:/playlists/3369:211:12345"
    )
    assert status.status == "failed"
    assert "ffmpeg exited with status 1" in (status.detail or "")


def test_media_optimize_removed_version_check() -> None:
    """Pure-function pin on the version-comparison helper. The
    cliff is PMS 1.40 — 1.39 and earlier get the legacy
    per-item endpoint, 1.40+ get the PlayQueueGenerator path.
    Unknown / unparseable versions fail SAFE by routing through
    the 1.40+ path (better to try the live API than silently
    fire DB vacuum)."""
    from plugins.plex.backend import _media_optimize_removed

    assert _media_optimize_removed("1.39.2.10000-build") is False
    assert _media_optimize_removed("1.32.7") is False
    assert _media_optimize_removed("1.40.0.1") is True
    assert _media_optimize_removed("1.43.2.10687") is True
    assert _media_optimize_removed("2.0.0") is True
    assert _media_optimize_removed(None) is True
    assert _media_optimize_removed("") is True
    assert _media_optimize_removed("not-a-version") is True


def test_resolve_target_tag_id_name_first() -> None:
    """v1.11 — ``_resolve_target_tag_id`` resolves the
    builtin-label ids ("1"/"2"/"3") by NAME, not by numeric id.

    The original implementation did numeric match first, which
    silently routed every "Original Quality" pick to whatever
    happened to live at server tag id 1 — which on PMS 1.40+ is
    "Optimized for Mobile" by factory default. That's how DV5
    sources ended up handed to the Mobile profile and Plex
    rejected them with a "bad metadata" error.

    The new contract: "1" canonicalises to "Original Quality"
    via :data:`PLEX_BUILTIN_TARGETS`, name-matches against the
    tag list, and returns whatever id that name actually owns on
    this server. The numeric path stays as a fallback for
    smart-playlist ratingKeys (which are large per-server ids).
    """
    from plugins.plex.backend import _resolve_target_tag_id

    tags = [
        {"id": 1, "tag": "Optimized for Mobile"},
        {"id": 2, "tag": "Optimized for TV"},
        {"id": 3, "tag": "Original Quality"},
        {"id": 17, "tag": "Custom Smart-Playlist Target"},
    ]
    # Builtin label remap — picker-stored "1" means "Original
    # Quality" per PLEX_BUILTIN_TARGETS. Resolves by NAME against
    # the server's tags, so it returns whatever id "Original
    # Quality" lives at on this server (3 here), NOT a numeric id 1.
    assert _resolve_target_tag_id("1", tags) == 3
    # "2" → builtin "Mobile" → "Optimized for Mobile" (id 1 here).
    assert _resolve_target_tag_id("2", tags) == 1
    # "3" → builtin "TV" → "Optimized for TV" (id 2 here).
    assert _resolve_target_tag_id("3", tags) == 2
    # Free-form name match (exact + substring, case-insensitive).
    assert _resolve_target_tag_id("Mobile", tags) == 1
    assert _resolve_target_tag_id("mobile", tags) == 1
    assert _resolve_target_tag_id("Original Quality", tags) == 3
    assert _resolve_target_tag_id("smart-playlist", tags) == 17
    # Numeric fallback — used for smart-playlist ratingKeys that
    # aren't one of the three builtin labels. "17" isn't a
    # builtin, so we drop to the numeric path and find id 17.
    assert _resolve_target_tag_id("17", tags) == 17
    # No match — operator picked something that's not in the
    # discovered tag set on this server.
    assert _resolve_target_tag_id("Bogus", tags) is None
    assert _resolve_target_tag_id("99", tags) is None
    # Empty input.
    assert _resolve_target_tag_id("", tags) is None
    assert _resolve_target_tag_id("   ", tags) is None


def test_resolve_target_tag_id_falls_back_when_builtin_missing() -> None:
    """If a server has DISABLED the named builtin (rare — operator
    deleted the Mobile preset from Plex Settings), the canonical
    name won't match anything. The resolver then falls through to
    the numeric path so the operator at least has a chance — better
    to route to the numeric id we'd have used pre-fix than to fail
    submission outright."""
    from plugins.plex.backend import _resolve_target_tag_id

    # Only the smart-playlist target survives; the three builtins
    # are gone from this server.
    tags = [
        {"id": 17, "tag": "Custom Smart-Playlist Target"},
    ]
    # "1" → builtin "Original Quality" → no name match → numeric
    # path → no id=1 either → None. Caller surfaces the available
    # tags so the operator can pick something that exists.
    assert _resolve_target_tag_id("1", tags) is None
    # "17" still resolves through the numeric fallback.
    assert _resolve_target_tag_id("17", tags) == 17


# ── Auto-lookup of ratingKey from path ─────────────────────────


@pytest.mark.asyncio
async def test_submit_auto_resolves_ratingKey_when_not_supplied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stage 08 (v1.7) — operators don't have to pre-pin a
    ratingKey. The provider walks ``/library/sections`` + each
    section's ``/all`` until it finds a ``Media.Part.file`` that
    matches the Auditarr file path."""
    sections_payload = {
        "MediaContainer": {
            "Directory": [
                {"key": "1", "type": "movie", "title": "Movies"},
            ]
        }
    }
    section_all_payload = {
        "MediaContainer": {
            "Metadata": [
                {
                    "ratingKey": "99999",
                    "title": "Auto-resolved movie",
                    "Media": [
                        {
                            "Part": [
                                {"file": "/movies/example.mkv"},
                            ]
                        }
                    ],
                }
            ]
        }
    }
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/sections/1/all",
                httpx.Response(
                    200, content=json.dumps(section_all_payload).encode()
                ),
            ),
            (
                "/library/sections",
                httpx.Response(
                    200, content=json.dumps(sections_payload).encode()
                ),
            ),
            (
                "/library/metadata/99999/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    # job_spec carries an input_path but NO metadata.ratingKey.
    spec = _job_spec(
        metadata={"provider_profile_id": "2"},  # no ratingKey
    )
    result = await _provider().submit_transcode_job(_config(), spec)

    assert result.status == "accepted"
    assert result.upstream_job_id == "plex:99999:2"

    # The provider walked /library/sections, then the section
    # /all, then hit the optimize endpoint with the AUTO-RESOLVED
    # ratingKey (99999) — not the operator-supplied one.
    paths = [r.url.path for r in transport.requests]
    assert "/library/sections" in paths
    assert "/library/sections/1/all" in paths
    assert "/library/metadata/99999/optimize" in paths


@pytest.mark.asyncio
async def test_submit_auto_lookup_applies_path_mappings_inverse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the integration has ``path_mappings`` configured, the
    auto-lookup applies them in reverse (Auditarr-side path →
    Plex-side path) before matching ``Part.file``."""
    sections_payload = {
        "MediaContainer": {
            "Directory": [
                {"key": "1", "type": "movie", "title": "Movies"},
            ]
        }
    }
    # Plex sees the file at /plex/media/... while Auditarr sees
    # /home/me/media/... — the path_mapping rewrites between them.
    section_all_payload = {
        "MediaContainer": {
            "Metadata": [
                {
                    "ratingKey": "88888",
                    "Media": [
                        {
                            "Part": [
                                {"file": "/plex/media/Movies/example.mkv"},
                            ]
                        }
                    ],
                }
            ]
        }
    }
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/sections/1/all",
                httpx.Response(
                    200, content=json.dumps(section_all_payload).encode()
                ),
            ),
            (
                "/library/sections",
                httpx.Response(
                    200, content=json.dumps(sections_payload).encode()
                ),
            ),
            (
                "/library/metadata/88888/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    # Configure the integration with a path_mapping. The
    # ``from`` (src_prefix) is the Plex-side path, ``to``
    # (dst_prefix) is the Auditarr-side path.
    config = IntegrationConfig(
        integration_id="ig-plex",
        name="plex-1",
        kind="plex",
        options={
            "base_url": "http://plex.test:32400",
            "verify_ssl": False,
            "path_mappings": [
                {"from": "/plex/media", "to": "/home/me/media"},
            ],
        },
        secrets={"token": "test-token"},
    )

    spec = _job_spec(
        input_path="/home/me/media/Movies/example.mkv",
        metadata={"provider_profile_id": "2"},
    )
    result = await _provider().submit_transcode_job(config, spec)

    assert result.status == "accepted"
    assert result.upstream_job_id == "plex:88888:2"


@pytest.mark.asyncio
async def test_submit_auto_lookup_no_match_returns_actionable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Plex has a video section but no item matches the
    path, the rejection message names the path and points the
    operator at path_mappings."""
    sections_payload = {
        "MediaContainer": {
            "Directory": [{"key": "1", "type": "movie", "title": "Movies"}]
        }
    }
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/sections/1/all",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {"MediaContainer": {"Metadata": []}}
                    ).encode(),
                ),
            ),
            (
                "/library/sections",
                httpx.Response(
                    200, content=json.dumps(sections_payload).encode()
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    spec = _job_spec(
        input_path="/home/me/media/Movies/missing.mkv",
        metadata={"provider_profile_id": "2"},
    )
    result = await _provider().submit_transcode_job(_config(), spec)
    assert result.status == "rejected"
    assert "missing.mkv" in (result.detail or "")
    assert "path_mappings" in (result.detail or "")


@pytest.mark.asyncio
async def test_submit_explicit_ratingKey_bypasses_auto_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An operator-supplied ratingKey still works — auto-lookup
    is the fallback, not a replacement. The provider should NOT
    call /library/sections when ratingKey is supplied."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/library/metadata/12345/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "accepted"
    assert result.upstream_job_id == "plex:12345:2"
    paths = {r.url.path for r in transport.requests}
    assert "/library/sections" not in paths
    assert "/library/metadata/12345/optimize" in paths


@pytest.mark.asyncio
async def test_submit_auto_lookup_handles_section_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plex unreachable during section enumeration → rejected
    with the HTTP error surfaced (so the operator can diagnose)."""
    transport = _MockTransport(
        [("/library/sections", httpx.Response(503, content=b"down"))],
    )
    _install_transport(monkeypatch, transport)
    spec = _job_spec(metadata={"provider_profile_id": "2"})
    result = await _provider().submit_transcode_job(_config(), spec)
    assert result.status == "rejected"
    assert "section" in (result.detail or "").lower()


@pytest.mark.asyncio
async def test_submit_auto_lookup_walks_multiple_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The file may live in the second section enumerated; the
    provider keeps walking sections until it finds a match."""
    sections_payload = {
        "MediaContainer": {
            "Directory": [
                {"key": "1", "type": "movie", "title": "Movies"},
                {"key": "2", "type": "movie", "title": "4K"},
            ]
        }
    }
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                # Section 1 has no match.
                "/library/sections/1/all",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {"MediaContainer": {"Metadata": []}}
                    ).encode(),
                ),
            ),
            (
                # Section 2 has the file.
                "/library/sections/2/all",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "MediaContainer": {
                                "Metadata": [
                                    {
                                        "ratingKey": "77777",
                                        "Media": [
                                            {
                                                "Part": [
                                                    {"file": "/movies/example.mkv"}
                                                ]
                                            }
                                        ],
                                    }
                                ]
                            }
                        }
                    ).encode(),
                ),
            ),
            (
                "/library/sections",
                httpx.Response(
                    200, content=json.dumps(sections_payload).encode()
                ),
            ),
            (
                "/library/metadata/77777/optimize",
                httpx.Response(200, content=b""),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    spec = _job_spec(metadata={"provider_profile_id": "2"})
    result = await _provider().submit_transcode_job(_config(), spec)
    assert result.status == "accepted"
    assert result.upstream_job_id == "plex:77777:2"


# ── list_transcode_profiles ────────────────────────────────────


@pytest.mark.asyncio
async def test_list_profiles_always_includes_builtins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even when Plex's smart-playlist endpoint fails, the three
    built-in targets are always available."""
    transport = _MockTransport(
        [("/playlists/all", httpx.Response(500, content=b"err"))],
    )
    _install_transport(monkeypatch, transport)

    profiles = await _provider().list_transcode_profiles(_config())
    assert len(profiles) == 3
    ids = [p.id for p in profiles]
    assert ids == ["1", "2", "3"]
    # Each built-in carries the kind hint.
    for p in profiles:
        assert p.metadata.get("target_kind") == "builtin"


@pytest.mark.asyncio
async def test_list_profiles_uses_documented_smart_playlists_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Addendum B.6: ``/playlists/all?playlistType=video&smart=1``."""
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/playlists/all",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "MediaContainer": {
                                "Metadata": [
                                    {
                                        "ratingKey": "999",
                                        "title": "My HEVC Target",
                                        "summary": "Custom transcode.",
                                    },
                                ],
                            }
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    profiles = await _provider().list_transcode_profiles(_config())

    # Right endpoint + params.
    req = transport.requests[0]
    assert req.url.path == "/playlists/all"
    assert req.url.params["playlistType"] == "video"
    assert req.url.params["smart"] == "1"

    # 3 built-ins + 1 smart playlist.
    assert len(profiles) == 4
    smart = profiles[-1]
    assert smart.id == "999"
    assert smart.name == "My HEVC Target"
    assert smart.metadata["target_kind"] == "smart_playlist"


@pytest.mark.asyncio
async def test_list_profiles_handles_plex_xml_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Older Plex servers return XML; the provider tolerates both."""
    xml_body = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<MediaContainer size="1">'
        b'<Playlist ratingKey="888" title="XML Smart" />'
        b'</MediaContainer>'
    )
    transport = _MockTransport(
        [
            _identity_handler(),
            (
                "/playlists/all",
                httpx.Response(
                    200,
                    content=xml_body,
                    headers={"Content-Type": "application/xml"},
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    profiles = await _provider().list_transcode_profiles(_config())
    smart_ids = [p.id for p in profiles if p.metadata.get("target_kind") == "smart_playlist"]
    assert smart_ids == ["888"]


# ── get_transcode_job_status ───────────────────────────────────


@pytest.mark.asyncio
async def test_status_rejects_unrecognised_id_format() -> None:
    """The synthetic id is ``plex:<ratingKey>:<targetID>``; other
    shapes return ``unknown``."""
    status = await _provider().get_transcode_job_status(
        _config(), "tdarr-1234"
    )
    assert status.status == "unknown"
    assert "expected" in (status.detail or "").lower()


@pytest.mark.asyncio
async def test_status_returns_running_when_ratingKey_in_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plex queue contains the ratingKey → job still running."""
    transport = _MockTransport(
        [
            (
                "/library/optimize",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "MediaContainer": {
                                "Metadata": [
                                    {"sourceRatingKey": "12345"},
                                ]
                            }
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex:12345:2"
    )
    assert status.status == "running"


@pytest.mark.asyncio
async def test_status_returns_running_when_rating_key_nested_under_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plex's actual /library/optimize response nests the source
    ratingKey under ``Metadata[*].Item[*].ratingKey`` — that's the
    shape ``verify_optimization_started`` already walks. The
    pre-fix get_transcode_job_status only read the flat
    ``Metadata[*].sourceRatingKey`` which doesn't exist in the
    real payload, so routed items were marked completed on the
    first poll even while Plex was still transcoding them.
    """
    transport = _MockTransport(
        [
            (
                "/library/optimize",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "MediaContainer": {
                                "Metadata": [
                                    {
                                        "title": "Mobile job",
                                        "Item": [
                                            {"ratingKey": "12345"},
                                        ],
                                    }
                                ]
                            }
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex:12345:2"
    )
    assert status.status == "running"


@pytest.mark.asyncio
async def test_status_returns_completed_when_ratingKey_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ratingKey not in optimize queue → treated as completed.
    Detail mentions the cancel/complete ambiguity per the
    documented Plex behaviour."""
    transport = _MockTransport(
        [
            (
                "/library/optimize",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "MediaContainer": {
                                "Metadata": [
                                    {"sourceRatingKey": "99999"},
                                ]
                            }
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex:12345:2"
    )
    assert status.status == "completed"
    assert "cancel" in (status.detail or "").lower()


@pytest.mark.asyncio
async def test_status_http_error_returns_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [("/library/optimize", httpx.Response(503, content=b"down"))],
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "plex:12345:2"
    )
    assert status.status == "unknown"


@pytest.mark.asyncio
async def test_status_uses_documented_library_optimize_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pin the polling endpoint URL per addendum B.6 — the
    implementer must not invent endpoints."""
    transport = _MockTransport(
        [("/library/optimize", httpx.Response(200, content=b"{}"))],
    )
    _install_transport(monkeypatch, transport)
    await _provider().get_transcode_job_status(_config(), "plex:12345:2")
    assert len(transport.requests) == 1
    assert transport.requests[0].url.path == "/library/optimize"
