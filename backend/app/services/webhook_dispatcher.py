"""Webhook event dispatcher (Stage 19 audit follow-up).

Maps per-service webhook payloads to repository actions:

  Sonarr  Download / Rename        → reprobe + hash
  Sonarr  EpisodeFileDelete        → remove
  Radarr  Download / Rename        → reprobe + hash
  Radarr  MovieFileDelete          → remove
  Plex    library.new              → reprobe + hash
  Plex    *                        → ignored
  Jellyfin ItemAdded / ItemUpdated → reprobe + hash
  Jellyfin ItemRemoved             → remove

Any unrecognized event is logged at INFO and 200 OK is returned —
upstreams retry on non-2xx, and we don't want to cause a retry
storm because Sonarr fired ``Test`` or some new event type we
haven't mapped yet.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.integrations.path_mapping import parse_mappings, remap_path
from app.models.integration import Integration

log = get_logger("auditarr.webhooks.dispatch", category="webhooks")


@dataclass(slots=True)
class WebhookOutcome:
    """What the dispatcher actually did, surfaced for testing and
    operator-visible response bodies."""

    kind: str
    event: str
    action: str  # "reprobe" | "remove" | "ignored"
    paths: list[str]
    detail: str = ""


# ── Event extraction ────────────────────────────────────────────
def _extract_sonarr(payload: dict[str, Any]) -> tuple[str, list[str]]:
    """Return ``(event_type, upstream_paths)`` for a Sonarr payload."""
    event_type = str(payload.get("eventType") or "").strip()
    paths: list[str] = []
    # Download / Rename: episodeFile + episodeFiles arrays.
    ef = payload.get("episodeFile")
    if isinstance(ef, dict) and ef.get("path"):
        paths.append(str(ef["path"]))
    for entry in payload.get("episodeFiles") or []:
        if isinstance(entry, dict) and entry.get("path"):
            paths.append(str(entry["path"]))
    return event_type, [p for p in paths if p]


def _extract_radarr(payload: dict[str, Any]) -> tuple[str, list[str]]:
    event_type = str(payload.get("eventType") or "").strip()
    paths: list[str] = []
    mf = payload.get("movieFile")
    if isinstance(mf, dict) and mf.get("path"):
        paths.append(str(mf["path"]))
    return event_type, [p for p in paths if p]


def _extract_plex(payload: dict[str, Any]) -> tuple[str, list[str]]:
    """Plex's payload shape is ``{event: "library.new", Metadata: {...}}``.
    For ``library.new`` events the new item lives in ``Metadata`` —
    look for ``Media[].Part[].file`` (Plex's path field)."""
    event_type = str(payload.get("event") or "").strip()
    paths: list[str] = []
    metadata = payload.get("Metadata") or {}
    for media_entry in metadata.get("Media") or []:
        for part in (media_entry or {}).get("Part") or []:
            if isinstance(part, dict) and part.get("file"):
                paths.append(str(part["file"]))
    return event_type, [p for p in paths if p]


def _extract_jellyfin(payload: dict[str, Any]) -> tuple[str, list[str]]:
    """Jellyfin's plugin sends ``NotificationType: "ItemAdded"`` /
    ``"ItemRemoved"`` etc., with the item under ``Item``."""
    event_type = str(payload.get("NotificationType") or "").strip()
    paths: list[str] = []
    item = payload.get("Item") or {}
    if isinstance(item, dict) and item.get("Path"):
        paths.append(str(item["Path"]))
    return event_type, [p for p in paths if p]


def _extract_bazarr(payload: dict[str, Any]) -> tuple[str, list[str]]:
    """Bazarr sends a flat custom payload on subtitle download /
    upgrade. Common fields seen in the wild:

      * ``event``: one of ``download``, ``upgrade``, ``manual``,
        ``score``, ``upload`` — anything subtitle-shaped.
      * ``path``: full path to the **video file** the subtitle was
        attached to (Bazarr's own ``$Subtitles`` substitution).
        This is the canonical anchor for our partial-scan logic —
        we walk the folder that holds the video, picking up the
        sidecar subtitle the operator just downloaded.

    Older Bazarr custom-notification configs may use ``subtitles``
    for the sidecar path; we also accept that.
    """
    event_type = str(payload.get("event") or payload.get("notification") or "").strip()
    paths: list[str] = []
    # Anchor on the video file (so the partial scan picks up the
    # newly-placed subtitle sidecar in the same directory).
    if payload.get("path"):
        paths.append(str(payload["path"]))
    # Fallback: the subtitle sidecar itself.
    if payload.get("subtitles"):
        paths.append(str(payload["subtitles"]))
    return event_type, [p for p in paths if p]


_EXTRACTORS = {
    "sonarr": _extract_sonarr,
    "radarr": _extract_radarr,
    "plex": _extract_plex,
    "jellyfin": _extract_jellyfin,
    "bazarr": _extract_bazarr,
}

# Event → action lookup. Anything not here defaults to "ignored".
_ACTIONS: dict[tuple[str, str], str] = {
    ("sonarr", "Download"): "reprobe",
    ("sonarr", "Rename"): "reprobe",
    ("sonarr", "EpisodeFileDelete"): "remove",
    ("radarr", "Download"): "reprobe",
    ("radarr", "Rename"): "reprobe",
    ("radarr", "MovieFileDelete"): "remove",
    ("plex", "library.new"): "reprobe",
    ("jellyfin", "ItemAdded"): "reprobe",
    ("jellyfin", "ItemUpdated"): "reprobe",
    ("jellyfin", "ItemRemoved"): "remove",
    # v1.10 — Bazarr subtitle events. ``download`` / ``upgrade`` /
    # ``manual`` all reprobe the video they wrap so the new
    # subtitle sidecar gets indexed. We treat every Bazarr event
    # the same way; subtitle-quality scoring isn't something we
    # branch on.
    ("bazarr", "download"): "reprobe",
    ("bazarr", "upgrade"): "reprobe",
    ("bazarr", "manual"): "reprobe",
    ("bazarr", "upload"): "reprobe",
    ("bazarr", "score"): "reprobe",
}


async def dispatch(
    *,
    kind: str,
    payload: dict[str, Any],
    integration: Integration,
    session: AsyncSession,
    ctx: dict[str, Any],
) -> WebhookOutcome:
    """Decode a webhook payload + dispatch the resulting action.

    ``ctx`` is the per-request context dict; the dispatcher pulls
    the scanner / repository factories from it so unit tests can
    inject stubs.
    """
    extractor = _EXTRACTORS.get(kind)
    if extractor is None:
        log.warning("webhook.unknown_kind", kind=kind)
        return WebhookOutcome(
            kind=kind, event="", action="ignored",
            paths=[], detail=f"unknown kind {kind!r}",
        )

    event_type, upstream_paths = extractor(payload)
    action = _ACTIONS.get((kind, event_type), "ignored")
    if action == "ignored" or not upstream_paths:
        log.info(
            "webhook.ignored",
            kind=kind, event_type=event_type, paths=len(upstream_paths),
        )
        return WebhookOutcome(
            kind=kind, event=event_type, action="ignored",
            paths=upstream_paths,
        )

    # Translate upstream paths through the integration's mappings.
    mappings = parse_mappings(
        (integration.config or {}).get("path_mappings")
    )
    local_paths = [remap_path(p, mappings) for p in upstream_paths]

    # Action handlers run via injectable callables so tests can
    # observe what was called without touching real scanner / repo.
    if action == "reprobe":
        handler = ctx.get("reprobe_path") or _noop_reprobe
        for p in local_paths:
            await handler(session=session, path=p, ctx=ctx)
    elif action == "remove":
        handler = ctx.get("remove_path") or _noop_remove
        for p in local_paths:
            await handler(session=session, path=p, ctx=ctx)

    return WebhookOutcome(
        kind=kind, event=event_type, action=action, paths=local_paths,
    )


# ── Default handlers ───────────────────────────────────────────
async def _evaluate_rules_for_path(
    *,
    session,
    ctx: dict[str, Any],
    path: str,
) -> None:
    """Sweep follow-up — run the rule engine against the single
    media file at ``path`` after a webhook-driven state change.

    Wraps :class:`RulesService.evaluate_files`. Failure is logged
    and swallowed: a rule-eval mishap must not 500 the webhook
    response — the upstream's only contract is "I told you, do
    your thing"; the indexing succeeded, severity stays at the
    pre-eval value until the next pass.

    Before this helper existed, the dispatcher's reprobe and
    remove branches both committed metadata + orphan changes but
    never re-evaluated rules. Operators with rules like "if file
    orphaned for >0d, notify" or "if new file with crit severity,
    queue VT lookup" saw nothing happen until the next full
    library scan (which v1.10 no longer auto-fires per
    ``library.auto_scan_enabled``).
    """
    from app.services.repositories.media import MediaRepository
    from app.services.rules_service import RulesService

    repo = MediaRepository(session)
    media_file = await repo.get_by_path(path)
    if media_file is None:
        return

    try:
        service = RulesService(
            session=session,
            event_bus=ctx["bus"],
            registry=ctx.get("registry"),
        )
        await service.evaluate_files([media_file])
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "webhook.rule_eval_failed",
            path=path,
            error=str(exc),
        )


async def _noop_reprobe(*, session, path: str, ctx: dict[str, Any]) -> None:
    """Default ``reprobe`` handler.

    Two paths:

    * **Known file** (already indexed under ``path``): schedule a
      single-file :class:`Scanner.reprobe_one`. Touches one file
      only.

    * **Unknown file** (brand new download — common after a Sonarr
      ``Download`` event for a new episode): kick a *folder-scoped*
      scan of the file's parent directory under whichever library
      covers that path. Walks just that one folder, NOT the whole
      library. This is the v1.10 fix for the prior behaviour where
      unknown-path webhooks logged + returned, leaving the new file
      unindexed until a future full scan (which we no longer
      auto-fire — see ``library.auto_scan_enabled``).

    Sweep follow-up — after either branch, run the rule engine
    against the single file we just touched. Previously the
    handler trusted a "per-file rules pass inside ``scan()``" that
    in fact didn't exist; the scanner only evaluates rules at the
    library level (and only when ``run_rules=True``), so newly-
    imported / upgraded files never picked up their severity from
    a webhook-driven scan.

    Hashing + VT lookup are deferred — the actual work is plugged
    in by the route handler so the dispatcher stays storage-clean.
    """
    from pathlib import Path as _Path

    from app.services.media.scanner import Scanner, ScanOptions
    from app.services.repositories.library import LibraryRepository
    from app.services.repositories.media import MediaRepository

    repo = MediaRepository(session)
    media_file = await repo.get_by_path(path)

    # Fall back to the process-wide ffprobe singleton when callers
    # don't thread it through ``ctx`` — without this the Scanner
    # holds ``None`` for ``self._ffprobe`` and crashes the first
    # time it tries to probe a file (regression seen on live: Sonarr
    # history-poll partial scans + /webhooks/sonarr handler both
    # built ``ctx`` without ``ffprobe``).
    from app.services.media import get_ffprobe_service as _get_ffprobe

    scanner = Scanner(
        session=session,
        event_bus=ctx["bus"],
        ffprobe=ctx.get("ffprobe") or _get_ffprobe(),
        registry=ctx.get("registry"),
    )

    if media_file is not None:
        # Known file — single-file reprobe is the tightest scope
        # we can offer.
        await scanner.reprobe_one(media_file)
        on_reprobed = ctx.get("on_reprobed")
        if on_reprobed is not None:
            # Fire-and-forget. We deliberately do NOT await — the
            # goal is to keep the webhook response fast.
            asyncio.create_task(on_reprobed(media_file_id=media_file.id))
        # Tell the frontend a single file changed so it refreshes
        # Files + dashboard counters without waiting for the next
        # full scan. Without this emit the operator sees stale
        # severity / probe data for *arr-imported files for up to
        # 30 s (the dashboard query's staleTime) — and longer if
        # nothing else triggers a refetch.
        bus = ctx.get("bus")
        if bus is not None:
            from app.events.types import DomainEvent

            await bus.publish(
                DomainEvent(
                    name="media.updated",
                    payload={
                        "media_id": media_file.id,
                        "library_id": media_file.library_id,
                        "path": path,
                        "source": "webhook",
                    },
                    source="webhooks",
                )
            )
        # Sweep follow-up — re-evaluate rules now that probe data
        # may have changed (codec swap on in-place upgrade, etc.).
        await _evaluate_rules_for_path(session=session, ctx=ctx, path=path)
        return

    # Unknown path — find the library this path lives under and
    # kick a folder-scoped scan of the parent directory. If no
    # library covers the path, log + drop (the webhook is for a
    # file we have no business indexing).
    libraries = await LibraryRepository(session).list_all(enabled_only=False)
    file_path = _Path(path)
    parent_dir = str(file_path.parent)
    covering = None
    for lib in libraries:
        try:
            file_path.resolve(strict=False).relative_to(
                _Path(lib.root_path).resolve(strict=False)
            )
        except ValueError:
            continue
        covering = lib
        break

    if covering is None:
        log.info(
            "webhook.reprobe_path_outside_libraries",
            path=path,
        )
        return

    # Webhook-triggered partial scans are always allowed — the
    # operator explicitly wired the webhook up. The
    # ``auto_scan_enabled`` gate only affects schedule-driven
    # scans; webhook scope is operator-attested.
    log.info(
        "webhook.reprobe_partial_scan",
        path=path,
        library_id=covering.id,
        scope_path=parent_dir,
    )
    await scanner.scan(
        covering,
        options=ScanOptions(
            mode="targeted",
            scope_path=parent_dir,
            # Webhook fan-in deliberately skips the library-wide
            # ``RulesService.evaluate_library`` pass — that would
            # re-scan thousands of rows on every Sonarr Download.
            # Per-file evaluation against the exact webhook path
            # fires in the follow-up call below.
            run_rules=False,
        ),
    )
    # Sweep follow-up — evaluate the one row the webhook actually
    # targeted. The folder-scoped scan above committed it; this
    # call computes severity + dispatches any matching actions.
    await _evaluate_rules_for_path(session=session, ctx=ctx, path=path)


async def _noop_remove(*, session, path: str, ctx: dict[str, Any]) -> None:
    """Default ``remove`` handler: mark the file orphaned + emit
    ``media.removed``. We don't hard-delete; that's a destructive
    operation reserved for the housekeeping job or explicit operator
    action. ``is_orphaned=True`` is the same shape a scan would
    apply if it noticed the file missing.

    Sweep follow-up — re-evaluate rules after the orphan mark so
    rules that match on ``is_orphaned`` (notify-on-orphan,
    queue-for-cleanup, etc.) actually fire from the webhook
    path. Without this, an ``EpisodeFileDelete`` from Sonarr
    silently shuffles the row to orphaned but never triggers any
    downstream action until the next library scan.
    """
    from app.services.repositories.media import MediaRepository

    repo = MediaRepository(session)
    media_file = await repo.get_by_path(path)
    if media_file is None:
        log.info("webhook.remove_unknown_path", path=path)
        return
    media_file.is_orphaned = True
    bus = ctx.get("bus")
    if bus is not None:
        from app.events.types import DomainEvent

        await bus.publish(
            DomainEvent(
                name="media.removed",
                payload={
                    "media_id": media_file.id,
                    "path": path,
                    "source": "webhook",
                },
                source="webhooks",
            )
        )
    # Sweep follow-up — re-evaluate rules now that the row is
    # orphaned. Operator rules keyed on ``is_orphaned`` rely on
    # this firing per-webhook.
    await _evaluate_rules_for_path(session=session, ctx=ctx, path=path)
