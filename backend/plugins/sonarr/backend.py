"""Sonarr integration plugin.

Targets Sonarr v3 and v4. Both expose the same paths under ``/api/v3/``:
* ``GET /api/v3/system/status`` — healthcheck
* ``GET /api/v3/rootfolder``    — root folders (Auditarr library candidates)
* ``GET /api/v3/series``        — every series with its on-disk path + tags
* ``GET /api/v3/tag``           — tag id → label lookup

Tag mirroring resolves Sonarr series tags down to per-file tags (one
:class:`TagSync` row per file under each tagged series).
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from app.core.http import async_client

from app.integrations.path_mapping import (
    TAG_ALLOWLIST_SCHEMA_FRAGMENT,
    TAG_DENYLIST_SCHEMA_FRAGMENT,
)
from app.integrations.types import (
    DiscoveredLibrary,
    FileChange,
    FileChangeBatch,
    HealthReport,
    IntegrationConfig,
    IntegrationProvider,
    SearchTriggerResult,
    TagSync,
)
from app.plugins import Plugin, PluginContext


class SonarrProvider(IntegrationProvider):
    kind = "sonarr"
    label = "Sonarr"
    config_schema: dict[str, Any] = {
        "type": "object",
        "required": ["base_url"],
        "properties": {
            "base_url": {
                "type": "string",
                "title": "Server URL",
                "description": "e.g. http://sonarr.local:8989",
            },
            "verify_ssl": {"type": "boolean", "title": "Verify TLS", "default": True},
            "timeout_seconds": {
                "type": "integer",
                "title": "Timeout (s)",
                "default": 15,
                "minimum": 1,
                "maximum": 120,
            },
            "sync_tags_per_file": {
                "type": "boolean",
                "title": "Mirror tags per file",
                "default": True,
                "description": "When enabled, every file under a tagged series gets a TagSync entry.",
            },
            # v1.9 Stage 7.2 — tag allowlist/denylist. Filters
            # apply BEFORE writes to media_tags; flipping a tag
            # from allowed → denied + running a sync removes the
            # MediaTag rows on the next reconcile pass.
            "tag_allowlist": TAG_ALLOWLIST_SCHEMA_FRAGMENT,
            "tag_denylist": TAG_DENYLIST_SCHEMA_FRAGMENT,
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
    secret_fields: tuple[str, ...] = ("api_key",)

    def __init__(self, log: Any) -> None:
        self._log = log

    def _client(self, config: IntegrationConfig) -> httpx.AsyncClient:
        base_url = str(config.options.get("base_url", "")).rstrip("/")
        if not base_url:
            raise ValueError("Sonarr integration is missing 'base_url'")
        api_key = str(config.secrets.get("api_key", "")).strip()
        if not api_key:
            raise ValueError("Sonarr integration is missing 'api_key'")
        return async_client(
            base_url=base_url,
            timeout=float(config.options.get("timeout_seconds", 15)),
            verify=bool(config.options.get("verify_ssl", True)),
            headers={"X-Api-Key": api_key, "Accept": "application/json"},
        )

    # ── IntegrationProvider ──────────────────────────────────────
    async def healthcheck(self, config: IntegrationConfig) -> HealthReport:
        try:
            async with self._client(config) as client:
                response = await client.get("/api/v3/system/status")
                if response.status_code == 401:
                    return HealthReport(status="error", detail="API key rejected (401)")
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            return HealthReport(status="error", detail=f"HTTP error: {exc}")
        except ValueError as exc:
            return HealthReport(status="error", detail=str(exc))

        return HealthReport(
            status="ok",
            detail=payload.get("instanceName") or "Sonarr",
            metadata={
                "version": payload.get("version"),
                "branch": payload.get("branch"),
                "app_data_folder": payload.get("appData"),
            },
        )

    async def discover_libraries(
        self, config: IntegrationConfig
    ) -> list[DiscoveredLibrary]:
        async with self._client(config) as client:
            response = await client.get("/api/v3/rootfolder")
            response.raise_for_status()
            folders = response.json()
        return [
            DiscoveredLibrary(
                upstream_id=str(folder.get("id") or ""),
                name=str(folder.get("path") or "Sonarr root").rstrip("/").rsplit("/", 1)[-1]
                or "Sonarr root",
                kind="tv",
                root_path=str(folder.get("path") or "") or None,
                metadata={
                    "accessible": folder.get("accessible"),
                    "free_space": folder.get("freeSpace"),
                },
            )
            for folder in folders
        ]

    async def sync_tags(self, config: IntegrationConfig) -> list[TagSync]:
        if not bool(config.options.get("sync_tags_per_file", True)):
            return []
        async with self._client(config) as client:
            tags_response, series_response = await _gather_two(
                client.get("/api/v3/tag"),
                client.get("/api/v3/series"),
            )
            tags_response.raise_for_status()
            series_response.raise_for_status()
            tag_index = {t["id"]: str(t.get("label") or "") for t in tags_response.json()}
            series_list = series_response.json()

        return _tags_for_arr_series(series_list, tag_index)

    # ── v1.9 Stage 5.1 — search trigger ─────────────────────────
    async def trigger_search(
        self,
        config: IntegrationConfig,
        media_file_path: str,
    ) -> SearchTriggerResult:
        """Trigger a Sonarr SeriesSearch for the series owning
        ``media_file_path``.

        Resolution: GET /api/v3/series, then pick the entry whose
        ``path`` is a prefix of ``media_file_path``. If multiple
        candidates match (nested libraries), the LONGEST prefix
        wins — that's the most specific path and the right series.
        If nothing matches, return ``status="not_found"``.

        On match: POST /api/v3/command { "name": "SeriesSearch",
        "seriesId": <id> }. The command is fire-and-forget on
        Sonarr's side; we record submission, not completion.
        """
        try:
            async with self._client(config) as client:
                series_response = await client.get("/api/v3/series")
                series_response.raise_for_status()
                series_list = series_response.json()

                series_id = _find_arr_id_by_path_prefix(
                    series_list, media_file_path
                )
                if series_id is None:
                    return SearchTriggerResult(
                        status="not_found",
                        detail=(
                            f"No Sonarr series path is a prefix of "
                            f"{media_file_path!r}"
                        ),
                    )

                cmd_response = await client.post(
                    "/api/v3/command",
                    json={"name": "SeriesSearch", "seriesId": series_id},
                )
                if cmd_response.status_code >= 400:
                    return SearchTriggerResult(
                        status="error",
                        upstream_id=str(series_id),
                        detail=(
                            f"Sonarr rejected SeriesSearch command "
                            f"(HTTP {cmd_response.status_code})"
                        ),
                    )
                cmd_payload = cmd_response.json() if cmd_response.content else {}
                return SearchTriggerResult(
                    status="submitted",
                    upstream_id=str(series_id),
                    detail="SeriesSearch command queued",
                    metadata={
                        "command_id": cmd_payload.get("id"),
                        "command_name": "SeriesSearch",
                    },
                )
        except httpx.HTTPError as exc:
            return SearchTriggerResult(
                status="error", detail=f"HTTP error: {exc}"
            )
        except ValueError as exc:
            return SearchTriggerResult(status="error", detail=str(exc))


    # ── v1.10 sweep — tick-based file-change polling ────────────
    async def poll_file_changes(
        self,
        config: IntegrationConfig,
        last_history_id: int | None,
    ) -> FileChangeBatch:
        """Pull new ``history`` events from Sonarr.

        Sonarr's ``/api/v3/history`` returns a paginated stream of
        every grab / import / delete / rename event with a
        monotonically-increasing ``id``. We sort by id DESC and walk
        backwards until we see ``id <= last_history_id``, accumulating
        the events we haven't applied yet.

        First poll (``last_history_id is None``): record the current
        head as the new cursor WITHOUT applying any events. This
        prevents replaying months of upstream history on initial
        connect — operators who want a backfill can run a manual
        library scan.

        Event types we map (Sonarr ``v3`` enum, see
        https://github.com/Sonarr/Sonarr/blob/main/src/NzbDrone.Core/History/EpisodeHistory.cs):

          * ``downloadFolderImported`` (3) → ``"imported"`` — new
            file landed in the library. Path lives in
            ``data.importedPath`` (the post-import location).
          * ``episodeFileDeleted`` (5)      → ``"deleted"``. Path
            lives in ``data.path``.
          * ``episodeFileRenamed`` (4)      → ``"renamed"`` —
            applied as a reprobe of the destination path.

        Everything else (grabbed, downloadFailed, etc.) is ignored.
        """
        return await _poll_arr_history(
            client_factory=lambda: self._client(config),
            last_history_id=last_history_id,
            kind="sonarr",
        )


def register(context: PluginContext) -> Plugin:
    context.register_integration(SonarrProvider(log=context.logger()))
    return Plugin(context)


# ── Helpers shared with Radarr (kept inline to preserve plugin isolation) ──
async def _gather_two(a, b):
    import asyncio

    return await asyncio.gather(a, b)


def _tags_for_arr_series(items: list[dict], tag_index: dict[int, str]) -> list[TagSync]:
    """Walk an arr ``series``/``movie`` list and emit a TagSync per file.

    The arr APIs return one object per show/movie with a ``tags`` array of
    tag ids and a ``path`` for the on-disk root of that title. ``episodeFile``
    paths aren't exposed in the list endpoints — we mirror the series-level
    tags onto every file under the series path. The scanner's MediaFile.path
    is an absolute filesystem path; we leave the resolution to the manager,
    which currently records tags at the path prefix and lets the rules
    engine join in the next stage.
    """
    out: list[TagSync] = []
    for item in items:
        title_path = item.get("path")
        if not title_path:
            continue
        tag_ids = item.get("tags") or []
        for tag_id in tag_ids:
            label = tag_index.get(int(tag_id))
            if not label:
                continue
            # ``media_path`` here is the *directory* — the manager will
            # later expand this to every contained file. We avoid hardcoding
            # ``os.sep`` in the contract; the actual file walk happens in
            # the manager / rules engine.
            out.append(
                TagSync(
                    media_path=os.fspath(title_path),
                    tag=label,
                    metadata={"upstream_id": item.get("id")},
                )
            )
    return out


# v1.10 sweep — Sonarr/Radarr history poll helper.
#
# Both arrs expose ``/api/v3/history`` with the same shape; the only
# difference is the event-type enum names. We share the page-walk
# logic and inject a per-kind event mapper.
_SONARR_EVENT_MAP: dict[str, str] = {
    # Sonarr v3 stringifies the enum in the JSON response. We also
    # accept the integer form (older proxies normalise enums).
    "downloadFolderImported": "imported",
    "episodeFileDeleted": "deleted",
    "episodeFileRenamed": "renamed",
}

_RADARR_EVENT_MAP: dict[str, str] = {
    "downloadFolderImported": "imported",
    "movieFileDeleted": "deleted",
    "movieFileRenamed": "renamed",
}

#: Page size for the history walk. 100 keeps the worst-case round-
#: trip bounded (one tick reads at most ~5 pages before stopping at
#: the cursor) while staying friendly to lower-spec Sonarr boxes.
_HISTORY_PAGE_SIZE = 100

#: Hard cap on pages walked per tick. If the cursor is many thousands
#: of events behind the head (operator paused the worker for days),
#: we apply the most recent ``_MAX_PAGES * _HISTORY_PAGE_SIZE`` and
#: advance the cursor; the rest stays unapplied. This bounds latency
#: per tick and is fine for the use case — old history is irrelevant
#: now that the files-on-disk state is the source of truth.
_MAX_PAGES = 20


def _extract_imported_path(record: dict[str, Any]) -> str | None:
    """Pluck the post-import path from a ``downloadFolderImported``
    record. Sonarr puts it under ``data.importedPath`` (string); some
    builds also expose it under ``data.path``."""
    data = record.get("data") or {}
    candidate = data.get("importedPath") or data.get("path")
    if not candidate:
        return None
    return str(candidate)


def _extract_deleted_path(record: dict[str, Any]) -> str | None:
    """Sonarr / Radarr record ``data.path`` for the deleted file.

    The episodeFile / movieFile object on the record itself has the
    *new* path on a delete event (which is None), so we go through
    ``data``. Some custom mappings expose ``data.movieFilePath`` /
    ``data.episodeFilePath`` — accept either.
    """
    data = record.get("data") or {}
    candidate = (
        data.get("path")
        or data.get("episodeFilePath")
        or data.get("movieFilePath")
    )
    if not candidate:
        return None
    return str(candidate)


def _extract_renamed_path(record: dict[str, Any]) -> str | None:
    """For a Rename event we want the destination path (post-rename).

    Sonarr puts the post-rename path at ``episodeFile.path`` on the
    record itself; ``data.sourcePath`` / ``data.destinationPath``
    expose the move pair on newer builds. Prefer the destination.
    """
    data = record.get("data") or {}
    candidate = data.get("destinationPath")
    if candidate:
        return str(candidate)
    file_obj = record.get("episodeFile") or record.get("movieFile") or {}
    if isinstance(file_obj, dict) and file_obj.get("path"):
        return str(file_obj["path"])
    return None


async def _poll_arr_history(
    *,
    client_factory: Any,
    last_history_id: int | None,
    kind: str,
) -> FileChangeBatch:
    """Walk Sonarr/Radarr ``/api/v3/history`` newest-first and accumulate
    file-relevant events newer than ``last_history_id``.

    Used by both providers; the only kind-specific bit is the event-
    name → action mapping.
    """
    event_map = _SONARR_EVENT_MAP if kind == "sonarr" else _RADARR_EVENT_MAP

    new_changes: list[FileChange] = []
    head_id: int | None = None

    async with client_factory() as client:
        for page in range(1, _MAX_PAGES + 1):
            response = await client.get(
                "/api/v3/history",
                params={
                    "page": page,
                    "pageSize": _HISTORY_PAGE_SIZE,
                    "sortKey": "date",
                    "sortDirection": "descending",
                },
            )
            if response.status_code == 401:
                # API key wrong; cursor unchanged so we retry next tick.
                return FileChangeBatch(changes=[], cursor=None)
            response.raise_for_status()
            body = response.json() or {}
            records = body.get("records") or []
            if not records:
                break

            page_had_new = False
            for record in records:
                rec_id = record.get("id")
                if rec_id is None:
                    continue
                rec_id_int = int(rec_id)
                if head_id is None or rec_id_int > head_id:
                    head_id = rec_id_int
                if last_history_id is not None and rec_id_int <= last_history_id:
                    # Already-applied event. Skip it but keep scanning the
                    # page — history is sorted by ``date`` while the cursor
                    # is an ``id``, and the two aren't strictly co-monotonic
                    # (re-processed / backfilled events carry a recent date
                    # but a low id). The pre-fix ``break`` here stopped at
                    # the first such record and permanently skipped any
                    # newer-id events that sorted *after* it on the page.
                    continue
                page_had_new = True
                event_type_raw = str(record.get("eventType") or "")
                change_kind = event_map.get(event_type_raw)
                if change_kind is None:
                    continue
                if change_kind == "imported":
                    path = _extract_imported_path(record)
                elif change_kind == "deleted":
                    path = _extract_deleted_path(record)
                else:  # renamed
                    path = _extract_renamed_path(record)
                if not path:
                    continue
                new_changes.append(
                    FileChange(
                        kind=change_kind,
                        path=path,
                        upstream_id=rec_id_int,
                        metadata={"event_type": event_type_raw},
                    )
                )
            # Stop once a full page contains no unseen ids — we've paged
            # past everything new. (On the first poll last_history_id is
            # None, so every record counts as new and we page to the start
            # of history via the short-page check below.)
            if last_history_id is not None and not page_had_new:
                break
            # If the page returned fewer records than requested we're
            # at the start of history; no further pages to fetch.
            if len(records) < _HISTORY_PAGE_SIZE:
                break

    # First poll: record the head id WITHOUT applying changes so we
    # don't replay months of upstream history.
    if last_history_id is None:
        return FileChangeBatch(changes=[], cursor=head_id)

    # Apply oldest-first so dispatch sees events in causal order.
    new_changes.reverse()
    return FileChangeBatch(changes=new_changes, cursor=head_id)


# v1.9 Stage 5.1 — path-prefix resolver shared by Sonarr + Bazarr.
def _find_arr_id_by_path_prefix(
    items: list[dict], media_file_path: str
) -> int | None:
    """Find the arr id whose ``path`` is the longest prefix of
    ``media_file_path``.

    Sonarr / Radarr / Bazarr all expose series / movies with a
    ``path`` field on each entry. Given a file path like
    ``/data/tv/Show/Season 01/episode.mkv``, the matching series
    is the entry whose ``path`` is ``/data/tv/Show``. We anchor
    the prefix match on a directory boundary so
    ``/data/tv/Show A`` doesn't accidentally match
    ``/data/tv/Show Anniversary`` (same anchoring rule
    ``tag_sync.py`` uses).

    Returns the upstream integer ``id`` or ``None`` if nothing
    matches. When multiple entries' paths match (nested
    libraries), the longest one wins — the most specific match
    is the right answer.
    """
    target = os.fspath(media_file_path)
    best_id: int | None = None
    best_len = -1
    for entry in items:
        ep = entry.get("path")
        eid = entry.get("id")
        if not ep or eid is None:
            continue
        prefix = os.fspath(ep).rstrip("/") + "/"
        if target.startswith(prefix) or target == os.fspath(ep).rstrip("/"):
            plen = len(prefix)
            if plen > best_len:
                best_len = plen
                best_id = int(eid)
    return best_id
