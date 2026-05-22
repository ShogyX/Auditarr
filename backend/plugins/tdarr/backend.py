"""Tdarr integration plugin.

Tdarr's Node/Server API lives at ``/api/v2/`` and is the same one the
official Tdarr UI uses. It does not require an API key by default; later
builds added optional bearer auth which we honor via the ``token`` secret
field (omit it on installs that don't require it).

What ships in this version:
* ``healthcheck`` — ``GET /api/v2/status`` returns the Tdarr build and a
  list of attached nodes. ``status="ok"`` requires the response to parse;
  if at least one node is offline we downgrade to ``degraded``.
* ``discover_libraries`` — ``GET /api/v2/cruddb`` with ``collection=LibrarySettingsJSONDB``
  enumerates configured Tdarr libraries (the on-disk roots Tdarr watches).
* ``sync_tags`` — Tdarr's file index is large and stream-oriented; mirroring
  per-file status into tags is deferred. Returns ``[]`` for now.

Stage 08 (v1.7) added the third-party transcode hand-off surface:
* ``submit_transcode_job`` — POST ``/api/v2/cruddb`` against
  ``FileJSONDB`` with ``mode=insert`` to add a file to Tdarr's
  queue, referencing a Tdarr plugin id the operator picked. The
  upstream job id is the returned document's ``_id``.
* ``list_transcode_profiles`` — POST ``/api/v2/cruddb`` against
  ``PluginsJSONDB`` to enumerate available Tdarr plugins; the
  Auditarr profile editor renders them in a picker.
* ``get_transcode_job_status`` — POST ``/api/v2/cruddb`` to look
  up the file's current ``transcodeStage`` field. Tdarr's state
  vocabulary maps to Auditarr's enum via ``_TDARR_STATE_TO_AUDITARR``.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.core.http import async_client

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
    TagSync,
    TranscodeJobSpec,
    TranscodeJobStatus,
    TranscodeProfileSummary,
)
from app.plugins import Plugin, PluginContext


# Stage 08 (v1.7) — Tdarr's per-file ``transcodeStage`` values
# mapped to Auditarr's job-status enum. Tdarr documents these in
# its source; the most common ones are:
#
#   * ``""`` / missing  — new file, not yet picked up.
#   * ``"Currently processing"`` — running.
#   * ``"Transcode success"`` — completed.
#   * ``"Transcode error"`` — failed.
#
# Anything not in the map flows through as ``"unknown"`` so the
# worker keeps polling rather than guessing.
_TDARR_STATE_TO_AUDITARR: dict[str, str] = {
    "": "pending",
    "queued": "pending",
    "currently processing": "running",
    "transcode success": "completed",
    "transcode error": "failed",
}


class TdarrProvider(IntegrationProvider):
    kind = "tdarr"
    label = "Tdarr"
    config_schema: dict[str, Any] = {
        "type": "object",
        "required": ["base_url"],
        "properties": {
            "base_url": {
                "type": "string",
                "title": "Server URL",
                "description": "e.g. http://tdarr.local:8265",
            },
            "verify_ssl": {"type": "boolean", "title": "Verify TLS", "default": True},
            "timeout_seconds": {
                "type": "integer",
                "title": "Timeout (s)",
                "default": 20,
                "minimum": 1,
                "maximum": 120,
            },
            "path_mappings": PATH_MAPPINGS_SCHEMA_FRAGMENT,
        },
    }
    # Token is optional — empty string is allowed for builds without auth.
    # We declare it so the operator can supply one when needed, but the
    # manager treats empty/missing as "no auth header".
    secret_fields: tuple[str, ...] = ()

    def __init__(self, log: Any) -> None:
        self._log = log

    def _client(self, config: IntegrationConfig) -> httpx.AsyncClient:
        base_url = str(config.options.get("base_url", "")).rstrip("/")
        if not base_url:
            raise ValueError("Tdarr integration is missing 'base_url'")
        headers = {"Accept": "application/json"}
        token = str(config.secrets.get("token", "")).strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return async_client(
            base_url=base_url,
            timeout=float(config.options.get("timeout_seconds", 20)),
            verify=bool(config.options.get("verify_ssl", True)),
            headers=headers,
        )

    # ── IntegrationProvider ──────────────────────────────────────
    async def healthcheck(self, config: IntegrationConfig) -> HealthReport:
        try:
            async with self._client(config) as client:
                response = await client.get("/api/v2/status")
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            return HealthReport(status="error", detail=f"HTTP error: {exc}")
        except ValueError as exc:
            return HealthReport(status="error", detail=str(exc))

        # Tdarr returns either a top-level dict or a list of nodes. Normalize.
        nodes: list[dict[str, Any]] = []
        if isinstance(payload, list):
            nodes = payload
        elif isinstance(payload, dict):
            nodes = payload.get("nodes") or [payload]

        offline = [n for n in nodes if isinstance(n, dict) and n.get("status") == "offline"]
        version = next(
            (n.get("version") for n in nodes if isinstance(n, dict) and n.get("version")),
            None,
        )
        status = "ok" if not offline else "degraded"
        detail = (
            f"{len(nodes) - len(offline)} of {len(nodes)} node(s) online"
            if nodes
            else "Tdarr responded"
        )
        return HealthReport(
            status=status,
            detail=detail,
            metadata={"version": version, "nodes": len(nodes)},
        )

    async def discover_libraries(
        self, config: IntegrationConfig
    ) -> list[DiscoveredLibrary]:
        async with self._client(config) as client:
            # Tdarr's CRUD endpoint pages collections.
            response = await client.post(
                "/api/v2/cruddb",
                json={
                    "data": {
                        "collection": "LibrarySettingsJSONDB",
                        "mode": "getAll",
                    }
                },
            )
            response.raise_for_status()
            payload = response.json() or []

        out: list[DiscoveredLibrary] = []
        for lib in payload if isinstance(payload, list) else []:
            if not isinstance(lib, dict):
                continue
            root = lib.get("folder")
            if not root:
                continue
            # Tdarr libraries don't carry a kind; treat them as mixed and let
            # the operator pick what to do on promote.
            out.append(
                DiscoveredLibrary(
                    upstream_id=str(lib.get("_id") or lib.get("id") or ""),
                    name=str(lib.get("name") or root.rstrip("/").rsplit("/", 1)[-1]),
                    kind="mixed",
                    root_path=str(root),
                    metadata={
                        "scan_found_count": lib.get("scanFoundCount"),
                        "transcode_queue": lib.get("transcodeQueue"),
                    },
                )
            )
        return out

    async def sync_tags(self, _config: IntegrationConfig) -> list[TagSync]:
        return []

    # ── Stage 08 (v1.7) — transcode hand-off ─────────────────────
    async def submit_transcode_job(
        self,
        config: IntegrationConfig,
        job_spec: TranscodeJobSpec,
    ) -> JobSubmitResult:
        """Queue a file in Tdarr for transcoding.

        Tdarr v2's transcode queue is populated from rows in the
        ``FileJSONDB`` collection where ``TranscodeDecisionMaker ==
        "Transcode"``. Rows are normally created by Tdarr's own
        library scanner (every library configured in Tdarr enumerates
        its folder, ffprobes each file, and creates the row). Tdarr's
        UI then renders the "Transcode Queue" tab as
        ``FileJSONDB.filter(TranscodeDecisionMaker == "Transcode")``.
        Workers pull from that queue, run the plugin / flow named in
        ``transcodeChosenPlugin``, and update the row when done.
        Critically: Tdarr DOES NOT process arbitrary inserts — only
        rows the scanner created (with ffProbe data + DB pointing at
        the library) get picked up.
        Pre-PR shape sent ``mode=insert`` with the Auditarr UUID as
        ``docID`` and only five fields populated (``file``, ``DB``,
        ``transcodeChosenPlugin``, ``auditarr_item_id``,
        ``auditarr_transcode_scope``). Tdarr accepted the HTTP call
        and stored the row, but with no ffProbeData and no library
        backref the workers ignored it forever. Auditarr's status
        showed "routed", the operator opened Tdarr's UI, and the
        Transcode Queue was empty — that's exactly the symptom this
        PR fixes.
        The correct shape: ``mode=update``, ``docID=<tdarr-path>``
        (file path *as Tdarr sees it* — apply path_mappings inverse
        so the operator can host Auditarr and Tdarr on different
        mount roots), and ``obj`` flips ``TranscodeDecisionMaker``
        to ``"Transcode"`` + sets ``transcodeChosenPlugin`` to the
        operator-picked plugin/flow. The pre-existing scanner row
        keeps its ffProbeData, library backref, codec metadata, etc.,
        so Tdarr's workers can do real work.
        The upstream_job_id we return is the Tdarr-side path, which
        is also FileJSONDB's primary key — that lets the polling
        code look the row up directly to read transcodeStage /
        transcodePercent.
        Failure modes surfaced as ``rejected`` (don't retry):
        * No ``provider_profile_id`` on the job spec — operator must
          pick a Tdarr plugin in the Auditarr profile.
        * File not in FileJSONDB even after path mapping — usually
          means Tdarr's library either doesn't cover the file's
          directory at all, or it's there but ``processLibrary`` is
          off so the scan hasn't run. Surface a hint pointing the
          operator at the right library setting.
        """
        provider_profile_id = job_spec.metadata.get("provider_profile_id")
        if not provider_profile_id or not isinstance(provider_profile_id, str):
            return JobSubmitResult(
                status="rejected",
                detail=(
                    "Tdarr requires a provider profile id (the Tdarr "
                    "plugin name). Edit the Auditarr profile and pick "
                    "one from the plugin list."
                ),
            )

        # Translate Auditarr's view of the path → Tdarr's view via
        # ``path_mappings``. Identity (no rules / no match) is the
        # common case for hosts where both apps see the file at the
        # same path. ``remap_path_inverse`` is the Auditarr → provider
        # direction, matching what the Plex provider uses for the
        # same purpose.
        mappings = parse_mappings(config.options.get("path_mappings"))
        tdarr_path = remap_path_inverse(job_spec.input_path, mappings)
        # Candidate paths to try in order: raw, os.path.normpath
        # (collapses ``//`` and ``./``), Unicode NFC + NFD variants
        # (Tdarr stores whatever its scanner saw; the local FS may
        # report a differently-normalized form). Stop at the first
        # candidate Tdarr recognises.
        import os.path
        import unicodedata

        path_candidates: list[str] = []
        seen: set[str] = set()
        for variant in (
            tdarr_path,
            os.path.normpath(tdarr_path),
            unicodedata.normalize("NFC", tdarr_path),
            unicodedata.normalize("NFD", tdarr_path),
        ):
            if variant and variant not in seen:
                seen.add(variant)
                path_candidates.append(variant)

        try:
            async with self._client(config) as client:
                # Confirm the row exists on Tdarr's side. ``getById``
                # against ``FileJSONDB`` uses the file path as the
                # primary key — but the exact form Tdarr stored is
                # OS / scanner dependent. Try each candidate; first
                # match wins. If none match the operator's library
                # really isn't indexed.
                existing: dict[str, Any] | None = None
                matched_path: str | None = None
                for candidate in path_candidates:
                    lookup_resp = await client.post(
                        "/api/v2/cruddb",
                        json={
                            "data": {
                                "collection": "FileJSONDB",
                                "mode": "getById",
                                "docID": candidate,
                            }
                        },
                    )
                    lookup_resp.raise_for_status()
                    try:
                        candidate_row = lookup_resp.json()
                    except ValueError:
                        candidate_row = None
                    if (
                        isinstance(candidate_row, dict)
                        and candidate_row.get("_id")
                    ):
                        existing = candidate_row
                        matched_path = candidate
                        break

                if existing is None or matched_path is None:
                    return JobSubmitResult(
                        status="rejected",
                        detail=(
                            f"Tdarr has no FileJSONDB row for any of "
                            f"{path_candidates!r}. Tdarr only processes "
                            "files its own library scanner has "
                            "indexed — ensure Tdarr has a library "
                            "covering this file's directory with "
                            "``processLibrary`` turned on, run a "
                            "scan, then retry. If Tdarr sees the "
                            "file at a different path than Auditarr "
                            "does, set path_mappings on this "
                            "integration."
                        ),
                    )

                # Flip the existing row into the transcode queue.
                # The update shape: docID = file path (FileJSONDB
                # primary key), obj = the fields we're changing.
                # Tdarr v2's cruddb accepts ``mode=update`` and merges
                # ``obj`` into the existing document; fields we don't
                # touch are preserved.
                #
                # Only clear ``holdUntil`` when it's currently blocking
                # (>= now in ms). Otherwise we'd silently un-pause a
                # row the operator deliberately held in Tdarr's UI.
                import time as _time

                now_ms = int(_time.time() * 1000)
                obj: dict[str, Any] = {
                    "TranscodeDecisionMaker": "Transcode",
                    "transcodeChosenPlugin": provider_profile_id,
                    "bumped": True,
                    "auditarr_item_id": job_spec.item_id,
                    "auditarr_transcode_scope": (
                        job_spec.transcode_scope
                    ),
                }
                current_hold = existing.get("holdUntil")
                if (
                    isinstance(current_hold, (int, float))
                    and current_hold > now_ms
                ):
                    obj["holdUntil"] = 0
                update_resp = await client.post(
                    "/api/v2/cruddb",
                    json={
                        "data": {
                            "collection": "FileJSONDB",
                            "mode": "update",
                            "docID": matched_path,
                            "obj": obj,
                        }
                    },
                )
                update_resp.raise_for_status()
        except httpx.HTTPError as exc:
            return JobSubmitResult(
                status="error",
                detail=f"Tdarr HTTP error: {exc!s}",
            )

        # The Tdarr-side path doubles as the upstream job id — it's
        # FileJSONDB's primary key, stable for the file's lifetime,
        # and what ``get_transcode_job_status`` queries.
        return JobSubmitResult(
            status="accepted",
            upstream_job_id=tdarr_path,
            detail=f"queued in Tdarr (file marked Transcode, plugin={provider_profile_id})",
        )

    async def list_transcode_profiles(
        self, config: IntegrationConfig
    ) -> list[TranscodeProfileSummary]:
        """Enumerate Tdarr's available transcode plugins.

        Plan §438. Each plugin is one of:
          * a built-in Tdarr plugin (e.g. ``Tdarr_Plugin_MC93_Migz1``).
          * a community plugin (Tdarr ships a community pack).
          * a custom plugin the operator wrote.

        We treat all three the same: each is a row in
        ``PluginsJSONDB`` with an ``id`` + a ``name`` + a
        description. The Auditarr profile editor renders the list
        and stores the chosen id in the profile's settings.
        """
        try:
            async with self._client(config) as client:
                # v1.9 audit fix (OP-13) — try plugins first
                # (legacy Tdarr), then flows (Tdarr v2 "flows"
                # surface). Both use the same cruddb endpoint
                # with different collection names. Some Tdarr
                # builds also wrap payloads in {"data": [...]};
                # the parser below tolerates both list and
                # wrapped-list responses.
                discovered: list[dict[str, Any]] = []
                for collection in ("PluginsJSONDB", "FlowsJSONDB"):
                    try:
                        response = await client.post(
                            "/api/v2/cruddb",
                            json={
                                "data": {
                                    "collection": collection,
                                    "mode": "getAll",
                                }
                            },
                        )
                        response.raise_for_status()
                        payload = response.json() or []
                    except httpx.HTTPError as exc:
                        # Tdarr v2 builds reject ``PluginsJSONDB``
                        # with a 400 (the collection no longer exists
                        # — flows replaced it). That's not an error
                        # condition; surface at INFO so an operator
                        # tracing "why is my picker empty" sees the
                        # negotiation result in the system log without
                        # having to flip log levels.
                        if self._log is not None:
                            level = (
                                self._log.info
                                if collection == "PluginsJSONDB"
                                else self._log.debug
                            )
                            level(
                                "tdarr.profiles.collection_unavailable",
                                collection=collection,
                                error=str(exc),
                                hint=(
                                    "Tdarr v2 dropped PluginsJSONDB in "
                                    "favour of FlowsJSONDB; falling "
                                    "through to flows."
                                    if collection == "PluginsJSONDB"
                                    else None
                                ),
                            )
                        continue
                    except ValueError:
                        continue
                    # Some Tdarr versions wrap responses in {"data": [...]};
                    # newer ones return the array directly. Handle both.
                    if isinstance(payload, dict):
                        if isinstance(payload.get("data"), list):
                            items = payload["data"]
                        else:
                            items = [payload]
                    elif isinstance(payload, list):
                        items = payload
                    else:
                        continue
                    for item in items:
                        if isinstance(item, dict):
                            # Tag the source so the picker can
                            # render "(plugin)" vs "(flow)".
                            item.setdefault("_collection", collection)
                            discovered.append(item)
        except httpx.HTTPError:
            return []

        out: list[TranscodeProfileSummary] = []
        for plugin in discovered:
            plugin_id = plugin.get("id") or plugin.get("_id")
            if not plugin_id:
                continue
            name = plugin.get("Name") or plugin.get("name") or str(plugin_id)
            description = plugin.get("Description") or plugin.get("description")
            collection = plugin.get("_collection", "")
            # Suffix the rendered name with "(flow)" for FlowsJSONDB
            # entries so operators see the distinction in the
            # picker dropdown.
            display_name = str(name)
            if collection == "FlowsJSONDB":
                display_name += " (flow)"
            out.append(
                TranscodeProfileSummary(
                    id=str(plugin_id),
                    name=display_name,
                    description=str(description) if description else None,
                    metadata={
                        "Type": plugin.get("Type"),
                        "Stage": plugin.get("Stage"),
                        "Collection": collection,
                    },
                )
            )
        return out

    async def get_transcode_job_status(
        self,
        config: IntegrationConfig,
        upstream_job_id: str,
    ) -> TranscodeJobStatus:
        """Poll Tdarr for one file's current transcode state.

        The ``upstream_job_id`` is the file path (FileJSONDB primary
        key) that ``submit_transcode_job`` returned. We GET the row
        and inspect ``transcodeStage`` + ``TranscodeDecisionMaker``
        — Tdarr's worker clears ``TranscodeDecisionMaker`` to
        ``"Not required"`` (or similar) once the plugin runs to
        completion, and stamps ``transcodeStage`` with the outcome
        string. Map those to Auditarr's status enum via
        ``_TDARR_STATE_TO_AUDITARR``; unknown values flow through
        as ``"unknown"`` so the worker keeps polling rather than
        committing to a wrong terminal state.
        """
        try:
            async with self._client(config) as client:
                response = await client.post(
                    "/api/v2/cruddb",
                    json={
                        "data": {
                            "collection": "FileJSONDB",
                            "mode": "getById",
                            "docID": upstream_job_id,
                        }
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            return TranscodeJobStatus(
                status="unknown",
                detail=f"Tdarr HTTP error: {exc!s}",
            )
        except ValueError as exc:
            return TranscodeJobStatus(status="unknown", detail=str(exc))

        # Tdarr may return the doc directly or wrapped in {docs:[doc]}.
        doc: dict[str, Any] | None = None
        if isinstance(payload, dict):
            if isinstance(payload.get("docs"), list) and payload["docs"]:
                first = payload["docs"][0]
                if isinstance(first, dict):
                    doc = first
            else:
                doc = payload
        elif isinstance(payload, list) and payload:
            first = payload[0]
            if isinstance(first, dict):
                doc = first

        if doc is None:
            return TranscodeJobStatus(
                status="unknown",
                detail="Tdarr returned an empty/unparseable payload",
            )

        raw_stage = str(doc.get("transcodeStage") or "").strip().lower()
        mapped = _TDARR_STATE_TO_AUDITARR.get(raw_stage, "unknown")

        # Tdarr emits a per-file ``transcodePercent`` (0..100) when
        # actively running; surface it through so the optimization
        # API can pass through real-time progress.
        progress: int | None = None
        try:
            pct = doc.get("transcodePercent")
            if pct is not None:
                progress = max(0, min(100, int(pct)))
        except (TypeError, ValueError):
            progress = None

        return TranscodeJobStatus(
            status=mapped,
            detail=raw_stage or None,
            progress_pct=progress,
            metadata={
                "transcodeStage": raw_stage,
                "_id": doc.get("_id") or doc.get("id"),
            },
        )


# ── v1.9 Stage 8.2 — Tdarr handoff helpers ──────────────────────


# Codec keywords we look for in Tdarr plugin names + descriptions
# to bias the score. The numeric weights are calibrated so that
# a plugin whose name contains the target codec wins over one
# that merely mentions it in the description.
_CODEC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "h264": ("h264", "h.264", "x264", "avc"),
    "h265": ("h265", "h.265", "x265", "hevc"),
    "av1": ("av1",),
    "vp9": ("vp9",),
}

_HARDWARE_KEYWORDS: tuple[str, ...] = (
    "nvenc",
    "qsv",
    "quicksync",
    "vaapi",
    "videotoolbox",
    "amf",
)


def score_stack(
    plugin: dict[str, Any],
    *,
    target_codec: str | None = None,
    prefer_hardware: bool = False,
) -> int:
    """v1.9 Stage 8.2 — score a Tdarr plugin against a transcode
    intent.

    Tdarr's plugin list is operator-specific (community plugins,
    custom plugins, built-ins all mixed); without a structured
    output-codec field on every entry, picking automatically is
    a heuristic. This scorer ranks by:

      * +20 if ``target_codec`` is in the plugin name.
      * +10 if ``target_codec`` is in the plugin description.
      * +5  if any hardware acceleration keyword is present AND
            ``prefer_hardware`` is True.
      * +2  if the plugin's ``Stage`` is the conventional
            ``Pre-processing`` stage (Tdarr's most common
            transcode stage; rules out ``Pre-cache`` /
            ``Post-processing`` / etc.).

    Returns 0 when nothing matched — operators get a stable
    "no auto-pick" signal rather than a random tiebreaker.

    Pure function; no I/O. Designed to be cheap to call across
    every plugin in the list so the caller can sort.
    """
    name = str(plugin.get("Name") or plugin.get("name") or "").lower()
    desc = str(
        plugin.get("Description") or plugin.get("description") or ""
    ).lower()
    stage = str(plugin.get("Stage") or "").lower()

    score = 0
    matched_codec = False

    if target_codec:
        target_norm = target_codec.lower().strip()
        keywords = _CODEC_KEYWORDS.get(target_norm, (target_norm,))
        if any(k in name for k in keywords):
            score += 20
            matched_codec = True
        elif any(k in desc for k in keywords):
            score += 10
            matched_codec = True

    if prefer_hardware:
        haystack = name + " " + desc
        if any(hk in haystack for hk in _HARDWARE_KEYWORDS):
            score += 5

    # The stage bonus only adds signal when we already have a
    # codec or hardware reason to consider this plugin —
    # otherwise every plugin gets +2 and the score noise drowns
    # out genuine matches.
    if matched_codec and ("pre-processing" in stage or "pre processing" in stage):
        score += 2

    return score


def pick_best_plugin(
    plugins: list[dict[str, Any]],
    *,
    target_codec: str | None = None,
    prefer_hardware: bool = False,
) -> dict[str, Any] | None:
    """v1.9 Stage 8.2 — convenience wrapper over ``score_stack``.

    Returns the highest-scoring plugin whose score is > 0, or
    None when nothing matched. We don't fall back to the
    first-alphabetical plugin: the calling rule should pass an
    explicit ``provider_profile_id`` rather than picking
    randomly when the heuristic is uncertain.
    """
    if not plugins:
        return None
    scored = [
        (score_stack(p, target_codec=target_codec, prefer_hardware=prefer_hardware), p)
        for p in plugins
        if isinstance(p, dict)
    ]
    scored.sort(key=lambda kv: kv[0], reverse=True)
    if not scored or scored[0][0] <= 0:
        return None
    return scored[0][1]


def build_output_name(
    *,
    input_path: str,
    target_codec: str | None = None,
    suffix: str | None = None,
) -> str:
    """v1.9 Stage 8.2 — derive an output filename for a Tdarr
    transcode.

    Tdarr's plugins do their own output naming by default —
    this helper exists for two distinct use cases:

      1. Operators who want Auditarr to preview the expected
         post-transcode name on the queue card before the job
         runs.
      2. Plugins / flows that respect a hint key like
         ``output_name`` in the job document.

    Rules:
      * Replace the extension with ``.mkv`` (Tdarr's default
        container for video re-encodes).
      * If ``target_codec`` is supplied, append ``.<codec>``
        before the extension (so ``Movie.mkv`` becomes
        ``Movie.hevc.mkv``).
      * If ``suffix`` is supplied, append it before any
        codec hint (so the operator's "transcoded" suffix
        renders as ``Movie.transcoded.hevc.mkv``).
      * Path components above the filename are preserved.

    Pure function; idempotent on already-formatted names so a
    re-run on the same path returns the same output."""
    import os

    head, tail = os.path.split(input_path or "")
    if not tail:
        return input_path
    stem, _ext = os.path.splitext(tail)
    parts = [stem]
    if suffix:
        s = suffix.strip().lstrip(".")
        if s and s.lower() not in stem.lower():
            parts.append(s)
    if target_codec:
        c = target_codec.strip().lower().lstrip(".")
        if c and c not in stem.lower():
            parts.append(c)
    new_name = ".".join(parts) + ".mkv"
    return os.path.join(head, new_name) if head else new_name


def register(context: PluginContext) -> Plugin:
    context.register_integration(TdarrProvider(log=context.logger()))
    return Plugin(context)
