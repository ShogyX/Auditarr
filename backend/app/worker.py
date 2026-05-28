"""ARQ worker entrypoint.

Runs Auditarr background jobs (currently: library scans + integration
healthchecks) out of the API process so long scans don't tie up an HTTP
worker. Jobs are enqueued through Redis using ARQ's queue and consumed by
``arq app.worker.WorkerSettings``.

Usage::

    uv run arq app.worker.WorkerSettings
    # or inside the container:
    auditarr worker
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.core.logging import configure_logging, get_logger
from app.core.registry import get_registry
from app.core.settings import get_settings
from app.events.bus import get_event_bus
from app.integrations.manager import IntegrationManager
from app.security.secrets import get_secret_box
from app.services.media import Scanner, ScanOptions, get_ffprobe_service
from app.services.playback import PlaybackPoller
from app.services.repositories import IntegrationRepository, LibraryRepository
from app.storage.database import get_database
from app.utils.datetime import utcnow

log = get_logger("auditarr.worker", category="queue")

# Stage 16: which integration kinds support playback telemetry. The
# poller skips others to avoid spurious noise — Sonarr/Radarr/Bazarr
# don't implement ``fetch_playback_events`` and would just return [].
PLAYBACK_KINDS = {"plex", "jellyfin", "tracearr"}

# v1.10 sweep: which integration kinds support tick-based file-change
# polling. Both Sonarr and Radarr expose ``/api/v3/history``; Bazarr's
# subtitle-event surface is intentionally left as webhook-only for
# v1 because Bazarr doesn't publish a comparable monotonic history
# endpoint.
FILE_SYNC_KINDS = {"sonarr", "radarr"}


# ── Job functions ────────────────────────────────────────────
async def scan_library(
    ctx: dict[str, Any],
    library_id: str,
    *,
    mode: str = "full",
    follow_symlinks: bool = False,
    run_id: str | None = None,
    scope_path: str | None = None,
) -> dict[str, Any]:
    """Run a scan for a single library and return the report as a dict.

    When ``run_id`` is provided (the API enqueue path), the worker
    reuses the pre-created ScanRun row instead of creating a new one,
    so the row the API returned to the caller advances ``queued`` →
    ``running`` → terminal status. Older enqueues without a ``run_id``
    fall back to the legacy "create a new row" behaviour.
    """
    db = ctx["db"]
    bus = ctx["bus"]
    ffprobe = ctx["ffprobe"]

    async with db.session() as session:
        library = await LibraryRepository(session).get(library_id)
        if library is None:
            log.warning("worker.scan_library_missing", library_id=library_id)
            return {"status": "missing", "library_id": library_id}
        run = None
        if run_id is not None:
            from app.services.repositories import ScanRepository

            run = await ScanRepository(session).get(run_id)
            if run is None:
                log.warning(
                    "worker.scan_library_run_missing",
                    library_id=library_id,
                    run_id=run_id,
                )
            elif run.status != "queued":
                # Duplicate or stale enqueue: another worker already
                # advanced this row (or the reaper failed it). Don't
                # run a second scan against the same id.
                log.warning(
                    "worker.scan_library_run_not_queued",
                    library_id=library_id,
                    run_id=run_id,
                    status=run.status,
                )
                return {"status": run.status, "run_id": run.id}
        scanner = Scanner(session=session, event_bus=bus, ffprobe=ffprobe)
        report = await scanner.scan(
            library,
            options=ScanOptions(
                mode=mode,
                follow_symlinks=follow_symlinks,
                scope_path=scope_path,
            ),
            run=run,
        )
        await session.commit()

    log.info(
        "worker.scan_library_done",
        library_id=library_id,
        status=report.status,
        files_seen=report.files_seen,
    )
    return {
        "status": report.status,
        "run_id": report.run_id,
        "files_seen": report.files_seen,
        "files_added": report.files_added,
        "files_updated": report.files_updated,
        "files_orphaned": report.files_orphaned,
        "probe_failures": report.probe_failures,
        "error": report.error,
    }


async def healthcheck_integration(
    ctx: dict[str, Any], integration_id: str
) -> dict[str, Any]:
    """Run a healthcheck for one integration and persist the result."""
    db = ctx["db"]
    bus = ctx["bus"]
    registry = ctx["registry"]

    async with db.session() as session:
        integration = await IntegrationRepository(session).get(integration_id)
        if integration is None:
            return {"status": "missing", "integration_id": integration_id}
        manager = IntegrationManager(
            session=session,
            registry=registry,
            secret_box=get_secret_box(),
            event_bus=bus,
        )
        report = await manager.healthcheck(integration)
        await session.commit()

    return {
        "integration_id": integration_id,
        "status": report.status,
        "detail": report.detail,
    }


async def poll_integrations(ctx: dict[str, Any]) -> dict[str, Any]:
    """Cron tick: enqueue healthchecks for any integrations that are due.

    Runs every minute. An integration is "due" when its
    ``poll_interval_seconds`` has elapsed since the last healthcheck (or
    when it has never been checked).
    """
    db = ctx["db"]
    redis = ctx["redis"]

    enqueued: list[str] = []
    skipped = 0
    async with db.session() as session:
        rows = await IntegrationRepository(session).list_all(enabled_only=True)
        now = utcnow()
        for integration in rows:
            if integration.poll_interval_seconds <= 0:
                skipped += 1
                continue
            last = integration.health_checked_at
            if last is not None and (now - last).total_seconds() < integration.poll_interval_seconds:
                skipped += 1
                continue
            await redis.enqueue_job(
                "healthcheck_integration",
                integration.id,
                _job_id=f"hc:{integration.id}:{int(now.timestamp())}",
            )
            enqueued.append(integration.id)

    # v1.9.x — keep the Plex SSE listener set in sync with the
    # current set of enabled Plex integrations. Pre-fix, listeners
    # were spawned only at worker startup; an operator who added
    # a Plex integration / re-saved a token had to restart the
    # worker before live playback resumed. The reconciler is
    # cheap (one IntegrationRepository.list_all + set diff) and
    # piggybacks on the existing every-minute cadence.
    sse_reconciler_outcome: dict[str, int] | None = None
    listener_tasks = ctx.get("plex_listener_tasks")
    if isinstance(listener_tasks, dict):
        from app.worker_sse import reconcile_plex_listeners

        try:
            sse_reconciler_outcome = await reconcile_plex_listeners(
                listener_tasks, db=db, registry=ctx["registry"]
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "worker.sse.reconcile_failed",
                error=str(exc),
                error_type=type(exc).__name__,
            )

    log.info(
        "worker.poll_integrations",
        enqueued=len(enqueued),
        skipped=skipped,
        sse=sse_reconciler_outcome,
    )
    # v1.9.x — Compact return so arq's truncated tick log shows
    # the key counters first (sse + counts). Full enqueue id list
    # was rarely useful in the truncated form anyway.
    return {
        "sse": sse_reconciler_outcome,
        "enqueued": len(enqueued),
        "skipped": skipped,
    }


# ── Stage 16: playback telemetry tick ────────────────────────
async def poll_playback(ctx: dict[str, Any]) -> dict[str, Any]:
    """Poll Plex/Jellyfin for new playback events.

    Runs every 15 minutes by default. Throttled per-integration via
    each integration's ``poll_interval_seconds`` (separate from
    healthcheck cadence — playback polling tolerates longer gaps).

    Implementation: iterate every enabled Plex/Jellyfin integration,
    run ``PlaybackPoller.poll_one``, accumulate stats. Failures for
    one integration don't propagate to others.
    """
    db = ctx["db"]
    registry = ctx["registry"]
    event_bus = ctx["bus"]
    secret_box = get_secret_box()

    results: list[dict[str, Any]] = []
    # We open a fresh session per integration so a commit/rollback in
    # one doesn't propagate to others. The session-scoped
    # ``IntegrationManager`` matches the existing healthcheck pattern.
    async with db.session() as session:
        rows = await IntegrationRepository(session).list_all(enabled_only=True)
        candidates = [r for r in rows if r.kind in PLAYBACK_KINDS]

    for integration in candidates:
        async with db.session() as session:
            manager = IntegrationManager(
                session=session,
                registry=registry,
                secret_box=secret_box,
                event_bus=event_bus,
            )
            poller = PlaybackPoller(
                session=session, manager=manager, event_bus=event_bus
            )
            try:
                outcome = await poller.poll_one(integration)
                results.append(
                    {
                        "integration_id": outcome.integration_id,
                        "fetched": outcome.fetched,
                        "inserted": outcome.inserted,
                        "drift": outcome.drift_suspected,
                        "error": outcome.error,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "worker.poll_playback.failed",
                    integration_id=integration.id,
                    error=str(exc),
                )
                results.append(
                    {"integration_id": integration.id, "error": str(exc)}
                )

    # v1.9.x — Tracearr reconciler. Tracearr emits pseudo-paths
    # (``tracearr://...``) that never join media_files.path, so
    # every Tracearr PlaybackEvent lands with media_file_id=NULL.
    # The analyzer filters NOT NULL, silently excluding 100% of
    # Tracearr playback from rule suggestions. The reconciler
    # parses the pseudo-path back into media identity and matches
    # MediaFile.filename via cross-source pairing + title
    # heuristics. Runs in-line here (not as its own cron tick)
    # because it should always run after a Tracearr poll; doing
    # it on a separate cadence buys nothing and means freshly-
    # imported Tracearr events sit unreconciled for up to 15
    # minutes.
    reconciler_outcome: dict[str, int] | None = None
    if any(r.get("integration_id") for r in results):
        async with db.session() as session:
            from app.services.playback.tracearr_reconciler import (
                reconcile_tracearr_playback,
            )

            try:
                outcome = await reconcile_tracearr_playback(session)
                reconciler_outcome = {
                    "examined": outcome.examined,
                    "matched_cross_source": outcome.matched_cross_source,
                    "matched_title_heuristic": outcome.matched_title_heuristic,
                    "unmatched": outcome.unmatched,
                }
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "worker.tracearr_reconciler.failed",
                    error=str(exc),
                    error_type=type(exc).__name__,
                )

    log.info(
        "worker.poll_playback",
        integrations=len(results),
        total_inserted=sum(int(r.get("inserted") or 0) for r in results),
        reconciler=reconciler_outcome,
    )
    # v1.9.x — Put the reconciler stats FIRST in the return dict
    # and slim per-integration results to just the integration_id
    # so arq's job-completion log line (truncated at ~100 chars)
    # surfaces the values an operator cares about. ARQ logs the
    # return value via stdlib's logger which propagates to root —
    # this is the most reliable path to the shared log file.
    compact_results = [
        {
            "id": r.get("integration_id", "?")[:8],
            "fetched": r.get("fetched"),
            "inserted": r.get("inserted"),
        }
        for r in results
    ]
    return {
        "reconciler": reconciler_outcome,
        "results": compact_results,
    }


# ── Stage 16 Turn 2: daily analyzer tick ────────────────────
async def analyze_playback(ctx: dict[str, Any]) -> dict[str, Any]:
    """Daily cron: run the playback analyzer and emit/refresh rule
    suggestions. Runs once per day at 03:00 UTC so analyses are
    deterministic across deployments and don't compete with peak
    polling traffic.

    Errors are isolated to this tick — they shouldn't take the worker
    down. The next day's run gets a fresh shot.
    """
    db = ctx["db"]
    from app.services.playback import PlaybackAnalyzer

    async with db.session() as session:
        analyzer = PlaybackAnalyzer(session=session)
        try:
            outcome = await analyzer.analyze()
        except Exception as exc:  # noqa: BLE001
            log.warning("worker.analyze_playback.failed", error=str(exc))
            return {"error": str(exc)}

    log.info(
        "worker.analyze_playback",
        examined=outcome.examined_events,
        created=outcome.suggestions_created,
        too_few=outcome.skipped_too_few_events,
    )
    return {
        "examined_events": outcome.examined_events,
        "suggestions_created": outcome.suggestions_created,
        "candidates_generated": outcome.candidates_generated,
        "skipped_too_few_events": outcome.skipped_too_few_events,
    }


# ── v1.10: proactive engine tick ─────────────────────────────
async def proactive_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Daily cron: run the proactive engine + auto-approval pipeline.

    Schedule is staggered against ``analyze_playback`` (03:00 UTC)
    so the two analyzers don't contend for the same playback_events
    read window. The proactive engine reads ``PlaybackDevice``
    aggregates + ``operator_context`` rather than scanning
    ``playback_events`` directly, so the load is light — but the
    one-hour offset keeps logs readable.

    Errors are caught and surfaced through the return value rather
    than re-raised; an arq cron that crashes can poison the worker
    until the next restart, and the operator's review queue
    losing one day of suggestions is less bad than the worker
    going down."""
    db = ctx["db"]
    from app.services.proactive import ProactiveAutoApprovalService

    async with db.session() as session:
        svc = ProactiveAutoApprovalService(session=session)
        try:
            result = await svc.run_once()
        except Exception as exc:  # noqa: BLE001
            log.warning("worker.proactive_tick.failed", error=str(exc))
            return {"error": str(exc)}

    log.info(
        "worker.proactive_tick",
        generated=result.suggestions_generated,
        persisted=result.suggestions_persisted,
        deployed=result.rules_auto_deployed,
        blocked_by_cap=result.rules_blocked_by_concurrency_cap,
    )
    return {
        "suggestions_generated": result.suggestions_generated,
        "suggestions_persisted": result.suggestions_persisted,
        "rules_auto_deployed": result.rules_auto_deployed,
        "rules_blocked_by_concurrency_cap": (
            result.rules_blocked_by_concurrency_cap
        ),
        "auto_approve_active": result.auto_approve_active,
    }


# ── Lifecycle ────────────────────────────────────────────────
async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings)

    # ── SSL sanity check (v1.7.2) ──────────────────────────
    # See app/main.py for the why. Same check, same non-fatal
    # behaviour: the worker process is where playback polling
    # and integration healthchecks run, so a missing CA bundle
    # hurts the worker most. Probing here makes the
    # misconfiguration loud at boot rather than letting
    # every poll-tick log the same cryptic FileNotFoundError.
    from app.core.ssl_bundle import startup_sanity_check

    startup_sanity_check(fatal=False)

    db = get_database()
    await db.connect()

    # Connect the storage-side Redis client so any code path that
    # reaches for ``get_redis()`` finds a live connection. Without
    # this the worker's event bus could not push events to the
    # ``auditarr.events.broadcast`` channel that the API's WS
    # manager bridges to browser clients — meaning the live scan
    # progress bar never updates while a scan runs in the worker.
    from app.storage.cache import get_redis as _get_redis

    await _get_redis().connect()

    # Load integration plugins so providers are registered. The worker
    # needs the same provider registry the API uses.
    from app.plugins.loader import get_plugin_loader

    loader = get_plugin_loader()
    await loader.discover_and_load(app=None)

    # Stage 21: apply persisted runtime overrides before the worker
    # starts processing jobs — otherwise the first scan would run
    # against env defaults even though the operator already lowered
    # the ffprobe timeout via the UI. Then subscribe to the reload
    # channel so subsequent API-side changes propagate here too.
    from app.services.runtime_settings import (
        load_and_apply_overrides,
        reload_listener,
    )

    async with db.session() as session:
        await load_and_apply_overrides(session, settings)

    # v1.10 — sweep orphan ffmpeg temp partials left over from a
    # previous worker SIGKILL. The atexit handler in
    # ffmpeg_runner terminates active children on a clean SIGTERM,
    # but SIGKILL bypasses that and leaves ``.auditarr.tmp.<token>.<ext>``
    # files behind. Without this sweep a subsequent transcode that
    # picks the same token (collision-improbable but not zero) would
    # collide on ``os.replace``.
    try:
        from pathlib import Path as _Path

        from sqlalchemy import select as _select

        from app.models.library import Library as _Library
        from app.optimization.ffmpeg_runner import sweep_stale_tmp_files

        async with db.session() as _session:
            _libs = (
                await _session.execute(_select(_Library))
            ).scalars().all()
        sweep_stale_tmp_files(
            [_Path(lib.root_path) for lib in _libs if lib.root_path]
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("worker.tmp_sweep_failed", error=str(exc))

    ctx["settings"] = settings
    ctx["db"] = db
    ctx["bus"] = get_event_bus()
    ctx["ffprobe"] = get_ffprobe_service()
    ctx["registry"] = get_registry()
    # Stash the reload listener task in the ctx so shutdown can
    # cancel it cleanly. ARQ does not provide a hook for this so we
    # roll our own here.
    ctx["settings_reload_task"] = asyncio.create_task(
        reload_listener(settings),
        name="worker-settings-reload-listener",
    )

    # ── v1.8.0 / Stage 17: Plex SSE listener tasks ─────────────
    # Spawn one long-running listener per enabled Plex integration.
    # Each task is supervised: if it dies (e.g. token rotated, Plex
    # disappeared from the network for an extended period), the
    # supervisor logs and respawns after backoff. New / removed
    # integrations between worker restarts are reconciled on the
    # next worker restart — that's an acceptable tradeoff for v1.8.0
    # since integration churn is rare in practice.
    from app.worker_sse import spawn_plex_listeners

    # v1.9.x — ``spawn_plex_listeners`` now returns
    # ``dict[integration_id, Task]`` so the per-minute reconciler
    # in ``poll_integrations`` can spawn / cancel per integration
    # without walking a list.
    ctx["plex_listener_tasks"] = await spawn_plex_listeners(db, ctx["registry"])
    log.info(
        "worker.plex_listeners_spawned",
        count=len(ctx["plex_listener_tasks"]),
    )

    # ``ctx["redis"]`` is provided by ARQ itself.
    log.info("worker.started")


async def shutdown(ctx: dict[str, Any]) -> None:
    # Cancel the SSE listeners first — they're the longest-running
    # tasks and their reconnect loop will keep the connection alive
    # until we cancel.
    plex_tasks_obj = ctx.get("plex_listener_tasks") or {}
    # v1.9.x — accept both the legacy list shape (in case an
    # older startup hook is still in flight during a rolling
    # upgrade) and the new dict shape.
    plex_tasks_iter = (
        plex_tasks_obj.values()
        if isinstance(plex_tasks_obj, dict)
        else plex_tasks_obj
    )
    plex_tasks_list = list(plex_tasks_iter)
    for task in plex_tasks_list:
        task.cancel()
    for task in plex_tasks_list:
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass

    # Cancel the settings reload listener before tearing down Redis
    # so it doesn't spam the log with "connection lost" exceptions.
    reload_task = ctx.get("settings_reload_task")
    if reload_task is not None:
        reload_task.cancel()
        try:
            await reload_task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    db = ctx.get("db")
    if db is not None:
        await db.disconnect()
    log.info("worker.stopped")


async def automation_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Cron tick: dispatch any schedules whose ``next_run_at`` has passed."""
    db = ctx["db"]
    async with db.session() as session:
        from app.automation.scheduler import Scheduler

        scheduler = Scheduler(session=session, event_bus=ctx["bus"])
        # Build a runtime ctx for in-process runners. Stage 10 will swap
        # heavy jobs over to ARQ enqueueing.
        runner_ctx = {
            "registry": ctx["registry"],
            "bus": ctx["bus"],
            "ffprobe": ctx.get("ffprobe"),
        }
        report = await scheduler.tick(runner_ctx)
    log.info(
        "worker.automation_tick",
        enqueued=len(report.enqueued),
        rescheduled=len(report.rescheduled),
    )
    return {
        "enqueued": report.enqueued,
        "rescheduled": report.rescheduled,
    }


# ── v1.11 follow-up: arq-driven manual catalogue dispatch ─────
async def run_catalogue_job(
    ctx: dict[str, Any],
    *,
    job_kind: str,
    args: dict[str, Any] | None = None,
    trigger: str = "manual",
) -> dict[str, Any]:
    """Fire a single catalogue job from the arq worker process.

    Used by the API surface so a long-running operator action
    (e.g. ``POST /rules/libraries/evaluate-all`` against a 100k-file
    library, ~minutes to ~hours) doesn't block the HTTP request
    thread and time out the browser. The API enqueues this
    function and returns immediately with the arq job id; the
    worker dispatches via :class:`Scheduler.run_job_now` which
    creates a :class:`JobRun` row, invokes the catalogue runner,
    and updates the row's status on completion — exactly the
    same audit-trail shape the seeded schedules produce.

    ``ctx`` carries the worker's runtime singletons (bus,
    registry, ffprobe). Args default to an empty dict for
    no-arg jobs like ``evaluate_all_libraries``.
    """
    db = ctx["db"]
    from app.automation.scheduler import Scheduler

    async with db.session() as session:
        scheduler = Scheduler(session=session, event_bus=ctx["bus"])
        runner_ctx = {
            "registry": ctx["registry"],
            "bus": ctx["bus"],
            "ffprobe": ctx.get("ffprobe"),
            # v1.11.1 — long-running runners (evaluate_all_libraries
            # in particular) use this factory to open a SEPARATE
            # session for live progress writes against JobRun.result.
            # The runner's own session sits inside one big transaction
            # that doesn't commit until it returns; without this
            # second handle there's no way to surface progress without
            # prematurely flushing in-flight rules-engine writes.
            "db": db,
        }
        try:
            run = await scheduler.run_job_now(
                job_kind=job_kind,
                args=dict(args or {}),
                ctx=runner_ctx,
                trigger=trigger,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "worker.run_catalogue_job.failed",
                job_kind=job_kind,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return {"job_kind": job_kind, "error": str(exc)}
    log.info(
        "worker.run_catalogue_job.done",
        job_kind=job_kind,
        job_run_id=run.id,
        status=run.status,
    )
    return {
        "job_kind": job_kind,
        "job_run_id": run.id,
        "status": run.status,
    }


async def optimization_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Cron tick: run one queued optimization item per minute.

    The worker takes at most one item per tick. ffmpeg transcodes can
    take minutes to hours; serialising them keeps the box from turning
    into a heater and keeps CPU contention predictable. Stage 13 polish
    may add a configurable parallelism cap if real deployments need it.

    Stage 08 (v1.7) — pass an :class:`IntegrationManager` so the
    worker can call ``submit_transcode_job`` on non-in_process
    routing targets. The manager wraps the session, registry,
    secret box, and event bus.
    """
    db = ctx["db"]
    registry = get_registry()
    bus = ctx["bus"]
    async with db.session() as session:
        from app.optimization import OptimizationWorker

        manager = IntegrationManager(
            session=session,
            registry=registry,
            secret_box=get_secret_box(),
            event_bus=bus,
        )
        worker = OptimizationWorker(
            session=session,
            event_bus=bus,
            integration_manager=manager,
        )
        report = await worker.run_one()
    log.info(
        "worker.optimization_tick",
        item_id=report.item_id,
        status=report.status,
        detail=report.detail,
    )
    return {
        "item_id": report.item_id,
        "status": report.status,
        "detail": report.detail,
    }


async def routed_transcode_poll_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Stage 08 (v1.7) — poll non-in_process transcode jobs.

    Plan §444. Every 5 minutes, walk every ``OptimizationItem``
    in ``routed`` status and ask its integration provider
    whether the upstream job finished. Items that complete
    upstream advance to ``completed``; items that fail upstream
    advance to ``failed``; items still running stay routed.

    See :mod:`app.optimization.poller` for the per-item logic.
    """
    db = ctx["db"]
    registry = get_registry()
    bus = ctx["bus"]
    async with db.session() as session:
        from app.optimization.poller import poll_routed_transcodes

        manager = IntegrationManager(
            session=session,
            registry=registry,
            secret_box=get_secret_box(),
            event_bus=bus,
        )
        report = await poll_routed_transcodes(
            session=session,
            integration_manager=manager,
            event_bus=bus,
        )
    log.info(
        "worker.routed_transcode_poll",
        checked=report.checked,
        completed=report.completed,
        failed=report.failed,
        still_running=report.still_running,
        errored=report.errored,
    )
    return {
        "checked": report.checked,
        "completed": report.completed,
        "failed": report.failed,
        "still_running": report.still_running,
        "errored": report.errored,
    }


async def update_check_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Hourly tick: poll the update feed + reconcile any open applies.

    The tick fires every minute but we throttle in-process: only run the
    feed check when ``update_check_interval_minutes`` has elapsed since
    the last check. ``poll_apply_status`` is cheap (one file stat) so
    we run it every tick to keep the UI responsive after an apply.
    """
    settings = ctx["settings"]
    db = ctx["db"]
    async with db.session() as session:
        from app.updater import UpdaterService
        from app.services.repositories.updater import UpdateCheckRepository

        service = UpdaterService(
            session=session, settings=settings, event_bus=ctx["bus"]
        )

        applied = await service.poll_apply_status()

        # Only re-check if enough time has elapsed since the last attempt.
        from app.utils.datetime import utcnow

        last = await UpdateCheckRepository(session).latest()
        should_check = True
        if last is not None:
            elapsed = (utcnow() - last.checked_at).total_seconds()
            should_check = (
                elapsed >= settings.update_check_interval_minutes * 60
            )
        checked = None
        if should_check:
            checked = await service.check_now()

    log.info(
        "worker.update_check_tick",
        checked=bool(checked),
        latest=(checked.latest_version if checked else None),
        applied=(applied.id if applied else None),
    )
    return {
        "checked": bool(checked),
        "latest": checked.latest_version if checked else None,
        "applied": applied.id if applied else None,
    }


async def housekeeping_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Daily tick: trim old audit rows per the retention windows.

    The tick fires every minute but throttles in-process to once per
    24 hours so we don't hammer the DB. The first run after a worker
    restart always runs immediately so a fresh deployment cleans up its
    backlog without waiting.
    """
    db = ctx["db"]
    settings = ctx["settings"]
    state = ctx.setdefault("_housekeeping_state", {"last_run_at": None})
    from app.utils.datetime import utcnow

    now = utcnow()
    last_run = state["last_run_at"]
    if last_run is not None and (now - last_run).total_seconds() < 24 * 3600:
        return {"skipped": True}

    async with db.session() as session:
        from app.housekeeping import HousekeepingService

        service = HousekeepingService(session=session, settings=settings)
        report = await service.run()
    state["last_run_at"] = now
    log.info(
        "worker.housekeeping_tick",
        total=report.total,
        deliveries=report.notification_deliveries,
        update_checks=report.update_checks,
        rule_evaluations=report.rule_evaluations,
        job_runs=report.job_runs,
    )
    return {
        "total": report.total,
        "deliveries": report.notification_deliveries,
        "update_checks": report.update_checks,
        "rule_evaluations": report.rule_evaluations,
        "job_runs": report.job_runs,
    }


# ── v1.11: background SHA-256 hash tick ──────────────────────
async def hash_pending_files_tick(
    ctx: dict[str, Any], *, force: bool = False
) -> dict[str, Any]:
    """Hash a batch of unhashed media files out of band.

    Pre-1.11 the scanner called ``compute_sha256`` inside the
    per-file loop, which pegged large-library scans at ~1 file/sec
    because every 4K Bluray remux had to be read end-to-end over
    NFS *before* the scan could move on. This tick takes over: the
    scanner now leaves ``hash_sha256 = NULL`` on new / changed
    rows, and we walk them here at a low-priority cadence (every
    minute, up to a small batch per tick).

    Eligibility is governed by
    :func:`app.services.file_hash.should_auto_hash`:
      * ``unknown``-category files (anything the static classifier
        doesn't recognise) are always eligible — that's the
        population most likely to harbour something interesting to
        VirusTotal.
      * Files whose extension is in the operator-configured
        ``hash_auto_extensions`` set (default: executables,
        scripts, archives, macro-bearing office docs) are
        eligible regardless of category.
      * Media / subtitle / image / metadata / junk files are NOT
        auto-hashed unless their extension is in the configured
        list. The default leaves a 50 GB Bluray remux alone — VT's
        free API has a 32 MB upload limit anyway, so hashing it
        is pure NFS-read waste.

    The tick is conservative: it picks at most ``HASH_BATCH_SIZE``
    rows per minute so a busy library doesn't starve the rest of
    the worker. A library with N eligible files drains in ~N
    minutes; in practice the eligible set is tiny because the
    scanner never sees a media-format 50-GB remux as a hash
    candidate.
    """
    db = ctx["db"]
    settings = ctx.get("settings")

    from sqlalchemy import func as _func
    from sqlalchemy import or_ as _or
    from sqlalchemy import select as _select
    from sqlalchemy import update as _update

    from app.models.media import MediaFile
    from app.services.file_hash import (
        compute_sha256,
        parse_hash_extension_csv,
        should_auto_hash,
        utcnow as _hash_utcnow,
    )

    # v1.11 — operator pause flag. Exit immediately when set so the
    # tick doesn't even touch the DB. The "Run now" endpoint
    # (``POST /system/hash-status/run-now``) enqueues the tick with
    # ``force=True`` so the pause flag is bypassed for that single
    # invocation — operators can drain a backlog on demand without
    # un-pausing the scheduled tick.
    if not force and getattr(settings, "hash_worker_paused", False):
        log.info("hash_tick.skipped", reason="paused")
        return {
            "hashed": 0,
            "failed": 0,
            "skipped": 0,
            "queued_for_vt": 0,
            "paused": True,
        }

    # Per-tick cap. Tuned for ~1 file/sec on local-ish storage so a
    # 60-row batch fills the minute. Large libraries still drain
    # eventually; the operator can raise this via a future setting
    # if they're impatient.
    HASH_BATCH_SIZE = 60

    raw_exts = ""
    if settings is not None:
        raw_exts = getattr(settings, "hash_auto_extensions", "") or ""
    configured = parse_hash_extension_csv(raw_exts)

    hashed = 0
    failed = 0
    skipped = 0
    queued_for_vt = 0

    async with db.session() as session:
        # v1.11 follow-up — push the policy gate into SQL AND
        # stream candidates as plain column rows (no ORM
        # instances). The previous shape pulled
        # ``_select(MediaFile).scalars().all()`` and iterated
        # ORM rows; the second ``session.execute(...)`` for the
        # VT integration row triggered an autoflush that
        # expired every loaded row's attribute state, and the
        # next ``mf.extension`` access in the for-loop tripped
        # ``MissingGreenlet`` (the lazy-load needs the connection
        # in an async context, but the attribute getter is sync).
        # Same fault PR #125 hit in ``rules_service``; same fix.
        # Now we SELECT only the columns we need and apply
        # writes via raw UPDATE.
        eligibility_clauses = [_func.lower(MediaFile.category) == "unknown"]
        if configured:
            eligibility_clauses.append(
                _func.lower(MediaFile.extension).in_(configured)
            )
        cand_rows = (
            await session.execute(
                _select(
                    MediaFile.id,
                    MediaFile.path,
                    MediaFile.extension,
                    MediaFile.category,
                    MediaFile.is_orphaned,
                    MediaFile.vt_status,
                )
                .where(
                    MediaFile.hash_sha256.is_(None),
                    MediaFile.is_orphaned.is_(False),
                    _or(*eligibility_clauses),
                )
                .order_by(MediaFile.created_at.asc())
                .limit(HASH_BATCH_SIZE * 4)
            )
        ).all()

        # Pre-import the VT plugin's enqueue helper once; the
        # per-file branch below uses it for files that pass the
        # configured VT scan-scope filter.
        from plugins.virustotal.backend import (
            enqueue_for_vt_lookup,
            file_passes_vt_scan_scope,
        )

        from app.models.integration import Integration

        vt_row = (
            await session.execute(
                _select(Integration.id, Integration.config)
                .where(
                    Integration.kind == "virustotal",
                    Integration.enabled.is_(True),
                )
                .limit(1)
            )
        ).first()
        vt_enabled = vt_row is not None
        vt_options = None
        if vt_row is not None:
            cfg = vt_row[1] or {}
            if isinstance(cfg, dict):
                vt_options = cfg.get("options") if isinstance(cfg.get("options"), dict) else None

        for cand in cand_rows:
            if hashed >= HASH_BATCH_SIZE:
                break
            # Plain ``Row`` — no ORM identity map, no lazy-load
            # risk. Attribute access is pure tuple/dict lookup.
            cand_id = cand.id
            cand_path = cand.path
            cand_ext = cand.extension
            cand_cat = cand.category
            cand_orphan = cand.is_orphaned
            cand_vt_status = cand.vt_status
            if not should_auto_hash(
                extension=cand_ext,
                category=cand_cat,
                is_orphaned=cand_orphan,
                configured_extensions=configured,
            ):
                skipped += 1
                continue
            try:
                digest = await compute_sha256(cand_path)
            except (FileNotFoundError, PermissionError) as exc:
                log.warning(
                    "hash_tick.failed",
                    media_file_id=cand_id,
                    path=cand_path,
                    error=str(exc),
                )
                failed += 1
                continue
            await session.execute(
                _update(MediaFile)
                .where(MediaFile.id == cand_id)
                .values(
                    hash_sha256=digest,
                    hash_computed_at=_hash_utcnow(),
                )
            )
            # v1.11 follow-up — commit the UPDATE before invoking
            # ``enqueue_for_vt_lookup``. The pre-existing enqueue
            # helper uses the SQLite-dialect ``on_conflict_do_nothing``
            # ``INSERT`` shape; on Postgres that raises, the generic
            # ``except Exception`` branch in the helper triggers a
            # ``session.rollback()``, and any pending UPDATE issued
            # earlier in this loop iteration is silently lost. The
            # symptom was the worker logging ``hashed=60`` every
            # minute while ``media_files.hash_sha256`` stayed NULL —
            # the same 60 candidates kept reappearing.
            # Committing first persists the hash; if the enqueue
            # later rolls back, only the queue insert is lost (and
            # the next tick's background sweep re-enqueues).
            await session.commit()
            hashed += 1

            # Hand the hash off to the VT queue when VT is enabled
            # and the file passes the operator's configured scope.
            # Tag-required VT scopes are uncommon; if set, fall back
            # to the conservative no-tag path so we don't surprise
            # the operator with VT lookups on files they didn't
            # explicitly want scanned.
            if vt_enabled and cand_vt_status is None:
                if file_passes_vt_scan_scope(
                    extension=cand_ext,
                    category=cand_cat,
                    tags=[],
                    vt_options=vt_options,
                ):
                    if await enqueue_for_vt_lookup(
                        session, media_file_id=cand_id
                    ):
                        queued_for_vt += 1

    log.info(
        "hash_tick.complete",
        hashed=hashed,
        failed=failed,
        skipped=skipped,
        queued_for_vt=queued_for_vt,
        configured_extensions=len(configured),
    )
    return {
        "hashed": hashed,
        "failed": failed,
        "skipped": skipped,
        "queued_for_vt": queued_for_vt,
    }


# ── v1.11: automatic VT queue drain ──────────────────────────
async def drain_vt_queue_tick(ctx: dict[str, Any]) -> dict[str, Any]:
    """Drain the VT queue once per minute, respecting integration
    quotas.

    The drain function itself enforces per-minute / daily / monthly
    quotas, so calling it every minute is safe: it'll do as many
    lookups as the quotas allow and then return. Idempotent when
    the queue is empty (returns immediately) and when the VT
    integration is disabled or missing an API key.

    Pre-1.11 the drain was scheduled-only — the operator had to set
    up an Automation row to run it, and otherwise nothing consumed
    the queue. The auto-tick removes that footgun.
    """
    db = ctx["db"]
    async with db.session() as session:
        from app.automation.jobs import _run_drain_vt_queue

        report = await _run_drain_vt_queue(
            session=session,
            args={},
            ctx={"registry": ctx["registry"], "bus": ctx["bus"]},
        )
    log.info("worker.drain_vt_queue_tick", **report)
    return report


# ── v1.8.1: stale-scan reaper ────────────────────────────────
async def reap_stale_scans(ctx: dict[str, Any]) -> dict[str, Any]:
    """Mark stuck ``queued``/``running`` ScanRun rows as ``failed``.

    Background: if the worker process is killed mid-scan (OOM,
    SIGKILL from systemd, container restart, host reboot), the
    ScanRun row never gets its ``status=running`` → ``failed``
    transition because no exception handler runs. That row then
    blocks every future ``POST /scans/libraries/{id}`` call —
    the API's single-flight check returns 409 "A scan is already
    running" and the operator can't kick off a new scan without
    manually editing the DB.

    This tick runs every 5 minutes and marks any
    ``queued``/``running`` row whose ``started_at`` (or
    ``created_at`` for queued rows that never started) is older
    than 1 hour as ``failed`` with a clear diagnostic message.

    One hour is the right threshold for the auditarr workload:
    even a 100k-file library completes in well under that on
    typical hardware. Scans that legitimately run longer are
    rare; operators with truly massive libraries can override
    via runtime settings (future). False-positive cost is low —
    a wrongly-reaped scan just means the operator clicks
    "Run scan" again, which they would have done anyway.
    """
    from app.utils.datetime import utcnow

    db = ctx["db"]
    bus = ctx["bus"]

    # ``STALE_THRESHOLD_SECONDS`` — 1 hour. Magic number is fine
    # here; making it a runtime setting buys nothing for the
    # near term and we can lift it later if anyone complains.
    STALE_THRESHOLD_SECONDS = 3600

    now = utcnow()
    cutoff = now - timedelta(seconds=STALE_THRESHOLD_SECONDS)

    reaped: list[str] = []
    async with db.session() as session:
        from sqlalchemy import or_, select

        from app.models.library import Library
        from app.models.scan_run import ScanRun

        # Pick the timestamp we measure staleness against: prefer
        # ``started_at`` (when the worker actually started), fall
        # back to ``created_at`` (when the API enqueued the row).
        # Queued-but-never-started rows have started_at=NULL so
        # we need the OR clause.
        result = await session.execute(
            select(ScanRun).where(
                ScanRun.status.in_(("queued", "running")),
                or_(
                    ScanRun.started_at < cutoff,
                    ScanRun.started_at.is_(None) & (ScanRun.created_at < cutoff),
                ),
            )
        )
        stuck = list(result.scalars().all())

        from app.utils.datetime import ensure_aware as _aware

        # Capture each run's real prior status before we overwrite it
        # with "failed", so the emitted WS event reports what the run
        # was actually stuck at (queued vs running) instead of a guess.
        prev_status_by_run: dict[str, str] = {}

        for run in stuck:
            # Mark the row failed. Use a distinctive error message
            # so the operator (and us, debugging) can tell this was
            # the reaper not an actual scan failure.
            previous_status = run.status
            prev_status_by_run[run.id] = previous_status
            reference_ts = _aware(run.started_at) or _aware(run.created_at)
            if reference_ts is None:
                # Defensive: both timestamps missing. Use threshold +
                # 1s so the age is at least the threshold.
                age_seconds = STALE_THRESHOLD_SECONDS + 1
            else:
                age_seconds = int((now - reference_ts).total_seconds())
            run.status = "failed"
            run.finished_at = now
            run.error = (
                f"Reaped by stale-scan watchdog: row was stuck at "
                f"'{previous_status}' for {age_seconds}s "
                f"(threshold {STALE_THRESHOLD_SECONDS}s). The worker "
                "likely crashed mid-scan; check journalctl for "
                "OOM-killer or SIGKILL events around that time. The "
                "library is now unblocked for new scans."
            )
            # Also refresh the library's last_scan_status so the
            # files page doesn't show a stale "running" indicator.
            library = (
                await session.execute(
                    select(Library).where(Library.id == run.library_id)
                )
            ).scalar_one_or_none()
            if library is not None:
                library.last_scan_status = "failed"

            reaped.append(run.id)

        if stuck:
            await session.commit()
            # Emit one event per reaped run so any WS subscribers
            # (the dashboard, the files page) refresh.
            for run in stuck:
                emit_ref = _aware(run.started_at) or _aware(run.created_at)
                emit_age = (
                    int((now - emit_ref).total_seconds())
                    if emit_ref is not None
                    else STALE_THRESHOLD_SECONDS + 1
                )
                await bus.emit(
                    "scan.reaped",
                    {
                        "run_id": run.id,
                        "library_id": run.library_id,
                        "previous_status": prev_status_by_run.get(
                            run.id, run.status
                        ),
                        "age_seconds": emit_age,
                    },
                    source="worker.reap_stale_scans",
                )

    if reaped:
        log.warning(
            "worker.reap_stale_scans.reaped",
            count=len(reaped),
            run_ids=reaped[:10],  # log up to 10; avoid log spam
        )
    return {"reaped": len(reaped), "run_ids": reaped}


# ── v1.10 sweep — tick-based *arr file sync ─────────────────
async def poll_file_sync(ctx: dict[str, Any]) -> dict[str, Any]:
    """Cron tick: pull recent ``history`` events from every enabled
    Sonarr / Radarr integration and dispatch the resulting file
    changes through the webhook dispatcher.

    Why bother when webhooks already exist? Operators who haven't
    configured a webhook secret + URL on their *arr integration —
    the default state on a fresh install — got zero file-event
    coverage from the upstream. Library scans only catch up on
    their schedule (and v1.10 disables auto-scan by default). This
    tick closes the gap: ``/api/v3/history`` is the same source of
    truth a webhook would have fired from, just polled.

    Cadence: every 5 minutes. Per-integration cursor (last applied
    ``history.id``) keeps re-polls O(new-events).
    """
    from sqlalchemy import select

    from app.models.integration_file_sync_cursor import (
        IntegrationFileSyncCursor,
    )
    from app.services.webhook_dispatcher import dispatch

    db = ctx["db"]
    registry = ctx["registry"]
    event_bus = ctx["bus"]
    secret_box = get_secret_box()

    total_imported = total_deleted = 0
    per_integration: list[dict[str, Any]] = []

    # Snapshot the set of enabled *arr integrations once. A new
    # session per integration so a commit in one doesn't bleed.
    async with db.session() as session:
        rows = await IntegrationRepository(session).list_all(enabled_only=True)
        candidates = [r for r in rows if r.kind in FILE_SYNC_KINDS]

    for integration in candidates:
        async with db.session() as session:
            manager = IntegrationManager(
                session=session,
                registry=registry,
                secret_box=secret_box,
                event_bus=event_bus,
            )
            provider = manager.provider_for(integration.kind)
            if provider is None:
                log.warning(
                    "worker.file_sync.no_provider",
                    integration_id=integration.id,
                    kind=integration.kind,
                )
                continue
            if not hasattr(provider, "poll_file_changes"):
                # Provider doesn't implement file-sync — skip
                # rather than fail. Lets the kind stay in
                # FILE_SYNC_KINDS even when plugin loading is
                # partial.
                continue

            # Load or initialise the per-integration cursor.
            cursor = (
                await session.execute(
                    select(IntegrationFileSyncCursor).where(
                        IntegrationFileSyncCursor.integration_id == integration.id
                    )
                )
            ).scalar_one_or_none()
            if cursor is None:
                cursor = IntegrationFileSyncCursor(
                    integration_id=integration.id,
                    last_status="idle",
                )
                session.add(cursor)
                await session.flush()

            try:
                config = manager.build_config(integration)
                batch = await provider.poll_file_changes(
                    config, cursor.last_history_id
                )
            except Exception as exc:  # noqa: BLE001
                cursor.last_status = "error"
                cursor.last_error = str(exc)[:512]
                cursor.last_synced_at = utcnow()
                await session.commit()
                log.warning(
                    "worker.file_sync.poll_failed",
                    integration_id=integration.id,
                    kind=integration.kind,
                    error=str(exc),
                )
                per_integration.append(
                    {
                        "id": integration.id[:8],
                        "kind": integration.kind,
                        "error": str(exc)[:120],
                    }
                )
                continue

            imported = 0
            deleted = 0
            # Webhook-dispatched partial scans need the ffprobe service
            # to actually probe the imported file. Without it, the
            # Scanner inside dispatch() crashes with
            # ``'NoneType' object has no attribute 'probe'`` on the
            # first media row of every Sonarr / Radarr history sync.
            ctx_dispatch = {
                "bus": event_bus,
                "registry": registry,
                "ffprobe": ctx.get("ffprobe") or get_ffprobe_service(),
            }
            for change in batch.changes:
                payload = _synthesize_arr_payload(integration.kind, change)
                if payload is None:
                    continue
                try:
                    outcome = await dispatch(
                        kind=integration.kind,
                        payload=payload,
                        integration=integration,
                        session=session,
                        ctx=ctx_dispatch,
                    )
                except Exception as exc:  # noqa: BLE001
                    # One bad change shouldn't tank the rest of the
                    # batch — log and continue. The cursor advances
                    # to the head id we saw so we don't re-apply the
                    # same change forever on retry.
                    log.warning(
                        "worker.file_sync.dispatch_failed",
                        integration_id=integration.id,
                        upstream_id=change.upstream_id,
                        error=str(exc),
                    )
                    continue
                if outcome.action == "reprobe":
                    imported += 1
                elif outcome.action == "remove":
                    deleted += 1

            if batch.cursor is not None:
                cursor.last_history_id = batch.cursor
            cursor.last_status = "ok"
            cursor.last_error = None
            cursor.last_synced_at = utcnow()
            cursor.events_imported = imported
            cursor.events_deleted = deleted
            await session.commit()
            total_imported += imported
            total_deleted += deleted
            per_integration.append(
                {
                    "id": integration.id[:8],
                    "kind": integration.kind,
                    "imported": imported,
                    "deleted": deleted,
                    "cursor": batch.cursor,
                }
            )

    log.info(
        "worker.poll_file_sync",
        integrations=len(per_integration),
        imported=total_imported,
        deleted=total_deleted,
    )
    return {
        "imported": total_imported,
        "deleted": total_deleted,
        "results": per_integration,
    }


def _synthesize_arr_payload(
    kind: str, change: "Any"
) -> dict[str, Any] | None:
    """Build a fake webhook payload from a polled FileChange so the
    existing dispatcher can handle it identically to a real webhook.

    Mapping table:

      Sonarr imported  → ``{"eventType": "Download",         "episodeFile": {"path": …}}``
      Sonarr deleted   → ``{"eventType": "EpisodeFileDelete","episodeFile": {"path": …}}``
      Sonarr renamed   → ``{"eventType": "Rename",           "episodeFile": {"path": …}}``
      Radarr imported  → ``{"eventType": "Download",         "movieFile":   {"path": …}}``
      Radarr deleted   → ``{"eventType": "MovieFileDelete",  "movieFile":   {"path": …}}``
      Radarr renamed   → ``{"eventType": "Rename",           "movieFile":   {"path": …}}``
    """
    if kind == "sonarr":
        file_key = "episodeFile"
        delete_event = "EpisodeFileDelete"
    elif kind == "radarr":
        file_key = "movieFile"
        delete_event = "MovieFileDelete"
    else:
        return None

    if change.kind == "imported" or change.kind == "renamed":
        event = "Download" if change.kind == "imported" else "Rename"
    elif change.kind == "deleted":
        event = delete_event
    else:
        return None

    return {
        "eventType": event,
        file_key: {"path": change.path},
    }


# ── ARQ entrypoint ───────────────────────────────────────────
class WorkerSettings:
    """Configuration consumed by ``arq app.worker.WorkerSettings``."""

    functions = [
        scan_library,
        healthcheck_integration,
        poll_integrations,
        poll_playback,
        poll_file_sync,
        analyze_playback,
        proactive_tick,
        automation_tick,
        optimization_tick,
        routed_transcode_poll_tick,
        update_check_tick,
        housekeeping_tick,
        reap_stale_scans,
        hash_pending_files_tick,
        drain_vt_queue_tick,
        run_catalogue_job,
    ]
    cron_jobs = [
        cron(
            poll_integrations,
            name="poll_integrations",
            minute=set(range(60)),  # every minute
            run_at_startup=True,
        ),
        cron(
            poll_playback,
            name="poll_playback",
            # Every 15 minutes. Plex history pages are cheap; Jellyfin
            # session snapshots are even cheaper. Operators wanting
            # finer resolution can run a separate cron via the API.
            minute={0, 15, 30, 45},
            run_at_startup=True,
        ),
        cron(
            poll_file_sync,
            name="poll_file_sync",
            # v1.10 sweep — every 5 minutes. Sonarr / Radarr
            # ``/api/v3/history`` is a single bounded GET per
            # integration, and the cursor keeps the per-tick scan
            # to the tail of new events. This cadence is close
            # enough to webhook latency that operators who don't
            # configure webhooks get a near-real-time experience.
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=True,
        ),
        cron(
            analyze_playback,
            name="analyze_playback",
            # Daily at 03:00 UTC. The analyzer's read query is cheap
            # (one bounded SELECT against the indexed playback_events
            # table), so we don't bother spreading it across the hour.
            hour={3},
            minute={0},
            run_at_startup=False,
        ),
        cron(
            proactive_tick,
            name="proactive_tick",
            # Daily at 04:00 UTC — one hour after analyze_playback so
            # the two analyzers don't contend for the playback table
            # and the operator's morning rule-review queue gets a
            # fresh batch of proactive suggestions to review.
            hour={4},
            minute={0},
            run_at_startup=False,
        ),
        cron(
            automation_tick,
            name="automation_tick",
            minute=set(range(60)),
            run_at_startup=True,
        ),
        cron(
            optimization_tick,
            name="optimization_tick",
            minute=set(range(60)),
            run_at_startup=True,
        ),
        cron(
            routed_transcode_poll_tick,
            name="routed_transcode_poll_tick",
            # Stage 08 (v1.7) plan §444: every 5 minutes. The poll
            # is light — one provider call per routed item — so
            # the bound is set by "how fast should we notice a
            # completed Tdarr job?" rather than load. Five minutes
            # is the documented cadence.
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=True,
        ),
        cron(
            update_check_tick,
            name="update_check_tick",
            minute=set(range(60)),
            run_at_startup=True,
        ),
        cron(
            housekeeping_tick,
            name="housekeeping_tick",
            # Fires every minute but the function itself throttles to
            # 24h. ``run_at_startup`` means a fresh deployment trims its
            # backlog immediately.
            minute=set(range(60)),
            run_at_startup=True,
        ),
        cron(
            reap_stale_scans,
            name="reap_stale_scans",
            # v1.8.1: every 5 minutes. Reaps ScanRun rows that got
            # stuck at queued/running because the worker process
            # died mid-scan (OOM, SIGKILL, container restart).
            # The 1-hour staleness threshold means a genuinely
            # long scan won't get reaped while it's still
            # progressing.
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=True,
        ),
        cron(
            hash_pending_files_tick,
            name="hash_pending_files_tick",
            # v1.11: every minute. Each tick caps at HASH_BATCH_SIZE
            # files (60) so a library with N eligible rows drains in
            # ~N minutes. Eligibility is narrow (unknown-category +
            # configured executables) so on a real media library
            # the steady-state batch is usually <10.
            minute=set(range(60)),
            run_at_startup=True,
        ),
        cron(
            drain_vt_queue_tick,
            name="drain_vt_queue_tick",
            # v1.11: every minute. The drain function itself
            # enforces per-minute / daily / monthly VT quotas, so
            # calling it on every minute is safe — it'll do as
            # many lookups as the quotas allow and then return.
            # Pre-1.11 this was Automation-page-only, meaning
            # nothing consumed the queue unless the operator
            # explicitly scheduled it.
            minute=set(range(60)),
            run_at_startup=True,
        ),
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 8
    # v1.11 — bump job_timeout from 1h to 4h. ``scan_library`` on a
    # 500k+ file library across slow NFS can legitimately take
    # longer than an hour; the previous timeout silently killed
    # the worker mid-scan and left the ``ScanRun`` row at
    # ``running`` status until the per-5-minute stale-scan reaper
    # marked it failed — an operator who triggered a "scan now"
    # on a big library waited up to two hours before they could
    # try again.
    job_timeout = int(timedelta(hours=4).total_seconds())
    # v1.11 — keep ARQ job results for 7 days instead of 1. A
    # scan queued at 11 PM that completes at 1 AM had its result
    # dropped at 1 AM the next day; an operator checking the
    # queue late on day 2 saw "queued" in the UI's cached state
    # and would re-enqueue, doubling work. Seven days covers a
    # weekend + the operator catching up at the start of the
    # next week.
    keep_result = int(timedelta(days=7).total_seconds())

    # arq reads ``WorkerSettings.__dict__["redis_settings"]`` directly
    # (see ``arq.worker.get_kwargs``) and passes the value to
    # ``Worker(redis_settings=...)``. That means this MUST be a
    # ``RedisSettings`` instance — not a method or staticmethod.
    # Previously this was decorated ``@staticmethod`` returning a
    # ``RedisSettings``, which left a ``staticmethod`` object in
    # ``__dict__`` and made arq blow up with
    # ``AttributeError: 'staticmethod' object has no attribute 'host'``.
    # Evaluating at class-body time is safe because the worker is
    # invoked via systemd ``EnvironmentFile=…``, so AUDITARR_REDIS_URL
    # is present before Python starts importing this module.
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
