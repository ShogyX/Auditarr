"""Stage 08 (v1.7) — Tdarr provider transcode hand-off.

Plan §458:
    Mock the Tdarr API; queue an item with ``routing_target="tdarr"``;
    assert the worker calls the right endpoint with the right body,
    transitions to ``routed``, and ``poll_routed_transcodes`` moves
    it to ``completed`` when Tdarr reports done.

This file covers the PROVIDER side: the right HTTP calls go to
Tdarr with the right body shapes, response payloads are parsed
correctly, and provider-state values map to Auditarr's enum
faithfully. The WORKER side (queue → submit → poll → complete)
lives in ``test_worker_tdarr_handoff_stage08.py`` (built after
Stage 08 Layer 6).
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
from plugins.tdarr.backend import TdarrProvider, _TDARR_STATE_TO_AUDITARR


# ── Helpers ────────────────────────────────────────────────────


def _provider() -> TdarrProvider:
    return TdarrProvider(log=None)


def _config(base_url: str = "http://tdarr.test:8265") -> IntegrationConfig:
    return IntegrationConfig(
        integration_id="ig-1",
        name="tdarr-1",
        kind="tdarr",
        options={"base_url": base_url, "verify_ssl": False},
        secrets={},
    )


def _job_spec(**overrides: Any) -> TranscodeJobSpec:
    defaults = dict(
        item_id="opt-item-1",
        input_path="/media/Movies/example.mkv",
        transcode_scope="video_and_audio",
        video_codec="libx265",
        audio_codec="copy",
        container="mkv",
        metadata={"provider_profile_id": "Tdarr_Plugin_henk_h265"},
    )
    defaults.update(overrides)
    return TranscodeJobSpec(**defaults)  # type: ignore[arg-type]


class _MockTransport(httpx.AsyncBaseTransport):
    """Capture outgoing requests + serve scripted responses."""

    def __init__(self, handlers: list[tuple[str, Any]]) -> None:
        # Each handler: (url_path_substring, response_factory)
        # response_factory may be a callable(request) -> httpx.Response
        # or a static httpx.Response.
        self._handlers = handlers
        self.requests: list[httpx.Request] = []

    async def handle_async_request(
        self, request: httpx.Request
    ) -> httpx.Response:
        self.requests.append(request)
        for pat, fac in self._handlers:
            if pat in str(request.url):
                if callable(fac):
                    return fac(request)
                return fac
        return httpx.Response(404, content=b'{"error":"unhandled"}')


def _install_transport(
    monkeypatch: pytest.MonkeyPatch, transport: _MockTransport
) -> None:
    """Replace httpx.AsyncClient with one that uses our transport."""
    real_client = httpx.AsyncClient

    def _patched(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr("plugins.tdarr.backend.httpx.AsyncClient", _patched)


# ── State mapping ──────────────────────────────────────────────


def test_state_map_covers_documented_tdarr_stages() -> None:
    """Pin the documented Tdarr ``transcodeStage`` strings explicitly so
    a future change can't silently re-route a terminal state."""
    assert _TDARR_STATE_TO_AUDITARR["currently processing"] == "running"
    assert _TDARR_STATE_TO_AUDITARR["transcode success"] == "completed"
    assert _TDARR_STATE_TO_AUDITARR["transcode error"] == "failed"
    assert _TDARR_STATE_TO_AUDITARR["queued"] == "pending"
    assert _TDARR_STATE_TO_AUDITARR[""] == "pending"


# ── submit_transcode_job ───────────────────────────────────────


@pytest.mark.asyncio
async def test_submit_rejects_when_no_provider_profile_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No plugin id picked → ``rejected`` with the documented
    operator-guidance message (plan §437)."""
    # No HTTP should happen.
    transport = _MockTransport([])
    _install_transport(monkeypatch, transport)

    result = await _provider().submit_transcode_job(
        _config(),
        _job_spec(metadata={}),  # no provider_profile_id
    )
    assert result.status == "rejected"
    assert result.detail is not None
    assert "plugin" in result.detail.lower()
    assert transport.requests == []


@pytest.mark.asyncio
async def test_submit_rejects_when_provider_profile_id_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport([])
    _install_transport(monkeypatch, transport)

    result = await _provider().submit_transcode_job(
        _config(),
        _job_spec(metadata={"provider_profile_id": ""}),
    )
    assert result.status == "rejected"


def _cruddb_handler_for(
    getById_response: dict | None,
    *,
    update_status: int = 200,
) -> Any:
    """Builds a handler that distinguishes the two cruddb calls the
    new submit_transcode_job makes: getById (existence probe) and
    update (mark as Transcode). Tests pass ``getById_response=None``
    for the row-missing case (Tdarr hasn't scanned the file yet)."""

    def handler(request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content)
        except ValueError:
            return httpx.Response(400, content=b"bad body")
        mode = body.get("data", {}).get("mode")
        if mode == "getById":
            if getById_response is None:
                return httpx.Response(200, content=b"{}")
            return httpx.Response(
                200, content=json.dumps(getById_response).encode()
            )
        if mode == "update":
            return httpx.Response(update_status, content=b"")
        return httpx.Response(400, content=b"unexpected mode")

    return handler


@pytest.mark.asyncio
async def test_submit_updates_existing_filejsondb_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Happy path: provider GETs the existing FileJSONDB row by
    file path, then UPDATEs it to set TranscodeDecisionMaker=
    Transcode + the operator-picked plugin. The pre-PR insert
    shape created an orphan row Tdarr's workers ignored; the
    update shape flips the existing scanner-populated row into the
    transcode queue."""
    tdarr_path = "/media/Movies/example.mkv"
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                _cruddb_handler_for(
                    {"_id": tdarr_path, "file": tdarr_path}
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "accepted"
    # upstream_job_id is the file path — FileJSONDB's primary key,
    # what get_transcode_job_status queries to poll status.
    assert result.upstream_job_id == tdarr_path

    # Two requests: the existence probe + the queue flip.
    assert len(transport.requests) == 2
    probe = json.loads(transport.requests[0].content)["data"]
    assert probe["collection"] == "FileJSONDB"
    assert probe["mode"] == "getById"
    assert probe["docID"] == tdarr_path

    update = json.loads(transport.requests[1].content)["data"]
    assert update["collection"] == "FileJSONDB"
    assert update["mode"] == "update"
    assert update["docID"] == tdarr_path
    obj = update["obj"]
    # The fields that actually drive Tdarr's transcode queue.
    assert obj["TranscodeDecisionMaker"] == "Transcode"
    assert obj["transcodeChosenPlugin"] == "Tdarr_Plugin_henk_h265"
    # ``bumped`` pushes the file to the front of Tdarr's queue.
    # ``holdUntil`` is only cleared when the existing row has an
    # active operator-imposed hold — otherwise we'd silently
    # un-pause rows the operator paused in Tdarr's UI. The fixture
    # row has no active hold (holdUntil=0 in seed), so the obj
    # should NOT contain a holdUntil reset.
    assert obj["bumped"] is True
    assert "holdUntil" not in obj
    # Auditarr correlation metadata is preserved on the row.
    assert obj["auditarr_item_id"] == "opt-item-1"
    assert obj["auditarr_transcode_scope"] == "video_and_audio"


@pytest.mark.asyncio
async def test_submit_rejects_when_file_not_in_filejsondb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tdarr only processes files its own library scanner indexed.
    If the file isn't in FileJSONDB, no amount of update will queue
    it — surface an actionable rejection so the operator turns on
    ``processLibrary`` or fixes path_mappings, rather than letting
    Auditarr show ``routed`` forever."""
    transport = _MockTransport(
        [("/api/v2/cruddb", _cruddb_handler_for(None))],
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "rejected"
    assert result.detail is not None
    detail = result.detail.lower()
    assert "filejsondb" in detail
    assert "path_mappings" in detail or "processlibrary" in detail


@pytest.mark.asyncio
async def test_submit_applies_path_mappings_inverse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When path_mappings is configured, the docID for both the
    getById probe and the update call is the *Tdarr-side* path —
    so operators with mismatched mount points (Auditarr sees
    ``/home/me/media``, Tdarr sees ``/srv/media``) get the right
    row updated rather than a 404."""
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                _cruddb_handler_for(
                    {"_id": "/srv/media/Movies/example.mkv"}
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)

    config = IntegrationConfig(
        integration_id="ig-tdarr",
        name="tdarr-1",
        kind="tdarr",
        options={
            "base_url": "http://tdarr.test:8265",
            "verify_ssl": False,
            "path_mappings": [
                {"from": "/srv/media", "to": "/home/me/media"},
            ],
        },
        secrets={},
    )
    spec = _job_spec(input_path="/home/me/media/Movies/example.mkv")
    result = await _provider().submit_transcode_job(config, spec)
    assert result.status == "accepted"
    assert result.upstream_job_id == "/srv/media/Movies/example.mkv"
    for req in transport.requests:
        data = json.loads(req.content)["data"]
        assert data["docID"] == "/srv/media/Movies/example.mkv"


@pytest.mark.asyncio
async def test_submit_handles_http_error_as_error_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Network / 5xx → ``status="error"`` (worker will re-enqueue)."""
    transport = _MockTransport(
        [("/api/v2/cruddb", httpx.Response(503, content=b"down"))],
    )
    _install_transport(monkeypatch, transport)
    result = await _provider().submit_transcode_job(_config(), _job_spec())
    assert result.status == "error"
    assert result.detail is not None


# ── list_transcode_profiles ────────────────────────────────────



@pytest.mark.asyncio
async def test_list_profiles_queries_pluginsjsondb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v1.9 audit fix (OP-13): Tdarr enumeration queries
    PluginsJSONDB AND FlowsJSONDB. Plugins entries return
    unsuffixed; the test pins this for plugins-only responses
    (FlowsJSONDB returns empty)."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        collection = body["data"]["collection"]
        if collection == "PluginsJSONDB":
            return httpx.Response(
                200,
                content=json.dumps(
                    [
                        {
                            "id": "Tdarr_Plugin_henk_h265",
                            "Name": "henk: convert to h265",
                            "Description": "Re-encode using x265.",
                            "Type": "Video",
                            "Stage": "Pre-processing",
                        },
                        {
                            "id": "Tdarr_Plugin_Migz_remove_subs",
                            "Name": "Migz: remove subs",
                            "Description": "Strip subtitle streams.",
                            "Type": "Video",
                            "Stage": "Pre-processing",
                        },
                    ]
                ).encode(),
            )
        # FlowsJSONDB empty in this test.
        return httpx.Response(200, content=b"[]")

    transport = _MockTransport([("/api/v2/cruddb", handler)])
    _install_transport(monkeypatch, transport)

    profiles = await _provider().list_transcode_profiles(_config())

    # Both collections were queried.
    request_bodies = [json.loads(r.content) for r in transport.requests]
    collections_queried = {b["data"]["collection"] for b in request_bodies}
    assert collections_queried == {"PluginsJSONDB", "FlowsJSONDB"}

    assert len(profiles) == 2
    assert profiles[0].id == "Tdarr_Plugin_henk_h265"
    assert profiles[0].name == "henk: convert to h265"
    assert profiles[0].description == "Re-encode using x265."
    assert profiles[0].metadata["Type"] == "Video"


@pytest.mark.asyncio
async def test_list_profiles_includes_flows_with_suffix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v1.9 audit fix (OP-13): newer Tdarr builds use flows
    instead of plugins. FlowsJSONDB entries render in the picker
    with a "(flow)" suffix so operators see the source."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        collection = body["data"]["collection"]
        if collection == "FlowsJSONDB":
            return httpx.Response(
                200,
                content=json.dumps(
                    [
                        {
                            "id": "flow-abc",
                            "Name": "My HEVC Flow",
                            "Description": "Multi-step transcode.",
                        }
                    ]
                ).encode(),
            )
        return httpx.Response(200, content=b"[]")

    transport = _MockTransport([("/api/v2/cruddb", handler)])
    _install_transport(monkeypatch, transport)
    profiles = await _provider().list_transcode_profiles(_config())
    assert len(profiles) == 1
    assert profiles[0].id == "flow-abc"
    assert profiles[0].name == "My HEVC Flow (flow)"


@pytest.mark.asyncio
async def test_list_profiles_handles_wrapped_data_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v1.9 audit fix (OP-13): some Tdarr builds wrap responses
    in {"data": [...]}. The parser must handle both wrapped and
    bare-list shapes."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["data"]["collection"] == "PluginsJSONDB":
            return httpx.Response(
                200,
                content=json.dumps(
                    {"data": [{"id": "p1", "Name": "P1"}]}
                ).encode(),
            )
        return httpx.Response(200, content=b"[]")

    transport = _MockTransport([("/api/v2/cruddb", handler)])
    _install_transport(monkeypatch, transport)
    profiles = await _provider().list_transcode_profiles(_config())
    assert len(profiles) == 1
    assert profiles[0].id == "p1"


@pytest.mark.asyncio
async def test_list_profiles_returns_empty_on_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both collection queries failing → empty list. Operator
    sees "no profiles available" instead of a hard error."""
    transport = _MockTransport(
        [("/api/v2/cruddb", httpx.Response(503, content=b"down"))],
    )
    _install_transport(monkeypatch, transport)
    profiles = await _provider().list_transcode_profiles(_config())
    assert profiles == []


@pytest.mark.asyncio
async def test_list_profiles_skips_entries_without_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["data"]["collection"] == "PluginsJSONDB":
            return httpx.Response(
                200,
                content=json.dumps(
                    [
                        {"id": "a", "Name": "A"},
                        {"Name": "no-id"},
                        "not-a-dict",
                    ]
                ).encode(),
            )
        return httpx.Response(200, content=b"[]")

    transport = _MockTransport([("/api/v2/cruddb", handler)])
    _install_transport(monkeypatch, transport)
    profiles = await _provider().list_transcode_profiles(_config())
    assert len(profiles) == 1
    assert profiles[0].id == "a"


# ── get_transcode_job_status ───────────────────────────────────


@pytest.mark.asyncio
async def test_status_maps_currently_processing_to_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "_id": "tdarr-1",
                            "transcodeStage": "Currently processing",
                            "transcodePercent": 35,
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(
        _config(), "tdarr-1"
    )
    assert status.status == "running"
    assert status.progress_pct == 35

    # Right query parameters.
    body = json.loads(transport.requests[0].content)
    assert body["data"]["collection"] == "FileJSONDB"
    assert body["data"]["mode"] == "getById"
    assert body["data"]["docID"] == "tdarr-1"


@pytest.mark.asyncio
async def test_status_maps_transcode_success_to_completed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "_id": "tdarr-1",
                            "transcodeStage": "Transcode success",
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(_config(), "tdarr-1")
    assert status.status == "completed"


@pytest.mark.asyncio
async def test_status_maps_transcode_error_to_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "_id": "tdarr-1",
                            "transcodeStage": "Transcode error",
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(_config(), "tdarr-1")
    assert status.status == "failed"


@pytest.mark.asyncio
async def test_status_unknown_stage_returns_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tdarr can report any string here; unknown maps to "unknown"
    so the worker keeps polling rather than guessing terminal."""
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "_id": "tdarr-1",
                            "transcodeStage": "Some Future Stage",
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(_config(), "tdarr-1")
    assert status.status == "unknown"


@pytest.mark.asyncio
async def test_status_http_error_returns_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transport errors flow through as ``unknown`` — the worker
    keeps polling and the next tick may succeed."""
    transport = _MockTransport(
        [("/api/v2/cruddb", httpx.Response(503, content=b"down"))],
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(_config(), "tdarr-1")
    assert status.status == "unknown"
    assert status.detail is not None


@pytest.mark.asyncio
async def test_status_handles_wrapped_docs_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {"docs": [{"_id": "tdarr-1", "transcodeStage": "queued"}]}
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(_config(), "tdarr-1")
    assert status.status == "pending"


@pytest.mark.asyncio
async def test_status_clamps_progress_to_0_100(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = _MockTransport(
        [
            (
                "/api/v2/cruddb",
                httpx.Response(
                    200,
                    content=json.dumps(
                        {
                            "_id": "tdarr-1",
                            "transcodeStage": "Currently processing",
                            "transcodePercent": 250,  # out of range
                        }
                    ).encode(),
                ),
            ),
        ]
    )
    _install_transport(monkeypatch, transport)
    status = await _provider().get_transcode_job_status(_config(), "tdarr-1")
    assert status.progress_pct == 100
