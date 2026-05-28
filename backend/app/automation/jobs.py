"""Built-in job runners.

Each runner is a thin async function that takes a session, the bound
arguments, and a runtime context dict. They delegate to the existing
services (scanner, rules, integrations) — the catalogue exists to give
the scheduler and the UI a uniform handle on them.

The ``ctx`` dict carries the worker-scoped singletons (event bus,
registry, ffprobe service). The scheduler populates it from the
WorkerSettings startup hook.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

# ``JobSpec`` + ``JobCatalogue`` live in ``app.automation.types``
# rather than ``app.automation.catalogue`` so this module has no
# import edge back into ``catalogue`` (which would itself reach
# ``jobs`` to populate the singleton).
from app.automation.types import JobCatalogue, JobSpec
from app.core.exceptions import NotFoundError
from app.core.logging import get_logger
from app.integrations.manager import IntegrationManager
from app.integrations.tag_sync import IntegrationTagSync
from app.security.secrets import get_secret_box
from app.services.media import Scanner, ScanOptions, get_ffprobe_service
from app.services.repositories import (
    IntegrationRepository,
    LibraryRepository,
)
from app.services.rules_service import RulesService

log = get_logger("auditarr.automation.jobs", category="automation")


# ── Library scan ─────────────────────────────────────────────
async def _run_scan_library(
    session: AsyncSession, args: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    library_id = args["library_id"]
    library = await LibraryRepository(session).get(library_id)
    if library is None:
        raise NotFoundError(f"Library {library_id!r} not found")

    # v1.10 scan-noise gate. The schedule executor runs from the
    # per-minute automation cron tick; without this check, any
    # ``scan_library`` Schedule row fires regardless of whether the
    # operator actually wants automatic scanning for that library.
    # Manual scans (``POST /scans/libraries/{id}``) bypass this
    # gate because they're an explicit operator action.
    if not library.auto_scan_enabled:
        log.info(
            "scan.auto_disabled",
            library_id=library.id,
            library_name=library.name,
            reason="library.auto_scan_enabled is false",
        )
        bus = ctx.get("bus")
        if bus is not None:
            await bus.emit(
                "scan.skipped",
                {
                    "library_id": library.id,
                    "reason": "auto_scan_disabled",
                },
                source="scheduler",
            )
        return {
            "status": "skipped",
            "reason": "auto_scan_disabled",
            "library_id": library.id,
        }

    scanner = Scanner(
        session=session,
        event_bus=ctx["bus"],
        ffprobe=ctx.get("ffprobe") or get_ffprobe_service(),
        registry=ctx.get("registry"),
    )
    report = await scanner.scan(
        library,
        options=ScanOptions(
            mode=args.get("mode", "full"),
            follow_symlinks=bool(args.get("follow_symlinks", False)),
            # v1.10 — schedules may target a sub-path of the library
            # (e.g. an operator-defined "scan only /movies/4K weekly"
            # automation). Threading scope_path through from the
            # schedule args lets us honour that without a second
            # job type.
            scope_path=args.get("scope_path"),
        ),
    )
    return {
        "run_id": report.run_id,
        "status": report.status,
        "files_seen": report.files_seen,
        "files_added": report.files_added,
        "files_updated": report.files_updated,
        "files_orphaned": report.files_orphaned,
        "probe_failures": report.probe_failures,
    }


# ── Integration healthcheck ──────────────────────────────────
async def _run_healthcheck_integration(
    session: AsyncSession, args: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    integration_id = args["integration_id"]
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError(f"Integration {integration_id!r} not found")
    manager = IntegrationManager(
        session=session,
        registry=ctx["registry"],
        secret_box=get_secret_box(),
        event_bus=ctx["bus"],
    )
    report = await manager.healthcheck(integration)
    return {
        "integration_id": integration.id,
        "status": report.status,
        "detail": report.detail,
    }


# ── Integration tag sync ─────────────────────────────────────
async def _run_sync_integration_tags(
    session: AsyncSession, args: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    integration_id = args["integration_id"]
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError(f"Integration {integration_id!r} not found")
    manager = IntegrationManager(
        session=session,
        registry=ctx["registry"],
        secret_box=get_secret_box(),
        event_bus=ctx["bus"],
    )
    tags = await manager.sync_tags(integration)
    report = await IntegrationTagSync(
        session=session, event_bus=ctx["bus"]
    ).apply(integration, tags)
    return {
        "integration_id": report.integration_id,
        "inserted": report.inserted,
        "removed": report.removed,
        "title_count": report.title_count,
    }


# ── Rule evaluation ──────────────────────────────────────────
async def _run_evaluate_library(
    session: AsyncSession, args: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    library_id = args["library_id"]
    # Stage 18 (audit follow-up): optional ``tags`` scope. Empty list
    # and missing key both mean "every file in the library".
    tags_any = args.get("tags") or None
    service = RulesService(
        session=session,
        event_bus=ctx["bus"],
        registry=ctx.get("registry"),
    )
    count = await service.evaluate_library(library_id, tags_any=tags_any)
    return {
        "library_id": library_id,
        "files_evaluated": count,
        "tags_any": tags_any,
    }


# ── Rule evaluation across all libraries ──────────────────────
async def _run_evaluate_all_libraries(
    session: AsyncSession, args: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    """v1.11 follow-up — run :meth:`evaluate_library` over every
    library currently registered.

    The default scheduled job for this entry runs at 02:00 UTC daily
    (seeded by migration 0048). Webhook-driven targeted scans pass
    ``run_rules=False`` to avoid stampedes on Sonarr/Radarr Download
    events, so this is the catch-up pass that ensures every file
    eventually has a rule evaluation against it.

    Operator can edit / disable / delete the schedule via the
    Automation UI — the seed only fires once.

    v1.11.1 — two correctness + UX fixes:

      1. Concurrency lock. Two concurrent passes both DELETE+INSERT
         the same ``(media_file_id, rule_id)`` rows and lose the
         race on ``uq_rule_eval_file_rule`` — observed on the live
         install when an operator double-clicked the Evaluate-all
         button (minute-bucket arq dedupe didn't catch clicks in
         adjacent minutes). On entry we look for any OTHER
         currently-running JobRun of the same kind and bail with a
         structured ``skipped`` result; the API surfaces that as a
         409-equivalent so the UI tells the operator a run is
         already going.

      2. Live progress. A separate session (opened via
         ``ctx["db"]``) writes per-library progress into
         ``JobRun.result`` after each page of the rules engine
         finishes. The Rules page polls the latest evaluate-all
         JobRun every 2s and renders a progress bar; without this
         channel the operator can't tell whether a 12-minute run
         is making any forward progress.
    """
    from sqlalchemy import select

    from app.models.job_run import JobRun

    job_run_id = ctx.get("job_run_id")
    db = ctx.get("db")

    # ── 1. Concurrency lock ──────────────────────────────────────
    other_q = select(JobRun).where(
        JobRun.job_kind == "evaluate_all_libraries",
        JobRun.status == "running",
    )
    if job_run_id is not None:
        other_q = other_q.where(JobRun.id != job_run_id)
    other = (
        await session.execute(other_q.order_by(JobRun.started_at.desc()).limit(1))
    ).scalar_one_or_none()
    if other is not None:
        log.warning(
            "automation.evaluate_all_libraries.skipped_another_running",
            other_run_id=other.id,
        )
        return {
            "skipped": True,
            "reason": "another_run_active",
            "active_run_id": other.id,
            "libraries_examined": 0,
            "files_evaluated": 0,
            "per_library": [],
        }

    libs = await LibraryRepository(session).list_all()
    service = RulesService(
        session=session,
        event_bus=ctx["bus"],
        registry=ctx.get("registry"),
    )

    # ── 2. Progress writer ───────────────────────────────────────
    # Open a SEPARATE session for the JobRun.result update so it
    # commits independently of the runner's transaction (which
    # holds the in-flight DELETE/INSERTs the rules engine
    # accumulates and shouldn't be flushed mid-run).
    async def _persist_progress(progress: dict[str, Any]) -> None:
        if job_run_id is None or db is None:
            return
        try:
            async with db.session() as progress_session:
                run = await progress_session.get(JobRun, job_run_id)
                if run is None:
                    return
                # Merge into existing result rather than overwrite
                # so the final completed-run snapshot still carries
                # any final-only keys (e.g., per_library summaries).
                existing = dict(run.result or {})
                existing.update(progress)
                run.result = existing
                await progress_session.commit()
        except Exception as exc:  # noqa: BLE001
            # Progress writes are best-effort; a fail here must NOT
            # tank the eval run. Log and move on.
            log.warning(
                "automation.evaluate_all_libraries.progress_write_failed",
                error=str(exc),
            )

    total = 0
    per_library: list[dict[str, Any]] = []

    async def _publish() -> None:
        await _persist_progress(
            {
                "progress": {
                    "libraries_total": len(libs),
                    "libraries_done": len(per_library),
                    "current_library": (
                        libs[len(per_library)].name
                        if len(per_library) < len(libs)
                        else None
                    ),
                    "current_library_files_done": current_lib_files_done,
                    "files_evaluated": total,
                },
                "per_library": list(per_library),
                "libraries_examined": len(libs),
                "files_evaluated": total,
            }
        )

    current_lib_files_done = 0
    # Seed an initial progress so the UI sees "0 of N libraries" the
    # moment the run starts, not blank.
    await _publish()

    for lib in libs:
        current_lib_files_done = 0

        async def _on_page(done: int) -> None:
            nonlocal current_lib_files_done
            current_lib_files_done = done
            await _publish()

        try:
            count = await service.evaluate_library(
                lib.id, progress_cb=_on_page
            )
        except Exception as exc:  # noqa: BLE001
            log.exception(
                "automation.evaluate_all_libraries.lib_failed",
                library_id=lib.id,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            per_library.append(
                {
                    "library_id": lib.id,
                    "library_name": lib.name,
                    "status": "error",
                    "error": str(exc),
                }
            )
            await _publish()
            continue
        per_library.append(
            {
                "library_id": lib.id,
                "library_name": lib.name,
                "status": "ok",
                "files_evaluated": count,
            }
        )
        total += count
        await _publish()

    return {
        "libraries_examined": len(libs),
        "files_evaluated": total,
        "per_library": per_library,
        "progress": {
            "libraries_total": len(libs),
            "libraries_done": len(libs),
            "current_library": None,
            "current_library_files_done": 0,
            "files_evaluated": total,
        },
    }


# ── Stage 10 (v1.7) — VirusTotal queue drain ──────────────────
async def _run_drain_vt_queue(
    session: AsyncSession,
    args: dict[str, Any],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Drain :data:`vt_queue` against the configured VT
    integration.

    Looks up the enabled VirusTotal integration row, decrypts
    its API key, and delegates the per-row work to
    :func:`plugins.virustotal.backend.drain_vt_queue`.

    No-op (returns ``{"reason": "no_vt_integration"}``) when
    no enabled VT integration is configured — the operator
    can schedule this job pre-emptively without it failing
    loudly.
    """
    from sqlalchemy import select

    from app.models.integration import Integration
    from plugins.virustotal.backend import (
        VT_DAILY_CEILING_DEFAULT,
        VT_MINUTE_CEILING,
        VT_MONTHLY_CEILING_DEFAULT,
        drain_vt_queue,
    )

    integration = (
        await session.execute(
            select(Integration)
            .where(Integration.kind == "virustotal")
            .where(Integration.enabled.is_(True))
            .order_by(Integration.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if integration is None:
        return {"reason": "no_vt_integration", "examined": 0}

    manager = IntegrationManager(
        session=session,
        registry=ctx["registry"],
        secret_box=get_secret_box(),
        event_bus=ctx["bus"],
    )
    config = manager.build_config(integration)
    api_key = str(config.secrets.get("api_key", "")).strip()
    if not api_key:
        return {"reason": "missing_api_key", "examined": 0}

    options = config.options or {}
    daily_quota = int(
        options.get("daily_quota") or VT_DAILY_CEILING_DEFAULT
    )
    monthly_quota = int(
        options.get("monthly_quota") or VT_MONTHLY_CEILING_DEFAULT
    )
    timeout = float(options.get("timeout_seconds") or 10)
    # v1.11 — ``lookups_per_minute`` lives on the integration's
    # config. The drain tick fires every minute, so this is the
    # per-tick ceiling. An explicit ``batch_size`` in ``args``
    # (set when the operator manually drains via the Integrations
    # page button) still wins so they can flush a large queue
    # one-shot when they need to.
    #
    # When neither is set (e.g. configs created before the field
    # existed), fall back to the free-tier per-minute ceiling (4),
    # which is also the schema default for ``lookups_per_minute``.
    # The pre-fix fallback of 20 silently exceeded VirusTotal's
    # 4/min free-tier limit → 429 → next-midnight backoff, stalling
    # all VT lookups for ~24h on unconfigured installs.
    batch_size = int(
        args.get("batch_size")
        or options.get("lookups_per_minute")
        or VT_MINUTE_CEILING
    )

    counters = await drain_vt_queue(
        session,
        integration_id=integration.id,
        api_key=api_key,
        daily_quota=daily_quota,
        monthly_quota=monthly_quota,
        timeout=timeout,
        batch_size=batch_size,
        event_bus=ctx["bus"],
    )
    return counters


# ── Registration ─────────────────────────────────────────────
def register_builtin_jobs(catalogue: JobCatalogue) -> None:
    """Populate the catalogue with the jobs that ship in-box."""
    catalogue.register(
        JobSpec(
            key="scan_library",
            label="Scan library",
            description="Walk a library's filesystem, classify files, and run ffprobe.",
            args_schema={
                "type": "object",
                "required": ["library_id"],
                "properties": {
                    "library_id": {
                        "type": "string",
                        "title": "Library",
                        # Stage 17 (audit follow-up): tells the frontend
                        # ArgInput to render a Select populated from
                        # the existing /libraries call rather than a
                        # free-text input that demands a UUID.
                        "format": "library_id",
                    },
                    "mode": {
                        "type": "string",
                        "title": "Scan mode",
                        "default": "full",
                        "enum": ["full", "incremental", "targeted", "rescan"],
                    },
                    "follow_symlinks": {
                        "type": "boolean",
                        "title": "Follow symlinks",
                        "default": False,
                    },
                },
            },
            required_args=("library_id",),
            timeout_seconds=60 * 60,
            runner=_run_scan_library,
        )
    )
    catalogue.register(
        JobSpec(
            key="healthcheck_integration",
            label="Healthcheck integration",
            description="Verify reachability of one integration and persist the result.",
            args_schema={
                "type": "object",
                "required": ["integration_id"],
                "properties": {
                    "integration_id": {
                        "type": "string",
                        "title": "Integration",
                        # Stage 17 (audit follow-up): Select populated
                        # from /integrations rather than a free-text
                        # UUID input.
                        "format": "integration_id",
                    }
                },
            },
            required_args=("integration_id",),
            timeout_seconds=60,
            runner=_run_healthcheck_integration,
        )
    )
    catalogue.register(
        JobSpec(
            key="sync_integration_tags",
            label="Sync integration tags",
            description="Pull tags from an integration and reconcile media_tags.",
            args_schema={
                "type": "object",
                "required": ["integration_id"],
                "properties": {
                    "integration_id": {
                        "type": "string",
                        "title": "Integration",
                        "format": "integration_id",
                    }
                },
            },
            required_args=("integration_id",),
            timeout_seconds=300,
            runner=_run_sync_integration_tags,
        )
    )
    catalogue.register(
        JobSpec(
            key="evaluate_library",
            label="Evaluate rules for library",
            description="Re-run every enabled rule against every file in a library.",
            args_schema={
                "type": "object",
                "required": ["library_id"],
                "properties": {
                    "library_id": {
                        "type": "string",
                        "title": "Library",
                        "format": "library_id",
                    },
                    # Stage 18 (audit follow-up): tag scope. Optional.
                    # When set, only files carrying at least one of
                    # the listed tags are re-evaluated.
                    "tags": {
                        "type": "array",
                        "title": "Restrict to tags (optional)",
                        "items": {"type": "string"},
                        "format": "tag_list",
                        "default": [],
                    },
                },
            },
            required_args=("library_id",),
            timeout_seconds=600,
            runner=_run_evaluate_library,
        )
    )
    catalogue.register(
        JobSpec(
            key="evaluate_all_libraries",
            label="Evaluate rules across all libraries",
            description=(
                "Re-run every enabled rule against every file in every "
                "library. Default schedule fires daily at 02:00 UTC; "
                "operator can edit / disable / delete via Automation."
            ),
            args_schema={
                "type": "object",
                "properties": {},
            },
            required_args=(),
            timeout_seconds=4 * 60 * 60,
            runner=_run_evaluate_all_libraries,
        )
    )

    # v1.11 — Stage 10 (v1.7)'s "Drain VirusTotal queue" job is no
    # longer registered with the Automation catalogue. The new
    # ``drain_vt_queue_tick`` cron in :mod:`app.worker` runs the
    # drain automatically every minute, scoped by the
    # ``lookups_per_minute`` option on the VirusTotal integration
    # config. Keeping ``_run_drain_vt_queue`` defined above is
    # deliberate — the cron + the "manual drain now" button on
    # the Integrations page both call it directly without going
    # through the Automation surface.
