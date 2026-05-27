"""Plex integration plugin.

Talks to Plex through the official HTTP API only. Authentication is via
``X-Plex-Token``; the operator pastes one in on connect.

What ships in this version:
* ``healthcheck`` — pings ``/identity`` and reports server name + version.
* ``discover_libraries`` — enumerates ``/library/sections`` and reports
  movies / shows / artists sections as :class:`DiscoveredLibrary`. The
  ``Location`` element gives the on-disk root path which is what Auditarr
  needs to scan locally.
* ``sync_tags`` — Plex's tag system is per-item label metadata. We don't
  ship tag mirroring in 0.1.0; the method returns ``[]``. A later release
  can add it without breaking the SDK contract.
* ``fetch_playback_events`` (Stage 16) — pulls
  ``/status/sessions/history/all`` since the last cursor and classifies
  each entry as direct_play / direct_stream / transcode based on the
  ``Media``/``Part`` stream nodes.

Stage 08 (v1.7) added the third-party transcode hand-off surface,
constrained per addendum B.6 to the documented endpoint set:

* ``submit_transcode_job`` — PUT
  ``/library/metadata/{ratingKey}/optimize`` with the documented body
  params ``targetTagID`` (1=Original, 2=Mobile, 3=TV) and
  ``videoQuality`` / ``videoResolution``. When the job spec doesn't
  carry an explicit ``metadata.ratingKey``, the provider
  auto-resolves it from the file's path: ``path_mappings`` is
  applied in reverse (Auditarr→Plex direction), then Plex's library
  sections are walked to find the matching ``Media.Part.file``.
  This makes the hand-off automatic for the common case where
  Auditarr and Plex see the same file via consistent paths or a
  single path_mappings rule. ``metadata.provider_profile_id`` is
  still required — Plex can't guess between Original / Mobile /
  TV / smart-playlist targets; that's the operator's profile-level
  choice.
* ``list_transcode_profiles`` — GET
  ``/playlists/all?playlistType=video&smart=1`` enumerates the
  smart-playlist targets the operator created in Plex (plus the
  three built-in targets as synthetic entries).
* ``get_transcode_job_status`` — best-effort against
  ``/library/optimize``. Plex doesn't expose a clean per-job
  status; we look for the original ratingKey in the optimize
  queue. Absent = ``"completed"``; present = ``"running"``;
  HTTP error = ``"unknown"``.

The addendum is explicit: *the implementer does not invent or
guess endpoints*. If reality differs from this spec when wiring
against a real Plex, the implementer halts and documents.
"""

from __future__ import annotations

import datetime as _dt
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
# ``defusedxml`` rather than the stdlib ``xml.etree.ElementTree`` —
# the data we parse here comes from a Plex server over HTTP; while
# the operator nominally trusts that server, a compromised or MITM'd
# response could trigger billion-laughs / quadratic-blowup expansion
# in the stock parser. defusedxml is the drop-in hardened fork.
from defusedxml import ElementTree as ET

import httpx

from app.core.http import async_client
from app.core.logging import get_logger
from app.core.sse import is_reconnecting_event, stream_events
from app.integrations.path_mapping import (
    PATH_MAPPINGS_SCHEMA_FRAGMENT,
    parse_mappings,
    remap_path_inverse,
)
from app.integrations.types import (
    DiscoveredLibrary,
    HealthReport,
    IntegrationConfig,
    IntegrationProvider,
    JobSubmitResult,
    LivePlaybackDTO,
    PlaybackEventDTO,
    TagSync,
    TranscodeJobSpec,
    TranscodeJobStatus,
    TranscodeProfileSummary,
)
from app.plugins import Plugin, PluginContext

# Module-level logger used by the standalone parser helpers
# (``_plex_history_to_event`` / ``_plex_live_to_dto``). The
# ``PlexProvider`` methods themselves use the bound logger
# they receive at construction; helpers fall back to this one.
_module_log = get_logger("auditarr.plex.parser", category="playback")

# Stage 08 (v1.7): Plex's three built-in transcode targets per
# addendum B.6. The IDs are stable across Plex versions and are
# documented in the Plex optimization workflow. Smart playlists
# (custom operator-created transcode targets) are enumerated at
# runtime via ``/playlists?smart=1``.
PLEX_BUILTIN_TARGETS: tuple[tuple[str, str, str], ...] = (
    ("1", "Original Quality", "Plex's 'Optimized for Original Quality' target."),
    ("2", "Mobile", "Plex's 'Optimized for Mobile' target."),
    ("3", "TV", "Plex's 'Optimized for TV' target."),
)

PLEX_KIND_TO_AUDITARR = {
    "movie": "movies",
    "show": "tv",
    "artist": "music",
}


class PlexProvider(IntegrationProvider):
    kind = "plex"
    label = "Plex Media Server"
    config_schema: dict[str, Any] = {
        "type": "object",
        "required": ["base_url"],
        "properties": {
            "base_url": {
                "type": "string",
                "title": "Server URL",
                "description": "e.g. http://plex.local:32400",
            },
            "verify_ssl": {
                "type": "boolean",
                "title": "Verify TLS",
                "default": True,
            },
            "timeout_seconds": {
                "type": "integer",
                "title": "Timeout (s)",
                "default": 15,
                "minimum": 1,
                "maximum": 120,
            },
            "path_mappings": PATH_MAPPINGS_SCHEMA_FRAGMENT,
            "source_whitelist": {
                "type": "array",
                "title": "Inbound webhook source whitelist",
                "description": (
                    "Stage 11 (v1.7) — optional. One entry per line: "
                    "IP, CIDR range, or hostname. When set, the "
                    "inbound webhook endpoint for this integration "
                    "rejects requests from any source NOT in the "
                    "list (HTTP 403). Leave blank for the default "
                    "behaviour (no source check)."
                ),
                "items": {"type": "string"},
                "default": [],
            },
        },
    }
    secret_fields: tuple[str, ...] = ("token",)

    # v1.9 Stage 6.1 — TTL cache for ratingKey resolution.
    # ``_resolve_rating_key_from_path`` paginates the entire video
    # library for every transcode submission. For an operator with
    # many transcode rules firing per scan, the same path may be
    # resolved twice in a row. A short TTL (default 60s) collapses
    # those duplicates without keeping stale data when the operator
    # renames a file — within 60s the next resolution re-scans Plex
    # and picks up the new path.
    #
    # Per-instance state, NOT class-level: the rule engine builds
    # a single provider instance per process via the plugin
    # registry, but tests construct fresh instances; class-level
    # would leak between tests.
    _RATING_KEY_TTL_SECONDS = 60

    def __init__(self, log: Any) -> None:
        self._log = log
        self._rating_key_cache: dict[
            tuple[str, str], tuple[str, _dt.datetime]
        ] = {}

    # ── HTTP helpers ─────────────────────────────────────────────
    def _client(self, config: IntegrationConfig) -> httpx.AsyncClient:
        base_url = str(config.options.get("base_url", "")).rstrip("/")
        if not base_url:
            raise ValueError("Plex integration is missing 'base_url'")
        token = str(config.secrets.get("token", "")).strip()
        if not token:
            raise ValueError("Plex integration is missing 'token'")
        # v1.7.2: route through app.core.http.async_client so the
        # CA-bundle resolution is centralised. Without this the
        # plain ``httpx.AsyncClient(verify=True)`` form fails with
        # an opaque FileNotFoundError on hosts whose certifi /
        # OS CA bundle isn't where httpx expects.
        verify_ssl = config.options.get("verify_ssl", True)
        client_kwargs: dict[str, Any] = {
            "base_url": base_url,
            "timeout": float(config.options.get("timeout_seconds", 15)),
            "headers": {
                "X-Plex-Token": token,
                "Accept": "application/json",
                "X-Plex-Client-Identifier": "auditarr",
                "X-Plex-Product": "Auditarr",
                "X-Plex-Version": "1.8.3",
            },
        }
        # Only pass verify=False when the operator explicitly
        # disabled it. Otherwise let async_client resolve the
        # bundle (or fall back to its own warning).
        if verify_ssl is False:
            client_kwargs["verify"] = False
        return async_client(**client_kwargs)

    # ── IntegrationProvider ──────────────────────────────────────
    async def healthcheck(self, config: IntegrationConfig) -> HealthReport:
        try:
            async with self._client(config) as client:
                response = await client.get("/identity")
                if response.status_code == 401:
                    return HealthReport(
                        status="error", detail="Plex token rejected (401)"
                    )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            return HealthReport(status="error", detail=f"HTTP error: {exc}")
        except ValueError as exc:
            return HealthReport(status="error", detail=str(exc))

        info = payload.get("MediaContainer", payload)
        return HealthReport(
            status="ok",
            detail=info.get("friendlyName") or info.get("machineIdentifier"),
            metadata={
                "version": info.get("version"),
                "platform": info.get("platform"),
                "machine_identifier": info.get("machineIdentifier"),
            },
        )

    async def discover_libraries(
        self, config: IntegrationConfig
    ) -> list[DiscoveredLibrary]:
        async with self._client(config) as client:
            response = await client.get("/library/sections")
            response.raise_for_status()
            payload = response.json()

        sections = (payload.get("MediaContainer") or {}).get("Directory") or []
        out: list[DiscoveredLibrary] = []
        for section in sections:
            kind = PLEX_KIND_TO_AUDITARR.get(section.get("type") or "", "mixed")
            # Plex Sections expose 1+ Location entries with a `path` attribute.
            locations = section.get("Location") or []
            root_path = (
                str(locations[0].get("path"))
                if locations and locations[0].get("path")
                else None
            )
            out.append(
                DiscoveredLibrary(
                    upstream_id=str(section.get("key") or ""),
                    name=str(section.get("title") or section.get("key")),
                    kind=kind,
                    root_path=root_path,
                    metadata={
                        "agent": section.get("agent"),
                        "scanner": section.get("scanner"),
                        "language": section.get("language"),
                        "uuid": section.get("uuid"),
                    },
                )
            )
        return out

    async def sync_tags(self, config: IntegrationConfig) -> list[TagSync]:
        # Stage 5 ships read-only Plex; tag mirroring is a later add.
        return []

    # ── v1.9.x — paginated history fetch ─────────────────────────
    # Plex's history endpoint is paginated via X-Plex-Container-Start
    # + X-Plex-Container-Size headers. Pre-v1.9.x we fetched a single
    # 500-entry page; bursty households with > 500 plays in the window
    # silently lost the oldest entries because they fell off the page
    # before the next 15-minute poll. We now walk pages until either
    # (a) the page returns < container_size entries (Plex's signal
    # that we've reached the end of history), or (b) every entry in
    # the page is already older than the cutoff (we've gone past the
    # since= filter — no point fetching further), or (c) we hit the
    # safety cap.
    _HISTORY_PAGE_SIZE = 500
    _HISTORY_PAGE_CAP = 20  # 20 * 500 = 10,000 entries per poll — generous

    async def fetch_playback_events(
        self, config: IntegrationConfig, since: _dt.datetime | None
    ) -> list[PlaybackEventDTO]:
        """Stage 16: pull session history and classify per-entry.

        Plex's ``/status/sessions/history/all`` returns one entry per
        completed play, with the full Media/Part tree showing how the
        server actually streamed it. We diff source vs target codec /
        container to decide direct_play / direct_stream / transcode.

        Wire-format notes (bugfix 2026-05-17):
          * Pagination is via the ``X-Plex-Container-Start`` and
            ``X-Plex-Container-Size`` HEADERS, not query params.
            Plex Media Server ignores them as query params on some
            builds and returns its default page (which may be
            smaller than we wanted, or omit fields we expected).
          * We filter by ``viewedAt`` cutoff in Python rather than
            via Plex's URL-operator filter (``viewedAt>=<unix>``).
            The operator is unreliable across PMS versions — httpx
            URL-encodes the ``>=`` to ``%3E%3D``, which some PMS
            builds decode-and-match correctly and others silently
            ignore. Filtering in Python costs us one extra
            comparison per entry and gives us a deterministic
            cutoff that works against every PMS version.
          * We sort desc by viewedAt so the newest events are at
            the front of the page; combined with paginated
            container starts (v1.9.x), bursty households with
            thousands of plays in a poll window are covered.
        """
        async with self._client(config) as client:
            cutoff = since or (_dt.datetime.now(_dt.UTC) - _dt.timedelta(days=1))
            # Normalize naive datetimes to UTC so the cutoff comparison
            # below doesn't raise TypeError mid-poll (LOG-1 in AUDIT.md
            # tracks the cursor side that can produce a naive value).
            if cutoff.tzinfo is None:
                cutoff = cutoff.replace(tzinfo=_dt.UTC)
            cutoff_unix = int(cutoff.timestamp())

            entries: list[dict] = []
            pages_walked = 0
            for page_idx in range(self._HISTORY_PAGE_CAP):
                container_start = page_idx * self._HISTORY_PAGE_SIZE
                try:
                    response = await client.get(
                        "/status/sessions/history/all",
                        params={"sort": "viewedAt:desc"},
                        headers={
                            "X-Plex-Container-Start": str(container_start),
                            "X-Plex-Container-Size": str(self._HISTORY_PAGE_SIZE),
                        },
                    )
                    response.raise_for_status()
                except httpx.HTTPError as exc:
                    self._log.warning(
                        "plex.playback.fetch_failed",
                        error=str(exc),
                        error_type=type(exc).__name__,
                        page_idx=page_idx,
                    )
                    # If we already have entries from earlier pages,
                    # return what we have rather than discarding the
                    # whole batch on a transient mid-pagination error.
                    if entries:
                        stop_reason = "http_error_mid_pagination"
                        break
                    return []

                try:
                    payload = response.json().get("MediaContainer", {})
                except ValueError as exc:
                    self._log.warning(
                        "plex.playback.fetch_parse_failed",
                        error=str(exc),
                        content_type=response.headers.get("content-type"),
                        page_idx=page_idx,
                    )
                    if entries:
                        stop_reason = "parse_error_mid_pagination"
                        break
                    return []

                page_entries = payload.get("Metadata", []) or []
                pages_walked = page_idx + 1
                if not page_entries:
                    stop_reason = "empty_page"
                    break
                entries.extend(page_entries)

                # Plex returned fewer than a full page → we've
                # reached the end of history. Stop pulling.
                if len(page_entries) < self._HISTORY_PAGE_SIZE:
                    stop_reason = "short_page"
                    break

                # Every entry on this page is older than the cutoff →
                # subsequent pages will also be older (sort is desc).
                # Save the round trip.
                youngest_on_page = max(
                    (int(e.get("viewedAt") or 0) for e in page_entries),
                    default=0,
                )
                if youngest_on_page and youngest_on_page < cutoff_unix:
                    stop_reason = "past_cutoff"
                    break
            else:
                # for/else: ran to the page cap without breaking. Log
                # so operators know to widen the cap or shorten their
                # poll window.
                stop_reason = "page_cap"
                self._log.warning(
                    "plex.playback.page_cap_hit",
                    pages=self._HISTORY_PAGE_CAP,
                    page_size=self._HISTORY_PAGE_SIZE,
                )

            # ── 2026-05-19 bugfix ────────────────────────────────
            # ``/status/sessions/history/all`` returns lightweight
            # entries — ratingKey, viewedAt, title, deviceID, but
            # NO ``Media[]`` / ``Part[]`` and therefore NO file path.
            # The mapper below requires ``Media[0].Part[0].file`` and
            # was silently dropping 100% of history events for that
            # reason. Fix: follow up with a batched
            # ``/library/metadata/{rk1,rk2,…}`` to attach the Media
            # tree on entries that need it, then run the mapper on
            # the merged entries. Skip the follow-up entirely if
            # every entry already carries Media (older builds /
            # mocked test payloads).
            keys_needing_metadata = [
                str(e.get("ratingKey"))
                for e in entries
                if e.get("ratingKey") is not None and not e.get("Media")
            ]
            metadata_by_rk = (
                await self._batched_library_metadata(client, keys_needing_metadata)
                if keys_needing_metadata
                else {}
            )
            metadata_missing = 0
            for entry in entries:
                if entry.get("Media"):
                    continue
                rk = str(entry.get("ratingKey") or "")
                full = metadata_by_rk.get(rk)
                if full is None:
                    metadata_missing += 1
                    continue
                if isinstance(full.get("Media"), list):
                    entry["Media"] = full["Media"]

        events: list[PlaybackEventDTO] = []
        filtered_out = 0
        for entry in entries:
            event = _plex_history_to_event(entry)
            if event is None:
                continue
            # Python-side cutoff filter. Plex's URL filter operator
            # is unreliable across versions; this is deterministic.
            if event.started_at and event.started_at < cutoff:
                filtered_out += 1
                continue
            events.append(event)

        self._log.info(
            "plex.playback.fetched",
            count=len(events),
            raw_count=len(entries),
            filtered_out_pre_cutoff=filtered_out,
            metadata_missing=metadata_missing,
            cutoff_unix=cutoff_unix,
            pages_walked=pages_walked,
            stop_reason=stop_reason,
        )
        return events

    # ── 2026-05-19 bugfix helper ─────────────────────────────────
    # Plex's batched-metadata endpoint accepts a comma-separated list
    # of ratingKeys: ``/library/metadata/2598,22588,22573``. We chunk
    # to keep URL length sane on installs with deep history caches.
    _METADATA_BATCH_SIZE = 50

    async def _batched_library_metadata(
        self, client: httpx.AsyncClient, rating_keys: list[str]
    ) -> dict[str, dict]:
        """Fetch ``/library/metadata/{rk1,rk2,…}`` in chunks and
        return a ``{ratingKey: metadata_entry}`` map. Missing or
        404'd ratingKeys are simply absent from the result; the
        caller drops the corresponding history entry.

        Each chunk is one HTTP round trip. Failures inside a chunk
        are logged and skipped — they don't propagate to the
        history poll as a hard error.
        """
        if not rating_keys:
            return {}
        # Dedupe while preserving order.
        seen: set[str] = set()
        ordered: list[str] = []
        for rk in rating_keys:
            if rk and rk not in seen:
                seen.add(rk)
                ordered.append(rk)
        out: dict[str, dict] = {}
        for i in range(0, len(ordered), self._METADATA_BATCH_SIZE):
            chunk = ordered[i : i + self._METADATA_BATCH_SIZE]
            path = f"/library/metadata/{','.join(chunk)}"
            try:
                response = await client.get(path)
                response.raise_for_status()
                payload = response.json().get("MediaContainer", {}) or {}
            except (httpx.HTTPError, ValueError) as exc:
                self._log.warning(
                    "plex.metadata.batch_failed",
                    chunk_size=len(chunk),
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                continue
            for entry in payload.get("Metadata", []) or []:
                rk = entry.get("ratingKey")
                if rk is not None:
                    out[str(rk)] = entry
        return out

    # ── Stage 09 (v1.7) — live (in-progress) playback ────────────
    async def fetch_live_playbacks(
        self, config: IntegrationConfig
    ) -> list[LivePlaybackDTO]:
        """Stage 09 (plan §483): return Plex's currently-active
        sessions via the documented ``/status/sessions`` endpoint.

        Plex returns a ``MediaContainer.Metadata`` list of session
        snapshots; each entry carries:
          * ``sessionKey`` — stable for the session's lifetime.
          * ``Player.state`` — ``"playing"`` / ``"paused"`` /
            ``"buffering"``.
          * ``viewOffset`` / ``duration`` (ms) — progress.
          * ``User.title`` — username.
          * ``Media[].Part[].file`` — path on Plex's filesystem
            (the aggregating endpoint applies path mappings).
          * Source + transcode stream details on
            ``Media[].videoCodec``, ``Media[].bitrate``,
            ``TranscodeSession.videoDecision``, etc.

        Errors degrade to an empty list so a transiently
        unreachable Plex doesn't break the dashboard tile, but
        we log every degradation path explicitly so the
        operator (and us, debugging) can see WHY the tile is
        empty.
        """
        async with self._client(config) as client:
            try:
                response = await client.get("/status/sessions")
                response.raise_for_status()
            except httpx.HTTPError as exc:
                self._log.warning(
                    "plex.live.fetch_failed",
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                return []
            try:
                payload = response.json().get("MediaContainer", {})
            except ValueError as exc:
                # Plex returned non-JSON. The default Accept on
                # _client is application/json, but a reverse
                # proxy can strip headers, and some PMS builds
                # return XML when they think the client is a
                # browser. Log the content-type so the operator
                # can see whether the issue is proxying or the
                # PMS itself.
                self._log.warning(
                    "plex.live.fetch_parse_failed",
                    error=str(exc),
                    content_type=response.headers.get("content-type"),
                )
                return []
            # Plex returns the Metadata key only when there are
            # active sessions; distinguish "no sessions" from
            # "shape we didn't expect" in the log payload below.
            metadata_present = "Metadata" in payload
            entries = payload.get("Metadata", []) or []

        sessions: list[LivePlaybackDTO] = []
        skipped = 0
        for entry in entries:
            dto = _plex_live_to_dto(entry, _log=self._log)
            if dto is not None:
                sessions.append(dto)
            else:
                skipped += 1
        # Always log — even on zero-entry polls. The history
        # fetcher logs every cycle; live must match so operators
        # can tell "we polled, nothing was playing" from "we
        # never polled / something silently failed".
        self._log.info(
            "plex.live.fetched",
            count=len(sessions),
            raw_count=len(entries),
            skipped=skipped,
            metadata_present=metadata_present,
        )
        return sessions

    # ── Stage 08 (v1.7) — transcode hand-off (addendum B.6) ──────
    async def _resolve_rating_key_from_path(
        self,
        config: IntegrationConfig,
        auditarr_path: str,
    ) -> tuple[str | None, str | None]:
        """Auto-look-up a Plex ratingKey for an Auditarr file path.

        Stage 08 enhancement (operator request): we don't want
        operators to pre-supply a ratingKey for every transcode
        hand-off. The Auditarr file already has a path, and Plex
        already knows the path to the same file (possibly via a
        path-mapping rewrite); we can correlate.

        Returns ``(rating_key, error_detail)``. On success
        ``rating_key`` is the string and ``error_detail`` is None;
        on failure ``rating_key`` is None and ``error_detail``
        explains why (so the caller can return a clean rejection
        message rather than guessing).

        Algorithm:
          1. Apply the integration's ``path_mappings`` inverse
             to translate the Auditarr path to the path Plex
             would report on its Part records.
          2. List Plex video sections via ``/library/sections``.
          3. For each video section, paginate
             ``/library/sections/{key}/all?type=1`` (movies) and
             ``?type=4`` (episodes); inspect ``Media[].Part[].file``
             on each entry; return the matching ratingKey.

        Cost is one ``/sections`` round-trip plus one paginated
        ``/all`` per video section. For most home setups that's
        2-3 small calls.

        v1.9 Stage 6.1 — TTL-cached. The same ``(integration_id,
        auditarr_path)`` pair returns cached result within
        ``_RATING_KEY_TTL_SECONDS`` (60s). The cache holds only
        successful resolutions — a previous "not found" result
        rechecks every call so the operator who just added the
        file to Plex doesn't have to wait for the TTL. Per-
        instance state; tests use fresh PlexProvider() so cache
        doesn't leak.
        """
        # Cache check — only successful resolutions are cached
        # (errors and None results are not, so a transient outage
        # doesn't pin a bad answer for the TTL window).
        cache_key = (config.integration_id, auditarr_path)
        cached = self._rating_key_cache.get(cache_key)
        if cached is not None:
            rating_key, expires_at = cached
            if _dt.datetime.now(_dt.UTC) < expires_at:
                return rating_key, None
            # Expired — drop it.
            self._rating_key_cache.pop(cache_key, None)

        mappings = parse_mappings(config.options.get("path_mappings"))
        plex_side_path = remap_path_inverse(auditarr_path, mappings)

        try:
            async with self._client(config) as client:
                sections_resp = await client.get(
                    "/library/sections",
                    headers={"Accept": "application/json"},
                )
                sections_resp.raise_for_status()
                sections_body = sections_resp.json()
        except httpx.HTTPError as exc:
            return None, f"Plex section enumeration failed: {exc!s}"
        except ValueError as exc:
            return None, f"Plex returned an unparseable sections payload: {exc!s}"

        sections = (
            sections_body.get("MediaContainer", {}).get("Directory", []) or []
        )
        # Only walk video-bearing sections; ``movie`` and ``show``
        # both have ``Media.Part.file`` we can match against. Music
        # libraries can be transcoded by Plex but Auditarr's
        # optimization model is video-first; revisit when music
        # routing lands.
        video_sections = [
            s
            for s in sections
            if isinstance(s, dict)
            and s.get("type") in ("movie", "show")
            and s.get("key")
        ]
        if not video_sections:
            return None, (
                "No video sections found on Plex; cannot resolve "
                f"ratingKey for {auditarr_path!r}"
            )

        for section in video_sections:
            section_key = str(section.get("key"))
            # ``type=1`` is movies; ``type=4`` is episodes (the
            # actual playable nodes inside a show). We try movies
            # first because movie matches are cheaper to scan.
            for plex_type in ("1", "4"):
                if (
                    section.get("type") == "movie" and plex_type == "4"
                ) or (
                    section.get("type") == "show" and plex_type == "1"
                ):
                    # Skip type 4 for movie sections and type 1 for
                    # show sections — they would always be empty.
                    continue
                rating_key = await self._scan_section_for_file(
                    config, section_key, plex_type, plex_side_path
                )
                if rating_key is not None:
                    # v1.9 Stage 6.1 — cache the successful
                    # resolution. Only successes are cached; a
                    # "not found" result rechecks next call so an
                    # operator who just added the file doesn't
                    # have to wait for the TTL.
                    expires_at = _dt.datetime.now(
                        _dt.UTC
                    ) + _dt.timedelta(seconds=self._RATING_KEY_TTL_SECONDS)
                    self._rating_key_cache[cache_key] = (
                        rating_key,
                        expires_at,
                    )
                    return rating_key, None

        return None, (
            f"No Plex item matched path {plex_side_path!r} "
            f"(Auditarr path {auditarr_path!r}). Check the "
            "integration's path_mappings configuration."
        )

    async def _scan_section_for_file(
        self,
        config: IntegrationConfig,
        section_key: str,
        plex_type: str,
        plex_side_path: str,
    ) -> str | None:
        """Walk one section's items looking for a Part with the
        given file path. Returns the matching ratingKey or None.

        Plex paginates with ``X-Plex-Container-Start`` /
        ``X-Plex-Container-Size`` headers; we use a generous
        page size to minimize round-trips, but bound the total
        page count so a misconfigured server can't make us walk
        forever.
        """
        page_size = 500
        max_pages = 200  # 100k items per section is generous.
        offset = 0
        async with self._client(config) as client:
            for _page in range(max_pages):
                try:
                    response = await client.get(
                        f"/library/sections/{section_key}/all",
                        params={"type": plex_type},
                        headers={
                            "Accept": "application/json",
                            "X-Plex-Container-Start": str(offset),
                            "X-Plex-Container-Size": str(page_size),
                        },
                    )
                    response.raise_for_status()
                    body = response.json()
                except (httpx.HTTPError, ValueError):
                    return None

                container = body.get("MediaContainer", {})
                items = container.get("Metadata", []) or []
                if not items:
                    return None
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    rk = item.get("ratingKey")
                    if not rk:
                        continue
                    for media in item.get("Media", []) or []:
                        if not isinstance(media, dict):
                            continue
                        for part in media.get("Part", []) or []:
                            if not isinstance(part, dict):
                                continue
                            if part.get("file") == plex_side_path:
                                return str(rk)
                if len(items) < page_size:
                    return None
                offset += page_size
        return None

    async def submit_transcode_job(
        self,
        config: IntegrationConfig,
        job_spec: TranscodeJobSpec,
    ) -> JobSubmitResult:
        """Queue a Plex optimization job.

        Addendum B.6: the supported endpoint is
        ``/library/metadata/{ratingKey}/optimize`` with body
        params ``targetTagID`` (1=Original, 2=Mobile, 3=TV) and
        ``videoQuality`` / ``videoResolution``. Custom Plex
        profiles are smart playlists, referenced by their own
        ratingKey.

        Auto-lookup (Stage 08 operator request): when
        ``metadata.ratingKey`` is not supplied, we resolve the
        ratingKey automatically by inverting the integration's
        path mappings and walking Plex's library sections to
        match the file path. This makes the hand-off automatic
        — operators don't have to pre-pin every item. Operators
        can still pin a specific ratingKey via metadata when
        they want to (e.g. a smart playlist's ratingKey instead
        of the source item's).

        The operator-chosen transcode target id (``"1"``/``"2"``/
        ``"3"`` for built-ins or a smart-playlist ratingKey) is
        still required on ``metadata.provider_profile_id`` —
        Plex can't guess "Mobile" vs "TV" vs "Original"; that's
        the operator's profile-level choice.
        """
        rating_key = job_spec.metadata.get("ratingKey")
        if rating_key is not None and not isinstance(rating_key, str):
            rating_key = None
        if not rating_key:
            # Auto-lookup by path.
            rating_key, lookup_error = await self._resolve_rating_key_from_path(
                config, job_spec.input_path
            )
            if rating_key is None:
                return JobSubmitResult(
                    status="rejected",
                    detail=(
                        f"Plex auto-lookup failed: {lookup_error}. "
                        "Either fix the integration's path_mappings "
                        "configuration or pin a ratingKey explicitly "
                        "on the profile."
                    ),
                )

        target_id = job_spec.metadata.get("provider_profile_id")
        if not target_id or not isinstance(target_id, str):
            return JobSubmitResult(
                status="rejected",
                detail=(
                    "Plex requires a transcode target id (one of "
                    "'1' for Original, '2' for Mobile, '3' for TV, "
                    "or a smart-playlist ratingKey). Edit the "
                    "Auditarr profile and pick one from the list."
                ),
            )

        # Plex Media Server's media-optimization API moved in 1.40.
        #
        # PRE-1.40 (legacy): ``PUT /library/metadata/{ratingKey}/
        # optimize?targetTagID=N`` queued a real transcode. That
        # endpoint is gone on 1.40+ (404).
        #
        # 1.40+ : the Optimize Versions button is gone from Plex
        # Web, but the BACKEND subsystem is intact. The web UI's
        # disappearance hid an undocumented submission path:
        # ``PUT /playlists/{bplId}/items`` with deep-object query
        # params under ``Item[...]`` — the same shape pre-1.40
        # Plex Web sent. The community-maintained OpenAPI spec
        # (LukeHagar/plex-api-spec) and the master branch of
        # python-plexapi both ship this shape; vendored copies in
        # Tautulli / Bazarr / etc. are older and broken.
        #
        # The 1.40+ submission needs four discoveries against the
        # running server (each may vary per install):
        #   1. ``/playlists?type=42`` → the Background Processing
        #      List's playlist key.
        #   2. ``/library/tags?type=42`` → the ``mediaProcessingTarget``
        #      tags with their per-server numeric ids (Mobile / TV
        #      / Original Quality + operator-defined customs).
        #   3. ``/library/metadata/{rk}`` → the source's section
        #      ``librarySectionUUID`` (required in the URI).
        #   4. The ``library://<sectionUUID>/item/<urlencoded(/library/
        #      metadata/<rk>)>`` URI shape.
        #
        # We do all four against ``self._client`` and then PUT to
        # the BPL with the right ``Item[...]`` payload. Plex's
        # optimizer subsystem picks the generator up on its next
        # poll and starts a real ``context=static`` transcode into
        # ``<source_dir>/Plex Versions/<target name>/``.
        try:
            async with self._client(config) as client:
                pms_version = await _fetch_plex_version(client)
                if _media_optimize_removed(pms_version):
                    return await self._submit_via_play_queue_generator(
                        client=client,
                        rating_key=rating_key,
                        target_id=target_id,
                        job_spec=job_spec,
                        pms_version=pms_version,
                    )

                # Legacy path for PMS < 1.40.
                params: dict[str, str] = {
                    "async": "1",
                    "targetTagID": target_id,
                }
                vq = job_spec.metadata.get("video_quality")
                if vq is not None:
                    params["videoQuality"] = str(vq)
                vr = job_spec.metadata.get("video_resolution")
                if vr is not None:
                    params["videoResolution"] = str(vr)
                endpoint = f"/library/metadata/{rating_key}/optimize"
                response = await client.put(endpoint, params=params)
                if response.status_code >= 400:
                    permanent_4xx = (
                        400 <= response.status_code < 500
                        and response.status_code not in (401, 429)
                    )
                    return JobSubmitResult(
                        status="rejected" if permanent_4xx else "error",
                        detail=(
                            f"Plex returned {response.status_code} "
                            f"for {endpoint}"
                        ),
                    )
                return JobSubmitResult(
                    status="accepted",
                    upstream_job_id=f"plex:{rating_key}:{target_id}",
                    detail=f"queued in Plex for ratingKey={rating_key}",
                )
        except httpx.HTTPError as exc:
            return JobSubmitResult(
                status="error",
                detail=f"Plex HTTP error: {exc!s}",
            )
        except ValueError as exc:
            return JobSubmitResult(status="error", detail=str(exc))

    # ── PMS 1.40+ PlayQueueGenerator submit + poll ──────────────

    async def _submit_via_play_queue_generator(
        self,
        *,
        client: httpx.AsyncClient,
        rating_key: str,
        target_id: str,
        job_spec: TranscodeJobSpec,
        pms_version: str | None,
    ) -> JobSubmitResult:
        """Submit an Optimize Versions transcode on PMS 1.40+.

        The Plex Web "Optimize" button was removed in 1.40, but the
        underlying optimizer keeps running — it's just driven through
        the same playlist-generator surface Plex's mobile sync used.
        This call discovers the per-server identifiers (Background
        Processing playlist key, ``mediaProcessingTarget`` tag IDs,
        section UUID) and then PUTs an ``Item[...]`` deep-object
        payload to ``/playlists/{bpl}/items``. Plex's worker picks
        up the new ``PlayQueueGenerator`` and starts a real transcode
        into ``<dir>/Plex Versions/<target>/`` — exactly what the
        legacy button used to do.

        Returns ``accepted`` with upstream_job_id
        ``plex-gen:{bplKey}:{generatorId}:{ratingKey}`` so the
        poller can find the generator without re-discovering the
        BPL each tick.
        """
        import uuid
        from urllib.parse import quote, urlencode

        # 1. Resolve the section UUID for the source item.
        try:
            meta_resp = await client.get(
                f"/library/metadata/{rating_key}",
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            return JobSubmitResult(
                status="error",
                detail=f"Plex metadata lookup failed: {exc!s}",
            )
        if meta_resp.status_code == 404:
            return JobSubmitResult(
                status="rejected",
                detail=(
                    f"Plex doesn't have a metadata item with "
                    f"ratingKey={rating_key}. It was probably deleted, "
                    "or path_mappings on this integration resolved to "
                    "the wrong key."
                ),
            )
        if meta_resp.status_code >= 400:
            return JobSubmitResult(
                status="error",
                detail=(
                    f"Plex returned {meta_resp.status_code} on "
                    f"/library/metadata/{rating_key}"
                ),
            )
        try:
            meta = meta_resp.json().get("MediaContainer", {})
        except ValueError as exc:
            return JobSubmitResult(
                status="error",
                detail=f"Plex metadata payload unparseable: {exc!s}",
            )
        section_uuid = meta.get("librarySectionUUID")
        section_key = meta.get("librarySectionID")
        if not section_uuid:
            return JobSubmitResult(
                status="error",
                detail=(
                    f"Plex didn't return librarySectionUUID for "
                    f"ratingKey={rating_key}; cannot build the "
                    "library:// URI for the generator submission."
                ),
            )

        # 2. Look up the Background Processing playlist's key.
        try:
            bpl_resp = await client.get(
                "/playlists",
                params={"type": "42"},
                headers={"Accept": "application/json"},
            )
            bpl_resp.raise_for_status()
            bpl_md = (
                bpl_resp.json().get("MediaContainer", {}).get("Metadata", [])
            ) or []
        except (httpx.HTTPError, ValueError) as exc:
            return JobSubmitResult(
                status="error",
                detail=(
                    f"Couldn't list Plex's Background Processing playlist: "
                    f"{exc!s}"
                ),
            )
        # v1.10: filter by explicit playlistType. The ``type=42``
        # query is loose — on managed-user installs (Plex Home) PMS
        # may surface multiple background-processing-like playlists.
        # Picking the wrong BPL submits the generator against a
        # playlist whose worker doesn't process it. If multiple
        # match we prefer the one with the most items (most active).
        bpls = [
            entry
            for entry in bpl_md
            if str(entry.get("playlistType", "")).lower()
            == "backgroundprocessing"
        ]
        if not bpls:
            bpls = bpl_md  # fall back to the unfiltered list
        bpls.sort(
            key=lambda e: int(e.get("leafCount") or e.get("size") or 0),
            reverse=True,
        )
        bpl = bpls[0] if bpls else None
        if not bpl or not bpl.get("key"):
            return JobSubmitResult(
                status="error",
                detail=(
                    "Plex returned no Background Processing playlist "
                    "(type=42). The Optimize Versions subsystem may be "
                    "fully disabled on this server."
                ),
            )
        # Plex returns the BPL key as ``/playlists/<id>/items``. We
        # need the playlistId for path building (the items suffix is
        # appended at use time).
        bpl_key = bpl["key"]  # e.g. ``/playlists/3369/items``
        bpl_path = bpl_key.removesuffix("/items").removesuffix("/")
        # ``bpl_path`` is now ``/playlists/3369``; items endpoint is
        # ``{bpl_path}/items``.

        # 3. Resolve the target tag ID. Profile passes the operator's
        #    pick as a string — accept either the well-known
        #    "1"/"2"/"3" (Mobile/TV/Original built-ins), a numeric tag
        #    id discovered by ``list_transcode_profiles``, or a
        #    tag name like ``"Optimized for Mobile"``.
        try:
            tags_resp = await client.get(
                "/library/tags",
                params={"type": "42"},
                headers={"Accept": "application/json"},
            )
            tags_resp.raise_for_status()
            tag_entries = (
                tags_resp.json().get("MediaContainer", {}).get("Tag", [])
            ) or []
        except (httpx.HTTPError, ValueError) as exc:
            return JobSubmitResult(
                status="error",
                detail=f"Couldn't list Plex media-processing tags: {exc!s}",
            )

        resolved_tag_id = _resolve_target_tag_id(target_id, tag_entries)
        if resolved_tag_id is None:
            available = ", ".join(
                f"{t.get('id')}={t.get('tag')!r}" for t in tag_entries
            ) or "(none)"
            return JobSubmitResult(
                status="rejected",
                detail=(
                    f"Plex target {target_id!r} doesn't match any "
                    f"mediaProcessingTarget tag on this server. "
                    f"Available: {available}. Update the profile's "
                    "provider_profile_id."
                ),
            )

        # 4. Build the library:// URI Plex's parser expects.
        # Use the RAW inner path; ``urlencode`` below will encode
        # the whole value once. The previous form pre-encoded the
        # inner path with ``quote_plus`` AND let urlencode encode
        # the result, which double-encoded ``%`` to ``%25`` and
        # PMS rejected the URI.
        uri = f"library://{section_uuid}/item//library/metadata/{rating_key}"

        # 5. Build the ``Item[...]`` deep-object query string. Embed
        # a per-submit UUID in ``Item[title]`` so the generator-id
        # lookup below can correlate THIS submission's generator
        # even when two submits race for the same rating_key (both
        # would otherwise produce generators with identical ``uri``
        # and we'd pick the wrong one).
        correlation_token = uuid.uuid4().hex[:12]
        base_title = (
            job_spec.metadata.get("title") or f"Auditarr · {rating_key}"
        )
        params: dict[str, str] = {
            "Item[type]": "42",
            "Item[title]": f"{base_title} :{correlation_token}",
            "Item[target]": "",
            "Item[targetTagID]": str(resolved_tag_id),
            "Item[locationID]": "-1",
            "Item[Location][uri]": uri,
            "Item[Policy][scope]": "all",
            "Item[Policy][value]": "0",
            "Item[Policy][unwatched]": "0",
        }
        # ``quote_via=quote`` preserves ``%`` in pre-encoded values
        # (we no longer have any), and reduces over-aggressive
        # encoding of legitimate URI chars. ``safe="[]"`` keeps
        # the deep-object bracket syntax PMS expects.
        qs = urlencode(params, safe="[]", quote_via=quote)

        try:
            resp = await client.put(
                f"{bpl_path}/items?{qs}",
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            return JobSubmitResult(
                status="error",
                detail=f"Plex generator submit HTTP error: {exc!s}",
            )
        if resp.status_code >= 400:
            permanent_4xx = (
                400 <= resp.status_code < 500
                and resp.status_code not in (401, 429)
            )
            return JobSubmitResult(
                status="rejected" if permanent_4xx else "error",
                detail=(
                    f"Plex returned {resp.status_code} on "
                    f"{bpl_path}/items: {resp.text[:200]!r}"
                ),
            )

        # 6. Find the generator id we just created. Plex doesn't
        #    return it in the submit response; we list generators
        #    and pick the most recent matching our URI. This is one
        #    extra round-trip but it's deterministic.
        try:
            gens_resp = await client.get(
                f"{bpl_path}/generators",
                headers={"Accept": "application/json"},
            )
            gens_resp.raise_for_status()
            gens = (
                gens_resp.json()
                .get("MediaContainer", {})
                .get("PlayQueueGenerator", [])
            ) or []
        except (httpx.HTTPError, ValueError) as exc:
            if self._log is not None:
                self._log.warning(
                    "plex.generator.list_failed",
                    error=str(exc),
                )
            gens = []
        # Correlate by the per-submit UUID we embedded in the title.
        # Falls back to URI equality if no generator carries our
        # token (e.g. older PMS builds that don't echo titles into
        # generator listings).
        matching_by_token = [
            g for g in gens
            if correlation_token in str(g.get("title", ""))
        ]
        if matching_by_token:
            gen_id = matching_by_token[-1].get("id")
        else:
            matching_by_uri = [g for g in gens if g.get("uri") == uri]
            gen_id = matching_by_uri[-1].get("id") if matching_by_uri else None
        if gen_id is None:
            # The submit returned 200 but we can't find a matching
            # generator. Treat as accepted-but-unverified; the
            # poller will discover the generator if it appears
            # later, and otherwise time out cleanly via the
            # apply-deadline reaper.
            if self._log is not None:
                self._log.warning(
                    "plex.generator.id_not_found",
                    bpl_path=bpl_path,
                    rating_key=rating_key,
                )
        upstream_job_id = (
            f"plex-gen:{bpl_path}:{gen_id}:{rating_key}"
            if gen_id is not None
            else f"plex-gen:{bpl_path}::{rating_key}"
        )
        if self._log is not None:
            self._log.info(
                "plex.generator.submitted",
                bpl_path=bpl_path,
                generator_id=gen_id,
                rating_key=rating_key,
                section_key=section_key,
                target_tag_id=resolved_tag_id,
                pms_version=pms_version,
            )
        return JobSubmitResult(
            status="accepted",
            upstream_job_id=upstream_job_id,
            detail=(
                f"queued as PlayQueueGenerator id={gen_id} "
                f"(PMS {pms_version or '?'})"
            ),
        )

    async def _poll_play_queue_generator(
        self,
        config: IntegrationConfig,
        upstream_job_id: str,
    ) -> TranscodeJobStatus:
        """Poll a PMS 1.40+ PlayQueueGenerator until it finishes.

        We watch two things:

        * The generator's items at
          ``{bpl_path}/items/{generatorId}/items`` — each carries a
          ``processingState`` field (``pending``, ``running``,
          ``completed``). One generator = one source media item, so
          we just look at the first entry.
        * ``/transcode/sessions`` for an active session with
          ``context=static`` — that gives us a progress percentage
          while the transcode is running.

        Plex deletes the generator when the operator cancels it
        from the Web UI; absence is treated as a terminal state.
        Whether that's completion or cancellation depends on
        whether a result file landed under ``Plex Versions/``,
        which we don't probe here (the file lives on the Plex
        host's filesystem, not necessarily Auditarr's). Caller
        treats ``completed`` as terminal."""
        parts = upstream_job_id.split(":", 3)
        if len(parts) < 4:
            return TranscodeJobStatus(
                status="unknown",
                detail=(
                    f"unrecognised job id {upstream_job_id!r}; "
                    "expected 'plex-gen:<bpl_path>:<gen_id>:<ratingKey>'"
                ),
            )
        _, bpl_path, gen_id, rating_key = parts

        try:
            async with self._client(config) as client:
                # Per-item processing state.
                if gen_id:
                    items_resp = await client.get(
                        f"{bpl_path}/items/{gen_id}/items",
                        headers={"Accept": "application/json"},
                    )
                    if items_resp.status_code == 404:
                        # Generator gone — Plex completed it OR the
                        # operator cancelled it from the Web UI.
                        return TranscodeJobStatus(
                            status="completed",
                            detail=(
                                "PlayQueueGenerator no longer in BPL; "
                                "Plex finished or removed it. Multi-"
                                "version file (if any) is under "
                                "<source>/Plex Versions/."
                            ),
                        )
                    if items_resp.status_code >= 400:
                        return TranscodeJobStatus(
                            status="unknown",
                            detail=(
                                f"Plex returned {items_resp.status_code} "
                                f"on {bpl_path}/items/{gen_id}/items"
                            ),
                        )
                    try:
                        items_md = (
                            items_resp.json()
                            .get("MediaContainer", {})
                            .get("Metadata", [])
                        ) or []
                    except ValueError as exc:
                        return TranscodeJobStatus(
                            status="unknown",
                            detail=f"items payload unparseable: {exc!s}",
                        )

                    first = items_md[0] if items_md else {}
                    state = first.get("processingState")
                    # v1.11 — surface Plex's own error string when it
                    # has one. PMS 1.40+ stamps ``processingError`` on
                    # generator items it couldn't transcode (the
                    # "bad metadata" message operators see in Plex's
                    # UI lives here). Pre-fix we always reported
                    # "check the PMS logs"; now the operator sees
                    # the actual reason inline in the Auditarr queue.
                    processing_error = (
                        str(first.get("processingError")).strip()
                        if first.get("processingError")
                        else None
                    )
                    if state == "completed":
                        return TranscodeJobStatus(
                            status="completed",
                            detail=(
                                "Plex marked the generator's item "
                                "completed. The transcoded file is "
                                "under <source>/Plex Versions/."
                            ),
                        )
                    if state == "failed":
                        return TranscodeJobStatus(
                            status="failed",
                            detail=(
                                f"Plex transcode failed: {processing_error}"
                                if processing_error
                                else (
                                    "Plex marked the generator's item "
                                    "failed; check the PMS logs for the "
                                    "ffmpeg error tail."
                                )
                            ),
                        )
                    # v1.11 — a ``processingError`` with no terminal
                    # state is Plex's way of saying "I tried, gave up,
                    # and will keep the generator around without
                    # progressing it." Treat that as failed so the
                    # operator's queue doesn't stay in "running"
                    # forever — they need to fix the file or pick a
                    # different target.
                    if processing_error:
                        return TranscodeJobStatus(
                            status="failed",
                            detail=(
                                f"Plex transcode failed: {processing_error}"
                            ),
                        )

                # Cross-check active sessions for a progress %.
                progress: int | None = None
                try:
                    sess_resp = await client.get(
                        "/transcode/sessions",
                        headers={"Accept": "application/json"},
                    )
                    sess_resp.raise_for_status()
                    sessions = (
                        sess_resp.json()
                        .get("MediaContainer", {})
                        .get("TranscodeSession", [])
                    ) or []
                    for s in sessions:
                        if s.get("context") != "static":
                            continue
                        p = s.get("progress")
                        if isinstance(p, (int, float)):
                            progress = max(0, min(99, int(p)))
                            break
                except (httpx.HTTPError, ValueError):
                    # Sessions endpoint may be transiently unavailable
                    # or return a malformed payload; fall through and
                    # report "running" without a progress hint.
                    pass

                return TranscodeJobStatus(
                    status="running",
                    detail=(
                        f"PlayQueueGenerator {gen_id or '(unknown id)'} "
                        f"is pending/running on the Plex side."
                    ),
                    progress_pct=progress,
                )
        except httpx.HTTPError as exc:
            return TranscodeJobStatus(
                status="unknown",
                detail=f"Plex HTTP error during poll: {exc!s}",
            )

    # ── v1.9 Stage 6.1 — diagnostics + verify helpers ───────────
    async def diagnostics(
        self, config: IntegrationConfig
    ) -> dict[str, dict[str, object]]:
        """Run four sanity checks against the configured Plex
        server, returning a structured per-check result.

        Probes:
          1. ``/`` — root endpoint reachable + token accepted.
          2. ``/library/sections`` — library listing works (used
             by Auditarr's library discovery).
          3. ``/activities`` — activities endpoint reachable
             (used by some monitoring tools; failing this is a
             soft warning, not an error).
          4. ``/library/optimize`` — the optimize queue endpoint
             that Stage 07's transcode submission writes to. A
             403/404 here is a strong signal that the Plex token
             lacks the "manage" claim.

        Each entry is ``{ok: bool, detail: str, latency_ms: int}``.
        Operators trigger this from the integration row's
        diagnostics button; the dashboard renders the result as
        a compact table so a misconfigured token surfaces in
        seconds rather than after the next scheduled poll.

        Best-effort: a single probe's failure doesn't abort the
        others. Each probe wraps its own HTTP errors so the
        operator sees the full picture from one call.
        """
        results: dict[str, dict[str, object]] = {}
        async with self._client(config) as client:
            for name, path in (
                ("root", "/"),
                ("library_sections", "/library/sections"),
                ("activities", "/activities"),
                ("optimize_queue", "/library/optimize"),
            ):
                results[name] = await _run_diag_probe(client, path)
        return results

    async def verify_optimization_started(
        self, config: IntegrationConfig, upstream_job_id: str
    ) -> bool:
        """After submitting a transcode job, confirm Plex
        actually accepted it by checking the optimize queue.

        Stage 07's ``submit_transcode_job`` synthesizes an
        ``upstream_job_id`` of ``plex:<ratingKey>:<target>``. The
        verification: re-parse the rating key, query
        ``/library/optimize``, return True if the rating key is
        in the queue. Returns False on any error or missing
        rating key — the caller treats False as "submission
        unconfirmed", not "submission failed".
        """
        rating_key = _parse_synthetic_job_id(upstream_job_id)
        if rating_key is None:
            return False
        try:
            async with self._client(config) as client:
                response = await client.get("/library/optimize")
                if response.status_code >= 400:
                    return False
                payload = response.json() or {}
        except httpx.HTTPError:
            return False
        except ValueError:
            return False
        items = (payload.get("MediaContainer") or {}).get("Metadata") or []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            # Plex's optimize queue carries the original
            # ratingKey as ``Item[0].ratingKey``. Iterate items
            # since one optimize job can hold multiple sources.
            sub_items = entry.get("Item") or []
            for sub in sub_items:
                if not isinstance(sub, dict):
                    continue
                if str(sub.get("ratingKey")) == str(rating_key):
                    return True
        return False

    async def verify_optimization_completed(
        self, config: IntegrationConfig, upstream_job_id: str
    ) -> bool:
        """Inverse of ``verify_optimization_started``: True when
        the rating key is NO LONGER in the optimize queue.

        Plex doesn't distinguish "completed" from
        "cancelled / removed" once the entry is gone; the caller
        is responsible for deciding what an absent rating key
        means in its context. For the transcode poller, "gone
        from the queue after we saw it there" is treated as
        completion.

        Returns False when the rating key is still in the queue
        OR when the verification call fails (so a transient
        error doesn't cause the poller to declare premature
        completion)."""
        rating_key = _parse_synthetic_job_id(upstream_job_id)
        if rating_key is None:
            return False
        try:
            async with self._client(config) as client:
                response = await client.get("/library/optimize")
                if response.status_code >= 400:
                    return False
                payload = response.json() or {}
        except httpx.HTTPError:
            return False
        except ValueError:
            return False
        items = (payload.get("MediaContainer") or {}).get("Metadata") or []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            sub_items = entry.get("Item") or []
            for sub in sub_items:
                if not isinstance(sub, dict):
                    continue
                if str(sub.get("ratingKey")) == str(rating_key):
                    return False  # still queued
        return True

    async def list_transcode_profiles(
        self, config: IntegrationConfig
    ) -> list[TranscodeProfileSummary]:
        """List Plex transcode targets.

        Addendum B.6: built-in targets (Original/Mobile/TV) are
        constants; smart playlists are at
        ``/playlists/all?playlistType=video&smart=1``.
        """
        # Built-ins first so they appear at the top of the picker.
        out: list[TranscodeProfileSummary] = [
            TranscodeProfileSummary(
                id=id_, name=name, description=description,
                metadata={"target_kind": "builtin"},
            )
            for id_, name, description in PLEX_BUILTIN_TARGETS
        ]

        # Smart playlists. Plex may return JSON (newer servers) or
        # XML (older servers); we tolerate both because Plex's
        # negotiation can be quirky on this endpoint.
        try:
            async with self._client(config) as client:
                response = await client.get(
                    "/playlists/all",
                    params={"playlistType": "video", "smart": "1"},
                )
                response.raise_for_status()
                # Try JSON first.
                try:
                    body = response.json()
                    metadata = (
                        body.get("MediaContainer", {}).get("Metadata", [])
                        or []
                    )
                    for entry in metadata:
                        if not isinstance(entry, dict):
                            continue
                        rk = entry.get("ratingKey")
                        title = entry.get("title")
                        if rk and title:
                            out.append(
                                TranscodeProfileSummary(
                                    id=str(rk),
                                    name=str(title),
                                    description=(
                                        "Smart playlist transcode target"
                                    ),
                                    metadata={
                                        "target_kind": "smart_playlist",
                                        "summary": entry.get("summary"),
                                    },
                                )
                            )
                except ValueError:
                    # XML fallback. Plex's XML uses
                    # <MediaContainer><Playlist ratingKey="..." title="..."/></MediaContainer>
                    try:
                        root = ET.fromstring(response.text)
                        for playlist in root.findall("Playlist"):
                            rk = playlist.get("ratingKey")
                            title = playlist.get("title")
                            if rk and title:
                                out.append(
                                    TranscodeProfileSummary(
                                        id=rk,
                                        name=title,
                                        description=(
                                            "Smart playlist transcode target"
                                        ),
                                        metadata={
                                            "target_kind": "smart_playlist",
                                        },
                                    )
                                )
                    except ET.ParseError:
                        # Couldn't parse XML either; built-ins
                        # still flow back.
                        pass
        except httpx.HTTPError:
            # Smart-playlist enumeration is best-effort. The
            # built-ins above are always available, so the
            # picker still has options.
            pass

        return out

    async def get_transcode_job_status(
        self,
        config: IntegrationConfig,
        upstream_job_id: str,
    ) -> TranscodeJobStatus:
        """Poll Plex for the status of an optimization job.

        Two id shapes, dispatched by prefix:

        * ``plex-gen:<bpl_path>:<gen_id>:<ratingKey>`` — PMS 1.40+
          submission via the PlayQueueGenerator API. Polled by
          reading the generator's item ``processingState`` and
          cross-checking ``/transcode/sessions`` for a progress
          percentage.
        * ``plex:<ratingKey>:<targetID>`` — legacy PMS < 1.40
          submission via ``/library/metadata/{rk}/optimize``.
          Polled via ``/library/optimize`` (the pre-1.40 optimize
          queue endpoint); ratingKey absent ⇒ completed.
        """
        if upstream_job_id.startswith("plex-gen:"):
            return await self._poll_play_queue_generator(
                config, upstream_job_id
            )
        # Parse the synthetic id.
        if not upstream_job_id.startswith("plex:"):
            return TranscodeJobStatus(
                status="unknown",
                detail=(
                    f"unrecognised job id format {upstream_job_id!r}; "
                    "expected 'plex:<ratingKey>:<targetID>' or "
                    "'plex-gen:<bpl_path>:<gen_id>:<ratingKey>'"
                ),
            )
        try:
            _, rating_key, _target = upstream_job_id.split(":", 2)
        except ValueError:
            return TranscodeJobStatus(
                status="unknown",
                detail=(
                    f"malformed Plex job id {upstream_job_id!r}; "
                    "expected 'plex:<ratingKey>:<targetID>'"
                ),
            )

        try:
            async with self._client(config) as client:
                response = await client.get("/library/optimize")
                response.raise_for_status()
                # Optimize queue can be JSON or XML, same shape
                # negotiation as ``list_transcode_profiles``.
                rating_keys_in_queue: set[str] = set()
                try:
                    body = response.json()
                    items = (
                        body.get("MediaContainer", {}).get("Metadata", [])
                        or []
                    )
                    for entry in items:
                        if not isinstance(entry, dict):
                            continue
                        # Plex's actual /library/optimize shape carries
                        # the source ratingKey on Metadata[*].Item[*]
                        # — this is what verify_optimization_started
                        # also walks. Older PMS builds (and the
                        # original Stage 08 fixture) put it flat on the
                        # entry itself; we accept both so the poller
                        # works against either shape.
                        for sub in entry.get("Item") or []:
                            if isinstance(sub, dict):
                                inner = sub.get("ratingKey") or sub.get(
                                    "sourceRatingKey"
                                )
                                if inner:
                                    rating_keys_in_queue.add(str(inner))
                        src = entry.get("sourceRatingKey") or entry.get(
                            "ratingKey"
                        )
                        if src:
                            rating_keys_in_queue.add(str(src))
                except ValueError:
                    try:
                        root = ET.fromstring(response.text)
                        # Prefer the Item element shape (matches Plex's
                        # actual queue payload); fall back to any
                        # element carrying ratingKey for compatibility
                        # with older PMS shapes.
                        for item in root.iter("Item"):
                            src = item.get("ratingKey") or item.get(
                                "sourceRatingKey"
                            )
                            if src:
                                rating_keys_in_queue.add(src)
                        if not rating_keys_in_queue:
                            for video in root.iter():
                                src = video.get(
                                    "sourceRatingKey"
                                ) or video.get("ratingKey")
                                if src:
                                    rating_keys_in_queue.add(src)
                    except ET.ParseError:
                        pass  # best-effort fetch; missing field is acceptable
        except httpx.HTTPError as exc:
            return TranscodeJobStatus(
                status="unknown",
                detail=f"Plex HTTP error: {exc!s}",
            )
        except ValueError as exc:
            return TranscodeJobStatus(status="unknown", detail=str(exc))

        if rating_key in rating_keys_in_queue:
            return TranscodeJobStatus(
                status="running",
                detail="ratingKey still present in Plex optimize queue",
            )
        # Absent — Plex doesn't distinguish "completed" from
        # "removed/cancelled". Surface the ambiguity in the
        # detail; the worker treats it as terminal.
        return TranscodeJobStatus(
            status="completed",
            detail=(
                "ratingKey no longer in Plex optimize queue; Plex "
                "does not distinguish completion from cancellation, "
                "so the job is treated as completed"
            ),
        )

    # ── v1.8.0 / Stage 17: SSE-based session events ─────────────
    async def subscribe_sessions(
        self, config: IntegrationConfig
    ) -> AsyncIterator["PlexSessionEvent"]:
        """Yield session lifecycle events from Plex's notification
        stream.

        Plex exposes ``GET /:/eventsource/notifications`` which holds
        a persistent SSE connection open and pushes JSON-encoded
        events as activity happens. The two interesting channel
        types for us are:

          * ``playing`` — fires when a session changes state
            (start / play / pause / buffering / stopped).
            Payload includes ``sessionKey``, ``state``,
            ``ratingKey``, ``viewOffset``, but not the rich
            session metadata.
          * ``transcodeSession.update`` — fires while a
            transcode is decision-changing. Payload includes
            the transcoder's ``key``, ``videoDecision``,
            ``audioDecision``.

        Because the SSE payload is thin, the *caller* is expected
        to call :meth:`fetch_one_session_snapshot` after each
        playing-state event to enrich the row with codec/path/
        user/device data. We don't enrich inline here because (a)
        snapshot fetches are a separate connection that benefits
        from independent rate limiting, and (b) the session
        manager wants to dedup back-to-back events for the same
        session before paying for the snapshot fetch.

        The iterator never returns under normal conditions —
        it reconnects forever via :func:`stream_events`. The
        worker task wrapping it handles cancellation.

        Yields:
            :class:`PlexSessionEvent` — one per state change,
            with a synthetic kind="reconnecting" emitted after
            each transport reconnect so the session manager can
            re-sync from a snapshot.
        """
        base_url = str(config.options.get("base_url", "")).rstrip("/")
        token = str(config.secrets.get("token", "")).strip()
        if not base_url or not token:
            raise ValueError(
                "Plex SSE requires base_url + token; one is missing"
            )
        url = f"{base_url}/:/eventsource/notifications"
        headers = {
            "X-Plex-Token": token,
            "X-Plex-Client-Identifier": "auditarr",
            "X-Plex-Product": "Auditarr",
            "X-Plex-Version": "1.8.3",
            # NB: Accept defaults to text/event-stream inside
            # stream_events; we don't need to set it here.
        }
        verify_kw: bool | None = (
            False if config.options.get("verify_ssl") is False else None
        )

        async for sse_event in stream_events(
            url, headers=headers, verify=verify_kw
        ):
            if is_reconnecting_event(sse_event):
                yield PlexSessionEvent(
                    kind="reconnecting",
                    session_key=None,
                    state=None,
                    rating_key=None,
                    view_offset_ms=None,
                    raw=None,
                )
                continue

            # Plex's SSE payload is JSON. The outer structure is
            # ``{"NotificationContainer": {"type": "playing",
            # "size": N, "PlaySessionStateNotification": [...]}}``.
            try:
                payload = json.loads(sse_event.data)
            except (ValueError, TypeError) as exc:
                self._log.warning(
                    "plex.sse.parse_failed",
                    error=str(exc),
                    sample=sse_event.data[:200],
                )
                continue

            container = payload.get("NotificationContainer")
            if not isinstance(container, dict):
                # Plex sends keepalive ``{}`` lines sometimes.
                continue

            notification_type = container.get("type")
            if notification_type == "playing":
                notes = container.get("PlaySessionStateNotification") or []
                if not isinstance(notes, list):
                    continue
                for note in notes:
                    if not isinstance(note, dict):
                        continue
                    sk = note.get("sessionKey")
                    if sk is None:
                        continue
                    yield PlexSessionEvent(
                        kind="state",
                        session_key=str(sk),
                        state=(
                            str(note.get("state")) if note.get("state") else None
                        ),
                        rating_key=(
                            str(note.get("ratingKey"))
                            if note.get("ratingKey") is not None
                            else None
                        ),
                        view_offset_ms=_safe_int(note.get("viewOffset")),
                        raw=note,
                    )
            elif notification_type == "transcodeSession.update":
                # Transcoder updated its decision. We don't
                # emit these as state events — the next playing
                # notification will already reflect the new
                # decision in the /status/sessions snapshot.
                pass
            # Other notification types we ignore: ``activity``
            # (library scan progress), ``backgroundProcessing``,
            # ``status``, ``preference``, ``timeline``, etc.

    async def fetch_one_session_snapshot(
        self, config: IntegrationConfig, session_key: str
    ) -> LivePlaybackDTO | None:
        """Fetch a single session's full metadata by session_key.

        Used by the session manager after an SSE event tells us a
        session is in a new state. We fetch ``/status/sessions``
        and find the matching entry. This is the same endpoint
        :meth:`fetch_live_playbacks` uses, just filtered to one.

        Returns None if Plex doesn't have the session (it just
        ended between the SSE event and our fetch — race that
        happens often in practice).
        """
        # ``/status/sessions`` doesn't support filtering by
        # sessionKey on the wire; we fetch the full list and
        # match locally. The list is small (active sessions
        # only) so this is cheap.
        async with self._client(config) as client:
            try:
                response = await client.get("/status/sessions")
            except httpx.HTTPError as exc:
                self._log.warning(
                    "plex.sse.snapshot_fetch_failed",
                    session_key=session_key,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                return None
            try:
                payload = response.json().get("MediaContainer") or {}
            except (ValueError, TypeError, AttributeError) as exc:
                self._log.warning(
                    "plex.sse.snapshot_parse_failed",
                    session_key=session_key,
                    error=str(exc),
                )
                return None
            entries = payload.get("Metadata") or []

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("sessionKey") or "") == session_key:
                return _plex_live_to_dto(entry, _log=self._log)
        return None


@dataclass(slots=True)
class PlexSessionEvent:
    """One SSE-derived session event.

    ``kind="state"`` is a regular state-change event (start,
    pause, resume, stop). ``kind="reconnecting"`` is the
    synthetic marker emitted after the SSE transport
    reconnects — subscribers should re-sync from a snapshot
    before trusting the next event stream.
    """

    kind: str  # "state" | "reconnecting"
    session_key: str | None
    state: str | None  # "playing" | "paused" | "buffering" | "stopped"
    rating_key: str | None
    view_offset_ms: int | None
    raw: dict | None


def _plex_history_to_event(entry: dict) -> PlaybackEventDTO | None:
    """Translate a single Plex history Metadata entry → DTO.

    Returns None when the entry lacks a file path (e.g. trailers,
    or items where Plex didn't record the source Part), or when the
    payload shape is malformed in ways we can't safely interpret.

    Plex's history response is forgiving about missing fields, so we
    don't trust any nested .get() chain without nullability checks.
    A single bad entry must not poison the whole batch.
    """
    try:
        # ratingKey + viewedAt uniquely identifies a play.
        rating_key = entry.get("ratingKey")
        viewed_at_raw = entry.get("viewedAt")
        if not rating_key or not viewed_at_raw:
            return None
        # viewedAt is Unix seconds; some Plex builds return it as
        # string. _safe_int handles both, returning None on garbage.
        viewed_at = _safe_int(viewed_at_raw)
        if viewed_at is None:
            return None
        upstream_id = f"plex:{rating_key}:{viewed_at}"

        # File path lives under Media[0].Part[0].file.
        media_arr = entry.get("Media") or []
        if not media_arr or not isinstance(media_arr, list):
            return None
        media0 = media_arr[0] if isinstance(media_arr[0], dict) else None
        if not media0:
            return None
        parts = media0.get("Part") or []
        if not parts or not isinstance(parts, list):
            return None
        part0 = parts[0] if isinstance(parts[0], dict) else None
        if not part0:
            return None
        source_path = part0.get("file")
        if not source_path or not isinstance(source_path, str):
            return None

        # Classify: Plex's history nodes carry ``videoDecision`` /
        # ``audioDecision`` strings on the Part record.
        video_decision = (part0.get("videoDecision") or "").lower()
        audio_decision = (part0.get("audioDecision") or "").lower()
        if "transcode" in (video_decision, audio_decision):
            decision = "transcode"
        elif "copy" in (video_decision, audio_decision):
            decision = "direct_stream"
        else:
            decision = "direct_play"

        reason_code: str | None = None
        if decision == "transcode":
            target_container = media0.get("container")
            part_container = part0.get("container")
            if (
                target_container
                and part_container
                and target_container != part_container
            ):
                reason_code = "video.container.unsupported"
            elif video_decision == "transcode":
                reason_code = "video.codec.unsupported"
            elif audio_decision == "transcode":
                reason_code = "audio.codec.unsupported"

        # ``Player`` may be missing or null in some history records.
        player = entry.get("Player")
        if not isinstance(player, dict):
            player = {}

        # Duration is in ms in Plex's response; we store seconds.
        duration_ms = _safe_int(entry.get("duration"))
        duration_s = duration_ms // 1000 if duration_ms is not None else None

        return PlaybackEventDTO(
            upstream_id=upstream_id,
            source_path=source_path,
            decision=decision,
            started_at=_dt.datetime.fromtimestamp(viewed_at, tz=_dt.UTC),
            device_kind=player.get("platform") if isinstance(player.get("platform"), str) else None,
            device_name=player.get("title") if isinstance(player.get("title"), str) else None,
            reason_code=reason_code,
            source_codec=media0.get("videoCodec") if isinstance(media0.get("videoCodec"), str) else None,
            source_bitrate_kbps=_safe_int(media0.get("bitrate")),
            source_width=_safe_int(media0.get("width")),
            source_height=_safe_int(media0.get("height")),
            source_container=media0.get("container") if isinstance(media0.get("container"), str) else None,
            target_codec=None,
            target_bitrate_kbps=None,
            completed_at=None,
            duration_s=duration_s,
            # v1.9 OP-10 — surface the rating_key on the DTO so
            # the poller can reconcile this history entry against
            # an existing SSE-tracked PlaybackSession row.
            rating_key=str(rating_key),
        )
    except (AttributeError, TypeError, ValueError, KeyError):
        # Any unexpected shape crashes silently — drop the entry,
        # carry on with the batch. The poller logs total fetched vs
        # inserted so operators can see if many entries are being
        # dropped.
        return None


def _plex_live_to_dto(entry: dict, _log: Any = None) -> LivePlaybackDTO | None:
    """Stage 09 (v1.7) — translate one ``/status/sessions``
    Metadata entry → :class:`LivePlaybackDTO`.

    Returns None when the entry can't be safely interpreted —
    missing path, missing session key, malformed shape. One bad
    entry must not poison the live tile.

    Plex's session shape mirrors the history shape closely but
    adds:
      * ``sessionKey`` — stable session identifier.
      * ``Player.state`` — ``"playing"`` / ``"paused"`` /
        ``"buffering"``.
      * ``viewOffset`` (ms) + ``duration`` (ms) — progress.
      * ``TranscodeSession.videoDecision`` /
        ``audioDecision`` — ``"copy"`` (direct-stream) vs
        ``"transcode"`` (re-encode).

    v1.7.3 (production bug): on a host with a mix of session
    types and decisions, only the first few sessions appeared
    in the live tile. The bare ``except Exception: return None``
    at the function bottom + the four early-return-None paths
    were silently dropping entries with no diagnostic. This
    function now logs every drop with the entry's
    ``sessionKey`` + reason so the next operator hitting a
    similar issue gets a clear signal in the logs. The
    ``_log`` parameter is the provider's bound structlog
    logger; when called without one (e.g. legacy tests) a
    module logger is used.
    """
    log = _log if _log is not None else _module_log
    session_key = entry.get("sessionKey")
    sk = str(session_key) if session_key else "<unknown>"

    if not session_key:
        log.warning(
            "plex.live.session_dropped",
            reason="missing_sessionKey",
            entry_type=entry.get("type"),
            entry_keys=sorted(entry.keys())[:20],
        )
        return None

    try:
        media_list = entry.get("Media") or []
        if not isinstance(media_list, list) or not media_list:
            log.warning(
                "plex.live.session_dropped",
                session_key=sk,
                reason="missing_or_empty_Media",
                entry_type=entry.get("type"),
                title=entry.get("title") or entry.get("grandparentTitle"),
            )
            return None

        # ── 2026-05-19 bugfix ────────────────────────────────
        # Plex's ``/status/sessions`` response for a transcoded
        # session typically carries multiple ``Media`` entries:
        # one describes the source library file (with
        # ``Part[0].file``) and a second describes the output
        # transcode stream (with ``decision``, ``protocol``,
        # ``optimizedForStreaming`` but NO ``file``). The order
        # is not guaranteed — some builds put the transcode
        # entry first. Scan every Media/Part combination and
        # pick the first one with a real file path; this matches
        # what the path-mapping layer needs to do anyway.
        first_media: dict | None = None
        first_part: dict | None = None
        source_path: str | None = None
        for media in media_list:
            if not isinstance(media, dict):
                continue
            for part in media.get("Part") or []:
                if not isinstance(part, dict):
                    continue
                candidate = part.get("file")
                if isinstance(candidate, str) and candidate:
                    first_media = media
                    first_part = part
                    source_path = candidate
                    break
            if source_path:
                break

        if first_media is None or first_part is None or source_path is None:
            # No Media/Part in this entry has a file path. Most
            # commonly this is Live TV, Plex News, or another
            # synthetic stream — legitimate skip. Log enough to
            # distinguish that case from a malformed payload.
            log.warning(
                "plex.live.session_dropped",
                session_key=sk,
                reason="no_Part.file_across_any_Media",
                entry_type=entry.get("type"),
                media_count=len(media_list),
                title=entry.get("title") or entry.get("grandparentTitle"),
                detail=(
                    "No ``Part.file`` found across any ``Media`` "
                    "entry — Live TV / synthetic streams / Plex "
                    "News don't carry one, so they can't be "
                    "path-mapped to a library file. Skip is "
                    "correct, log is informational."
                ),
            )
            return None

        # Decision: presence of TranscodeSession with
        # ``videoDecision == "transcode"`` means full transcode;
        # ``"copy"`` means direct-stream (remux); absent means
        # direct-play.
        transcode_raw = entry.get("TranscodeSession")
        transcode = transcode_raw if isinstance(transcode_raw, dict) else {}
        video_decision = transcode.get("videoDecision")
        if video_decision == "transcode":
            decision = "transcode"
        elif video_decision == "copy":
            decision = "direct_stream"
        else:
            decision = "direct_play"

        # Started: Plex doesn't surface a session-start
        # timestamp directly on this endpoint; we use
        # ``addedAt`` as a fallback (rounded to second precision),
        # then ``utcnow()`` if even that's missing. The frontend's
        # "Started Nm ago" copy degrades gracefully when the
        # started_at is approximate.
        started_raw = entry.get("addedAt") or entry.get("lastViewedAt")
        if started_raw is not None:
            try:
                started_at = _dt.datetime.fromtimestamp(
                    int(started_raw), tz=_dt.UTC
                )
            except (ValueError, OSError, TypeError):
                started_at = _dt.datetime.now(_dt.UTC)
        else:
            started_at = _dt.datetime.now(_dt.UTC)

        player_raw = entry.get("Player")
        player = player_raw if isinstance(player_raw, dict) else {}
        user_raw = entry.get("User")
        user = user_raw if isinstance(user_raw, dict) else {}

        # Progress = viewOffset / duration. Both are in ms. We
        # clamp to [0, 100] and round to one decimal.
        view_offset = _safe_int(entry.get("viewOffset"))
        duration_ms = _safe_int(first_media.get("duration")) or _safe_int(
            entry.get("duration")
        )
        progress_pct: float | None
        if view_offset is not None and duration_ms and duration_ms > 0:
            progress_pct = max(0.0, min(100.0, round(
                view_offset / duration_ms * 100, 1
            )))
        else:
            progress_pct = None

        # v1.7.3: coerce every potentially-non-str user/device
        # field to str-or-None so pydantic doesn't reject the
        # DTO. Plex's User.title is usually a string but managed-
        # user / home-user records have been seen returning
        # dicts on some PMS builds. The aggregator validates
        # the DTO via pydantic and a single failure there would
        # 500 the entire request.
        def _str_or_none(value: Any) -> str | None:
            if value is None:
                return None
            if isinstance(value, str):
                return value or None
            try:
                return str(value)
            except Exception:  # noqa: BLE001
                return None

        dto = LivePlaybackDTO(
            upstream_id=str(session_key),
            source_path=source_path,
            decision=decision,
            started_at=started_at,
            state=_str_or_none(player.get("state")) or "playing",
            progress_pct=progress_pct,
            user=_str_or_none(user.get("title")),
            device_kind=_str_or_none(
                player.get("device") or player.get("product")
            ),
            device_name=_str_or_none(player.get("title")),
            source_codec=_str_or_none(first_media.get("videoCodec")),
            source_bitrate_kbps=_safe_int(first_media.get("bitrate")),
            source_width=_safe_int(first_media.get("width")),
            source_height=_safe_int(first_media.get("height")),
            source_container=_str_or_none(first_media.get("container")),
            target_codec=_str_or_none(transcode.get("videoCodec")),
            target_bitrate_kbps=_safe_int(transcode.get("bitrate")),
            title=_str_or_none(
                entry.get("title") or entry.get("grandparentTitle")
            ),
        )
        return dto
    except Exception as exc:  # noqa: BLE001
        # Final safety net. Should now be unreachable because
        # every known-bad shape is caught explicitly above, but
        # we keep it so a single malformed entry still doesn't
        # blank the whole tile. Log loudly so we know when the
        # net catches something — that signals a shape we
        # haven't handled yet.
        log.error(
            "plex.live.session_dropped",
            session_key=sk,
            reason="unexpected_exception",
            error=str(exc),
            error_type=type(exc).__name__,
            entry_type=entry.get("type"),
            title=entry.get("title") or entry.get("grandparentTitle"),
            detail=(
                "An unexpected exception fell through to the "
                "outer safety net. This is a parser bug — file "
                "an issue with the session entry shape."
            ),
        )
        return None


def _safe_int(v: Any) -> int | None:
    if v is None:
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


# ── v1.9 Stage 6.1 — diagnostics helpers ─────────────────────────


async def _run_diag_probe(
    client: "httpx.AsyncClient", path: str
) -> dict[str, object]:
    """Run one diagnostic probe. Each probe is GET + timing +
    HTTP-status interpretation. Failures map to
    ``{ok: False, detail: str, latency_ms: int}`` so the
    operator sees the slow probe along with the failing one.

    The probe is "ok" on any 2xx OR 3xx. We don't treat redirects
    as failures because some Plex servers behind reverse proxies
    redirect ``/`` to ``/web/index.html``; Plex still works.
    ``/activities`` returning 401/403 is treated as ``ok`` with
    a detail line — some Plex servers gate it behind permissions
    that don't affect Auditarr's core functions.
    """
    import time

    start = time.perf_counter()
    try:
        response = await client.get(path)
        latency_ms = int((time.perf_counter() - start) * 1000)
        if 200 <= response.status_code < 400:
            return {
                "ok": True,
                "detail": f"HTTP {response.status_code}",
                "latency_ms": latency_ms,
            }
        if path == "/activities" and response.status_code in (401, 403):
            return {
                "ok": True,
                "detail": (
                    f"HTTP {response.status_code} — activities "
                    "endpoint is gated; doesn't affect core "
                    "functions"
                ),
                "latency_ms": latency_ms,
            }
        return {
            "ok": False,
            "detail": f"HTTP {response.status_code}",
            "latency_ms": latency_ms,
        }
    except httpx.HTTPError as exc:
        latency_ms = int((time.perf_counter() - start) * 1000)
        return {
            "ok": False,
            "detail": f"HTTP error: {exc}",
            "latency_ms": latency_ms,
        }


def _parse_synthetic_job_id(upstream_job_id: str) -> str | None:
    """Parse Stage 07's synthetic upstream_job_id format
    ``plex:<ratingKey>:<target>``. Returns the rating key or
    None if the string doesn't match. The verify helpers above
    use this; keeping it module-level so tests can exercise it
    without instantiating a provider."""
    if not upstream_job_id.startswith("plex:"):
        return None
    parts = upstream_job_id.split(":", 2)
    if len(parts) < 2 or not parts[1]:
        return None
    return parts[1]


# ── PMS 1.40+ helpers ────────────────────────────────────────


async def _fetch_plex_version(client: httpx.AsyncClient) -> str | None:
    """Read the server version from ``/identity``.

    Returns the raw string (``"1.43.2.10687-563d026ea"`` etc.) or
    None if the call fails / the payload isn't the shape we expect.
    Callers should treat None as "unknown" — for the PMS-1.40 cliff
    that means "assume removed", which routes the submission
    through the PlayQueueGenerator path."""
    try:
        response = await client.get("/identity")
        if response.status_code >= 400:
            return None
        payload = response.json() or {}
    except (httpx.HTTPError, ValueError):
        return None
    container = payload.get("MediaContainer") or payload
    version = container.get("version")
    return str(version) if version else None


def _media_optimize_removed(version: str | None) -> bool:
    """Return True iff PMS no longer supports the legacy per-item
    ``/library/metadata/{rk}/optimize`` endpoint.

    Plex Inc. removed that endpoint in PMS 1.40 (Nov 2023). The
    PlayQueueGenerator path used by 1.40+ is what
    ``_submit_via_play_queue_generator`` drives. We pick the cliff
    by parsing the version's first two numeric components; an
    unparseable / missing version returns True (assume 1.40+) so
    the safer code path runs."""
    if not version:
        return True
    parts = version.strip().split(".")
    try:
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) >= 2 else 0
    except (ValueError, IndexError):
        return True
    if major > 1:
        return True
    if major == 1 and minor >= 40:
        return True
    return False


def _resolve_target_tag_id(
    target_id: str,
    tag_entries: list[dict[str, Any]],
) -> int | None:
    """Map the operator-supplied target (built-in id string, tag
    name, or per-server numeric id) to the actual
    ``mediaProcessingTarget`` tag id on this Plex server.

    ``tag_entries`` is whatever Plex returned from
    ``/library/tags?type=42`` — a list of ``{id, tag, ...}`` dicts.

    v1.11 — name-first resolution. The original implementation
    assumed Plex's built-in tag ids ("1"=Original, "2"=Mobile,
    "3"=TV per addendum B.6) were stable across servers. In
    practice the factory ordering on PMS 1.40+ runs the OTHER
    way (1=Mobile, 2=TV, 3=Original) — so a numeric-first match
    routed every "Original Quality" pick to Mobile and silently
    transcoded DV5 / HDR sources with a profile that can't
    carry their metadata. Plex then rejected the actual ffmpeg
    work with a "bad metadata" error in its own UI, while
    Auditarr saw a generator stuck "running" forever.

    The new flow is **name-first**:

    1. If the operator stored one of the built-in ids
       (``"1"``/``"2"``/``"3"``), look up its canonical name
       in :data:`PLEX_BUILTIN_TARGETS` and match by name
       against the server's tag list. The numeric id is
       deliberately ignored here because Plex assigns those
       per-server.
    2. Otherwise treat the string as either a tag name
       (exact or case-insensitive substring) or a numeric
       per-server id (smart-playlist ratingKeys end up here).

    Returns None when nothing matches; the caller surfaces the
    available tags in the rejection detail so the operator can
    pick correctly."""
    needle = str(target_id).strip()
    if not needle:
        return None

    # 1. Built-in label remap. Picker-stored "1"/"2"/"3" must
    #    resolve by the canonical NAME, never by numeric id, so
    #    the operator's choice survives Plex's per-server tag
    #    numbering. We keep the explicit lookup table inline so a
    #    typo in ``PLEX_BUILTIN_TARGETS`` won't quietly fall
    #    through to the wrong branch.
    builtin_label_by_id = {bid: bname for bid, bname, _ in PLEX_BUILTIN_TARGETS}
    canonical_name = builtin_label_by_id.get(needle)
    if canonical_name is not None:
        matched = _match_tag_by_name(canonical_name, tag_entries)
        if matched is not None:
            return matched
        # Fall through if the server doesn't surface that builtin
        # under any name — extremely rare (operator disabled it),
        # but the numeric path below gives us one last chance.

    # 2. Free-form name match (exact, case-insensitive, then
    #    substring). Operators pinning a smart-playlist by its
    #    title land here.
    name_match = _match_tag_by_name(needle, tag_entries)
    if name_match is not None:
        return name_match

    # 3. Numeric path — last resort. Smart-playlist ratingKeys
    #    and per-server tag IDs are both numeric; if neither name
    #    branch hit we try a direct id match before giving up.
    try:
        wanted = int(needle)
        for t in tag_entries:
            if isinstance(t, dict) and int(t.get("id", -1)) == wanted:
                return wanted
    except (TypeError, ValueError):
        pass
    return None


def _match_tag_by_name(
    name: str, tag_entries: list[dict[str, Any]]
) -> int | None:
    """Case-insensitive exact-then-substring match against a
    ``mediaProcessingTarget`` tag list. Plex's built-in tag names
    are stable (``"Optimized for Mobile"`` etc.) even when the
    numeric ids vary per server, so name-matching is the only
    safe way to route a builtin pick. Returns the matched tag's
    numeric id, or None when nothing matches."""
    needle_lc = name.strip().lower()
    if not needle_lc:
        return None
    # Pass 1 — exact case-insensitive name. Wins over substring so
    # ``"TV"`` doesn't accidentally pick up ``"Optimized for TV"``
    # before its own ``tag="TV"`` row.
    for t in tag_entries:
        if not isinstance(t, dict):
            continue
        if str(t.get("tag", "")).strip().lower() == needle_lc:
            try:
                return int(t.get("id"))
            except (TypeError, ValueError):
                continue
    # Pass 2 — substring. Picks up ``"Mobile"`` against
    # ``"Optimized for Mobile"``, which is the historical
    # builtin label.
    for t in tag_entries:
        if not isinstance(t, dict):
            continue
        if needle_lc in str(t.get("tag", "")).lower():
            try:
                return int(t.get("id"))
            except (TypeError, ValueError):
                continue
    return None


def register(context: PluginContext) -> Plugin:
    log = context.logger()
    provider = PlexProvider(log=log)
    context.register_integration(provider)
    return Plugin(context)
