"""Integrations router (``/api/v1/integrations``)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, status

from app.api.auth_deps import AdminUser, CurrentUser
from app.api.dependencies import EventBusDep, RegistryDep, SessionDep
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.integrations.manager import IntegrationManager
from app.integrations.types import IntegrationProvider
from app.models.integration import Integration
from app.schemas.integrations import (
    DiscoveredLibraryRead,
    IntegrationCreate,
    IntegrationHealthRead,
    IntegrationKind,
    IntegrationRead,
    IntegrationUpdate,
    TranscodeProfileSummaryRead,
)
from app.security.secrets import get_secret_box
from app.services.repositories import IntegrationRepository

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _bazarr_language_tags(payload: Any) -> list[str]:
    """Map a Bazarr ``/api/system/languages`` response to Auditarr's
    synthetic ``missing-subs:<code>`` tag set.

    Bazarr <1.4 wraps the array under ``{"data": [...]}``; Bazarr 1.4+
    returns a bare array. Either is accepted; anything else yields an
    empty list rather than 500-ing the upstream-tags endpoint.
    """
    if isinstance(payload, dict):
        langs = payload.get("data") or []
    elif isinstance(payload, list):
        langs = payload
    else:
        langs = []
    out: list[str] = []
    for lang in langs:
        if not isinstance(lang, dict):
            continue
        code = lang.get("code2") or lang.get("code3")
        if code:
            out.append(f"missing-subs:{str(code).lower()}")
    return out


def _manager(
    session: SessionDep, registry: RegistryDep, bus: EventBusDep
) -> IntegrationManager:
    return IntegrationManager(
        session=session,
        registry=registry,
        secret_box=get_secret_box(),
        event_bus=bus,
    )


def _to_read(row: Integration) -> IntegrationRead:
    return IntegrationRead(
        id=row.id,
        name=row.name,
        kind=row.kind,
        enabled=row.enabled,
        poll_interval_seconds=row.poll_interval_seconds,
        config=row.config or {},
        health_status=row.health_status,
        health_detail=row.health_detail,
        health_checked_at=row.health_checked_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        has_secrets=bool(row.secrets_ciphertext),
    )


@router.get(
    "/kinds",
    response_model=list[IntegrationKind],
    summary="List integration kinds advertised by loaded plugins",
)
async def list_kinds(_user: CurrentUser, registry: RegistryDep) -> list[IntegrationKind]:
    out: list[IntegrationKind] = []
    for cap in sorted(registry.capabilities()):
        if not cap.startswith("integration."):
            continue
        providers = registry.providers_for(cap)
        if not providers:
            continue
        provider: IntegrationProvider = providers[0]  # type: ignore[assignment]
        out.append(
            IntegrationKind(
                kind=provider.kind,
                label=provider.label,
                config_schema=provider.config_schema or {},
                secret_fields=list(provider.secret_fields or ()),
            )
        )
    return out


@router.get(
    "",
    response_model=list[IntegrationRead],
    summary="List configured integrations",
)
async def list_integrations(
    _user: CurrentUser, session: SessionDep
) -> list[IntegrationRead]:
    rows = await IntegrationRepository(session).list_all()
    return [_to_read(r) for r in rows]


@router.post(
    "/test",
    response_model=IntegrationHealthRead,
    summary="Test a candidate configuration without saving it",
)
async def preflight_integration(
    body: IntegrationCreate,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> IntegrationHealthRead:
    """Run a healthcheck against an un-persisted candidate config.

    Useful as a "Test connection" button in the Connect dialog so the
    operator can verify reachability before clicking Save.
    """
    manager = _manager(session, registry, bus)
    manager.validate_config_against_schema(body.kind, body.config, body.secrets)
    report = await manager.preflight(
        kind=body.kind, config=body.config, secrets=body.secrets
    )
    return IntegrationHealthRead(
        integration_id="(preflight)",
        status=report.status,
        detail=report.detail,
        metadata=report.metadata,
    )


@router.post(
    "",
    response_model=IntegrationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an integration",
)
async def create_integration(
    body: IntegrationCreate,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
    skip_preflight: bool = Query(
        default=False,
        description=(
            "Skip the reachability check before creating. Use only when the "
            "upstream is intentionally unavailable (e.g. coordinated "
            "maintenance); the integration will be saved with an unknown "
            "health status."
        ),
    ),
) -> IntegrationRead:
    manager = _manager(session, registry, bus)
    manager.validate_config_against_schema(body.kind, body.config, body.secrets)
    repo = IntegrationRepository(session)
    if await repo.get_by_name(body.name):
        raise ConflictError("An integration with that name already exists")

    if not skip_preflight:
        report = await manager.preflight(
            kind=body.kind, config=body.config, secrets=body.secrets
        )
        if report.status == "error":
            raise ValidationError(
                "Cannot reach the upstream service with the provided "
                "configuration. Verify the URL and credentials, then try "
                "again. To save anyway, pass ?skip_preflight=true.",
                details={"detail": report.detail},
            )

    integration = Integration(
        name=body.name,
        kind=body.kind,
        enabled=body.enabled,
        config=body.config,
        poll_interval_seconds=body.poll_interval_seconds,
    )
    await manager.encrypt_and_set_secrets(integration, body.secrets)
    await repo.add(integration)

    # Seed health state from the preflight result so the dashboard shows
    # an accurate status immediately rather than waiting for the first
    # scheduler tick.
    if not skip_preflight:
        await manager.healthcheck(integration)

        # Stage 17 (audit follow-up): auto-snapshot discovered
        # libraries so the Path Mappings panel can surface unmapped
        # upstream paths without an extra round-trip. Non-fatal —
        # the upstream may not implement discovery (apprise, generic
        # webhook), in which case we just leave the field NULL. The
        # operator can hit the rediscover endpoint later.
        try:
            await _snapshot_discovered_paths(manager, integration)
        except Exception as exc:  # noqa: BLE001
            # Log + carry on. Discovery is advisory, not load-bearing.
            from app.core.logging import get_logger

            get_logger(__name__).warning(
                "integration.discover_paths_failed",
                integration_id=integration.id,
                kind=integration.kind,
                error=str(exc)[:200],
            )

    return _to_read(integration)


async def _snapshot_discovered_paths(
    manager: Any, integration: Integration
) -> None:
    """Stage 17 (audit follow-up): refresh ``discovered_paths`` from
    the upstream. Pure side-effect — caller decides whether to
    swallow exceptions or let them propagate.
    """
    from dataclasses import asdict
    from datetime import UTC, datetime

    discovered = await manager.discover_libraries(integration)
    now_iso = datetime.now(UTC).isoformat()
    integration.discovered_paths = [
        {
            "library_id": d.upstream_id,
            "label": d.name,
            "upstream_path": d.root_path or "",
            "discovered_at": now_iso,
        }
        for d in discovered
        # Skip entries without a path — they can't be mapped anyway,
        # and surfacing them in the panel would be confusing.
        if asdict(d).get("root_path")
    ]


@router.get(
    "/{integration_id}",
    response_model=IntegrationRead,
    summary="Get a single integration",
)
async def get_integration(
    integration_id: str, _user: CurrentUser, session: SessionDep
) -> IntegrationRead:
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")
    return _to_read(integration)


@router.patch(
    "/{integration_id}",
    response_model=IntegrationRead,
    summary="Update integration config or rotate secrets",
)
async def update_integration(
    integration_id: str,
    body: IntegrationUpdate,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
    skip_preflight: bool = Query(
        default=False,
        description=(
            "Skip the reachability check when changing config or secrets."
        ),
    ),
) -> IntegrationRead:
    repo = IntegrationRepository(session)
    integration = await repo.get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")

    manager = _manager(session, registry, bus)
    config_or_secrets_changed = body.config is not None or body.secrets is not None

    if config_or_secrets_changed:
        # Stage 23 (audit fix) — refuse a secrets-only PATCH that
        # tries to overwrite the stored ciphertext with the empty
        # dict. ``encrypt_and_set_secrets({})`` clears the column;
        # the dialog's UI gates this, but any other caller (or a
        # hand-crafted PATCH) would silently nuke credentials.
        if body.secrets is not None and not body.secrets:
            raise ValidationError(
                "Empty secrets payload would clear stored credentials. "
                "Omit ``secrets`` to leave the current ones untouched, "
                "or send non-empty values to rotate them."
            )

        new_config = body.config if body.config is not None else integration.config
        # Stage 23 (audit fix) — always validate the candidate config
        # against the schema when ``config`` is supplied, even if the
        # operator is reusing the stored secrets. The previous gate
        # (``if body.secrets is not None``) let a config-only PATCH
        # bypass schema validation entirely.
        if body.config is not None or body.secrets is not None:
            # Validate secrets-presence using whichever set we have.
            # For a config-only patch we approximate with an empty
            # dict for the secrets argument; ``required_secrets``
            # checks happen at the schema level and are not in
            # scope for a config-only mutation (the operator hasn't
            # touched secrets, so the stored ones are still valid).
            secrets_for_schema = body.secrets if body.secrets is not None else {}
            manager.validate_config_against_schema(
                integration.kind, new_config or {}, secrets_for_schema
            )
        # Preflight the candidate config against the upstream. We need a
        # full secrets dict, so when the operator is only changing config
        # we decrypt the existing secrets to test the new config with them.
        if not skip_preflight:
            secrets_for_preflight: dict[str, object]
            if body.secrets is not None:
                secrets_for_preflight = dict(body.secrets)
            elif integration.secrets_ciphertext:
                secrets_for_preflight = dict(
                    get_secret_box().decrypt_dict(integration.secrets_ciphertext)
                )
            else:
                secrets_for_preflight = {}
            report = await manager.preflight(
                kind=integration.kind,
                config=new_config or {},
                secrets=secrets_for_preflight,
            )
            if report.status == "error":
                raise ValidationError(
                    "Cannot reach the upstream service with the new "
                    "configuration. Changes were not saved. Pass "
                    "?skip_preflight=true to save anyway.",
                    details={"detail": report.detail},
                )
        integration.config = new_config or {}

    if body.secrets is not None:
        await manager.encrypt_and_set_secrets(integration, body.secrets)
    if body.name is not None:
        integration.name = body.name
    if body.enabled is not None:
        integration.enabled = body.enabled
    if body.poll_interval_seconds is not None:
        integration.poll_interval_seconds = body.poll_interval_seconds

    await session.flush()

    # Refresh persisted health state after a config/secrets change so the
    # dashboard reflects the new reality without waiting for the next tick.
    if config_or_secrets_changed and not skip_preflight:
        await manager.healthcheck(integration)

    return _to_read(integration)


@router.delete(
    "/{integration_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an integration",
)
async def delete_integration(
    integration_id: str, _admin: AdminUser, session: SessionDep
) -> None:
    repo = IntegrationRepository(session)
    integration = await repo.get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")
    await repo.delete(integration)


@router.post(
    "/{integration_id}/healthcheck",
    response_model=IntegrationHealthRead,
    summary="Run a healthcheck against an integration",
)
async def trigger_healthcheck(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> IntegrationHealthRead:
    # Bug-hunt 3: previously open to any authenticated user.
    # Triggering a healthcheck makes an outbound HTTP request
    # against the integration's (admin-configured) base_url and
    # surfaces network detail in the response — both
    # operationally sensitive. The dashboard's health summary is
    # already visible to non-admins (read-only); admin-gating
    # the *trigger* matches the rest of the integration write
    # surface, all of which is admin-only.
    manager = _manager(session, registry, bus)
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")
    report = await manager.healthcheck(integration)
    return IntegrationHealthRead(
        integration_id=integration.id,
        status=report.status,
        detail=report.detail,
        metadata=report.metadata,
    )


@router.get(
    "/{integration_id}/libraries",
    response_model=list[DiscoveredLibraryRead],
    summary="Discover libraries/sections on the upstream service",
)
async def discover_libraries(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> list[DiscoveredLibraryRead]:
    from dataclasses import asdict

    manager = _manager(session, registry, bus)
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")
    discovered = await manager.discover_libraries(integration)
    return [DiscoveredLibraryRead(**asdict(d)) for d in discovered]


@router.post(
    "/{integration_id}/discover-paths",
    summary="Stage 17: refresh the discovered_paths snapshot used by Path Mappings",
)
async def rediscover_paths(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> dict[str, Any]:
    """Refresh the integration's ``discovered_paths`` snapshot from
    the upstream. The panel renders the snapshot's mapped/missing/
    stale state; this endpoint is what the "Discover now" admin
    button calls. Returns the new snapshot.
    """
    manager = _manager(session, registry, bus)
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")
    await _snapshot_discovered_paths(manager, integration)
    await session.commit()
    return {
        "integration_id": integration.id,
        "discovered_paths": integration.discovered_paths or [],
    }


@router.post(
    "/{integration_id}/sync-tags",
    summary="Pull tags from the upstream and reconcile them with media_tags",
)
async def sync_tags(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> dict:
    from app.integrations.tag_sync import IntegrationTagSync

    manager = _manager(session, registry, bus)
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")
    tags = await manager.sync_tags(integration)
    report = await IntegrationTagSync(session=session, event_bus=bus).apply(
        integration, tags
    )
    return {
        "integration_id": report.integration_id,
        "inserted": report.inserted,
        "removed": report.removed,
        "title_count": report.title_count,
        "skipped_no_path": report.skipped_no_path,
    }


@router.post(
    "/{integration_id}/webhook-secret",
    summary="Stage 19: generate (or rotate) the webhook HMAC secret",
)
async def generate_webhook_secret(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
) -> dict[str, Any]:
    """Generate (or rotate) a per-integration webhook secret.

    The plaintext is returned in the response ONCE — the row holds
    only the ciphertext. Operators must copy the value into the
    upstream's webhook configuration immediately; we cannot fetch
    it again later.

    Idempotency: each call generates a fresh secret and replaces
    the previous one. The endpoint is admin-only because rotating
    is destructive (existing upstream signatures will start
    failing until the upstream's config is updated).
    """
    import secrets

    from app.security.secrets import get_secret_box

    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")

    # Refuse to mint a URL the receiver can't dispatch. The
    # ``/api/v1/webhooks/{kind}/{id}`` endpoint hardcodes a 4-kind
    # allowlist (sonarr/radarr/plex/jellyfin); rotating a secret
    # for any other kind would hand the operator a URL that 404s
    # the moment the upstream posts to it.
    from app.api.v1.webhooks import WEBHOOK_RECEIVER_KINDS

    if integration.kind not in WEBHOOK_RECEIVER_KINDS:
        raise ValidationError(
            f"Integration kind {integration.kind!r} does not accept "
            "inbound webhooks. Supported kinds: "
            f"{sorted(WEBHOOK_RECEIVER_KINDS)}.",
            details={
                "integration_id": integration.id,
                "kind": integration.kind,
                "supported_kinds": sorted(WEBHOOK_RECEIVER_KINDS),
            },
        )

    # 32 bytes of entropy → 64-char hex string. Comfortably above
    # the practical brute-force threshold for HMAC-SHA256.
    plaintext = secrets.token_hex(32)
    box = get_secret_box()
    integration.webhook_secret_ciphertext = box.encrypt_dict(
        {"value": plaintext}
    )
    await session.commit()
    return {
        "integration_id": integration.id,
        "webhook_secret": plaintext,
        "webhook_url_suffix": f"/api/v1/webhooks/{integration.kind}/{integration.id}",
        "instructions": (
            "Copy this secret into the upstream service's webhook "
            "configuration. Set the signature header to "
            "X-Auditarr-Signature with format sha256=<hex>. "
            "This value is NOT retrievable again — store it now."
        ),
    }


@router.get(
    "/{integration_id}/transcode-profiles",
    response_model=list[TranscodeProfileSummaryRead],
    summary="Stage 08: list the integration's available transcode profiles",
)
async def list_transcode_profiles(
    integration_id: str,
    _user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> list[TranscodeProfileSummaryRead]:
    """Stage 08 (v1.7) — return the provider-side transcode
    profiles for an integration so the Auditarr optimization
    profile editor can render them in a picker.

    Plan §438 (Tdarr) / §441 (Plex) / §443 (Jellyfin degrades to
    empty list). The endpoint is read-only and available to any
    authenticated user (profile editing itself is admin-gated
    elsewhere; just *listing* available targets doesn't change
    anything).

    Providers that don't implement ``list_transcode_profiles``
    return an empty list (the Protocol default), so the picker
    renders "(no profiles available)" rather than failing.
    """
    integration = await IntegrationRepository(session).get(integration_id)
    if integration is None:
        raise NotFoundError("Integration not found")

    manager = _manager(session, registry, bus)
    provider = manager.provider_for(integration.kind)
    if provider is None:
        raise NotFoundError(
            f"No provider registered for kind={integration.kind!r}"
        )
    if not hasattr(provider, "list_transcode_profiles"):
        return []

    config = manager.build_config(integration)
    profiles = await provider.list_transcode_profiles(config)
    return [
        TranscodeProfileSummaryRead(
            id=p.id,
            name=p.name,
            description=p.description,
            metadata=p.metadata,
        )
        for p in profiles
    ]


# ── Stage 10 (v1.7) — VirusTotal status surface ─────────────────


@router.get(
    "/virustotal/status",
    summary="VirusTotal quota + queue snapshot",
)
async def virustotal_status(
    _user: CurrentUser,
    session: SessionDep,
) -> dict:
    """Return the current VirusTotal quota state across all
    three windows (per-minute / per-day / per-month — addendum
    B.7) plus the queue size.

    The frontend's VirusTotal card on the Integrations page
    polls this so operators see how close they are to each
    quota limit and how many files are pending lookup.

    Per plan §516 the response carries:
        * quota_used_today, quota_limit (legacy fields)
        * queue_size
        * last_check_at
    Stage 10 extends with the three-window split required by
    addendum B.7. Operators on the free tier can see which
    window is closest to its cap.

    When no VT integration is configured, the response still
    surfaces an empty-state shape (zero quota usage, ``enabled
    =False``) so the frontend can render a "Not configured"
    state rather than 404'ing.
    """
    from sqlalchemy import func, select

    from plugins.virustotal.backend import (
        VT_DAILY_CEILING_DEFAULT,
        VT_MONTHLY_CEILING_DEFAULT,
        quota_snapshot,
    )

    # Find the VT integration row (at most one — Stage 19 audit
    # added uniqueness on kind for the VT case implicitly via
    # the integrations table's unique-name constraint, but
    # we still defensively handle multiple by picking the most
    # recent).
    vt_integration = (
        await session.execute(
            select(Integration)
            .where(Integration.kind == "virustotal")
            .order_by(Integration.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    # Per-integration overrides for the configured caps. When
    # no integration is configured, use the free-tier defaults
    # so the card renders sensibly.
    config = (vt_integration.config or {}) if vt_integration else {}
    daily_cap = int(
        config.get("daily_quota") or VT_DAILY_CEILING_DEFAULT
    )
    monthly_cap = int(
        config.get("monthly_quota") or VT_MONTHLY_CEILING_DEFAULT
    )
    snap = await quota_snapshot(daily_cap=daily_cap, monthly_cap=monthly_cap)

    # Queue size — COUNT(*) on vt_queue. Local import keeps
    # the dependency surface for this module unchanged when
    # the VT plugin isn't installed.
    from app.models.vt_queue import VtQueueItem

    queue_size = int(
        (
            await session.execute(
                select(func.count()).select_from(VtQueueItem)
            )
        ).scalar_one()
        or 0
    )

    return {
        # Stage 10 (addendum B.7) — three-window quota state.
        "minute_used": snap["minute_used"],
        "minute_cap": snap["minute_cap"],
        "minute_remaining": snap["minute_remaining"],
        "day_used": snap["day_used"],
        "day_cap": snap["day_cap"],
        "day_remaining": snap["day_remaining"],
        "month_used": snap["month_used"],
        "month_cap": snap["month_cap"],
        "month_remaining": snap["month_remaining"],
        # Plan §516 legacy field names — preserved for the
        # contract the plan specified. ``quota_used_today``
        # aliases ``day_used``; ``quota_limit`` aliases the
        # daily cap.
        "quota_used_today": snap["day_used"],
        "quota_limit": snap["day_cap"],
        # Queue + most-recent-check timestamps.
        "queue_size": queue_size,
        "last_check_at": snap["last_check_at"],
        # Integration enablement so the frontend can render
        # "Not configured" / "Configured but disabled" /
        # "Active" states.
        "enabled": bool(vt_integration and vt_integration.enabled),
        "configured": vt_integration is not None,
        # v1.11 follow-up — when VT returned 429 the plugin
        # suspends every lookup until next UTC midnight; surface
        # the expiry timestamp so the UI can render an explicit
        # badge and an admin Clear-backoff control.
        "rate_limited_until": snap.get("rate_limited_until"),
    }


# ── v1.11 follow-up — VT rate-limit escape hatch ──────────────


@router.post(
    "/virustotal/clear-backoff",
    summary="Clear the VT rate-limit backoff (admin)",
)
async def virustotal_clear_backoff(_admin: AdminUser) -> dict[str, Any]:
    """Operator escape hatch for the 429 backoff.

    When VT returns 429 the plugin sets a Redis-backed key
    ``vt:quota:rate_limited_until`` to next UTC midnight, after
    which every lookup short-circuits and the drain skips the
    queue entirely. If the operator believes the underlying
    cause is resolved (key swap, quota reset, etc.) they can
    POST here to clear the key immediately. The next drain tick
    then resumes consuming the queue.
    """
    from plugins.virustotal.backend import clear_rate_limit

    cleared = await clear_rate_limit()
    return {"cleared": cleared}


# ── Stage 32 — VT queue listing for the inline drawer ─────────


@router.get(
    "/virustotal/queue",
    summary="List files awaiting VirusTotal lookup or recently looked up",
)
async def virustotal_queue(
    _user: CurrentUser,
    session: SessionDep,
    status: str = "pending",
    limit: int = 50,
) -> dict[str, Any]:
    """Operator-facing list of files in the VT pipeline.

    ``status=pending`` returns rows still in ``vt_queue`` (the
    drain worker hasn't completed them); ``status=done`` returns
    media files whose ``vt_status`` is non-null (looked up,
    verdict recorded). Used by the Integrations page tile drawer
    so an operator can see exactly which files are waiting.
    """
    limit = max(1, min(200, limit))
    # Sweep fix — ``select`` was imported only inside
    # ``virustotal_status``; this handler used it but never
    # imported it, causing a NameError on every call. Same
    # local-import pattern used by other handlers in this file.
    from sqlalchemy import func, select

    from app.models.media import MediaFile
    from app.models.vt_queue import VtQueueItem

    if status not in {"pending", "done"}:
        raise ValidationError("status must be 'pending' or 'done'")

    if status == "pending":
        # v1.11 — separate ``total`` COUNT(*) so the drawer tab
        # badge reflects the real pending-queue size, not the
        # ``limit``-capped page. Pre-fix the badge stuck at 100
        # (or whatever ``limit`` the client passed) once the queue
        # grew past it, leading operators to think the auto-drain
        # had stalled.
        total = int(
            await session.scalar(
                select(func.count()).select_from(VtQueueItem)
            )
            or 0
        )
        stmt = (
            select(
                MediaFile.id,
                MediaFile.filename,
                MediaFile.path,
                MediaFile.size_bytes,
                VtQueueItem.enqueued_at,
                VtQueueItem.last_attempted_at,
                VtQueueItem.attempt_count,
            )
            .join(MediaFile, MediaFile.id == VtQueueItem.media_file_id)
            .order_by(VtQueueItem.enqueued_at.asc())
            .limit(limit)
        )
        rows = (await session.execute(stmt)).all()
        items = [
            {
                "media_file_id": r.id,
                "filename": r.filename,
                "path": r.path,
                "size_bytes": r.size_bytes,
                "enqueued_at": (
                    r.enqueued_at.isoformat() if r.enqueued_at else None
                ),
                "last_attempted_at": (
                    r.last_attempted_at.isoformat()
                    if r.last_attempted_at
                    else None
                ),
                "attempt_count": r.attempt_count,
                "verdict": None,
            }
            for r in rows
        ]
    else:
        # ``done`` = rows that have a vt_status. Order by mtime
        # desc as a proxy for "most-recently looked up" since the
        # MediaFile model doesn't track the lookup timestamp.
        # v1.11 — separate ``total`` COUNT(*) — see the
        # ``pending`` branch for the rationale. Without this the
        # "Looked up" tab badge sticks at the page cap once the
        # operator's library accumulates more than ``limit``
        # verdict rows, which is most installs after a single
        # drain pass.
        total = int(
            await session.scalar(
                select(func.count())
                .select_from(MediaFile)
                .where(MediaFile.vt_status.is_not(None))
            )
            or 0
        )
        stmt = (
            select(
                MediaFile.id,
                MediaFile.filename,
                MediaFile.path,
                MediaFile.size_bytes,
                MediaFile.vt_status,
                MediaFile.mtime,
            )
            .where(MediaFile.vt_status.is_not(None))
            .order_by(MediaFile.mtime.desc())
            .limit(limit)
        )
        rows = (await session.execute(stmt)).all()
        items = [
            {
                "media_file_id": r.id,
                "filename": r.filename,
                "path": r.path,
                "size_bytes": r.size_bytes,
                "enqueued_at": None,
                "last_attempted_at": (
                    r.mtime.isoformat() if r.mtime else None
                ),
                "attempt_count": 0,
                "verdict": r.vt_status,
            }
            for r in rows
        ]

    return {
        "status": status,
        "items": items,
        # ``count`` retained for backwards compatibility — equals
        # the number of items in this page response.
        "count": len(items),
        # ``total`` is the true row count regardless of page size.
        # The drawer tab badge reads this so it doesn't lie when
        # the queue / verdict set grows past the page limit.
        "total": total,
    }


# ── Manual VirusTotal drain trigger ──────────────────────────


@router.post(
    "/virustotal/drain",
    summary="Drain the VirusTotal lookup queue right now",
)
async def virustotal_drain(
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
    batch_size: int = 20,
) -> dict[str, Any]:
    """Manually trigger the VT drain worker.

    Wraps the same job runner the Automation page schedules, so
    an operator can flush the queue immediately instead of
    waiting for the next scheduled tick. Admin-only because it
    consumes VT quota (and may surface alerts).

    Returns the per-row counters from
    :func:`plugins.virustotal.backend.drain_vt_queue`. The
    response also carries a ``reason`` field when the integration
    isn't configured or the API key is missing, mirroring the
    automation-job return shape.
    """
    from sqlalchemy import select

    from app.models.integration import Integration
    from plugins.virustotal.backend import (
        VT_DAILY_CEILING_DEFAULT,
        VT_DRAIN_DEFAULT_BATCH_SIZE,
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
        return {
            "reason": "no_vt_integration",
            "examined": 0,
            "looked_up": 0,
            "persisted": 0,
        }

    # We need an integration manager to decrypt the API key. The
    # automation runner uses the registry + secret box; we mirror
    # that here using the FastAPI dependency.
    manager = IntegrationManager(
        session=session,
        registry=registry,
        secret_box=get_secret_box(),
        event_bus=bus,
    )
    config = manager.build_config(integration)
    api_key = str(config.secrets.get("api_key", "")).strip()
    if not api_key:
        return {
            "reason": "missing_api_key",
            "examined": 0,
            "looked_up": 0,
            "persisted": 0,
        }

    options = config.options or {}
    daily_quota = int(options.get("daily_quota") or VT_DAILY_CEILING_DEFAULT)
    monthly_quota = int(
        options.get("monthly_quota") or VT_MONTHLY_CEILING_DEFAULT
    )
    timeout = float(options.get("timeout_seconds") or 10)
    effective_batch = max(1, min(200, batch_size or VT_DRAIN_DEFAULT_BATCH_SIZE))

    counters = await drain_vt_queue(
        session,
        integration_id=integration.id,
        api_key=api_key,
        daily_quota=daily_quota,
        monthly_quota=monthly_quota,
        timeout=timeout,
        batch_size=effective_batch,
        event_bus=bus,
    )
    return counters


# ── v1.9 Stage 7.1 — path mapping + webhook whitelist discovery ──


@router.post(
    "/{integration_id}/discover-path-mappings",
    summary="Suggest path_mappings rows based on the upstream's root folders",
)
async def discover_path_mappings_endpoint(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> dict[str, Any]:
    """Probe the upstream's root folder / library endpoint and
    return suggested path_mappings rows.

    The endpoint is admin-only because it makes outbound HTTP
    requests to the integration's configured base_url, which is
    a side-effect-bearing operation we don't want non-admins
    triggering. Mirror the existing admin gate on
    POST /integrations/{id}/healthcheck.

    Always returns HTTP 200 even on probe failure — the
    suggestions list is just empty in that case. Surfacing the
    error as a 5xx would prevent the operator from seeing the
    "no suggestions, type manually" path.
    """
    from app.integrations.discovery import discover_path_mappings

    repo = IntegrationRepository(session)
    integration = await repo.get(integration_id)
    if integration is None:
        raise NotFoundError(f"Integration {integration_id!r} not found")

    manager = _manager(session, registry, bus)
    suggestions = await discover_path_mappings(
        session=session,
        manager=manager,
        integration=integration,
    )
    return {
        "integration_id": integration.id,
        "kind": integration.kind,
        "suggestions": [s.to_dict() for s in suggestions],
    }


@router.post(
    "/{integration_id}/discover-webhook-sources",
    summary="Surface recently-observed webhook source IPs",
)
async def discover_webhook_sources_endpoint(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
) -> dict[str, Any]:
    """Read the last 24 hours of ``webhook.received`` audit log
    rows for this integration and surface the distinct source
    IPs with counts. Operator uses this to populate the source
    whitelist with the IPs that have actually been reaching
    them — no guessing.

    Returns ``[]`` when there's nothing in the audit log;
    that's a normal state for a new install."""
    from app.integrations.discovery import discover_webhook_sources

    repo = IntegrationRepository(session)
    integration = await repo.get(integration_id)
    if integration is None:
        raise NotFoundError(f"Integration {integration_id!r} not found")

    sources = await discover_webhook_sources(
        session=session,
        integration=integration,
    )
    return {
        "integration_id": integration.id,
        "sources": sources,
    }


# ── v1.9 Stage 7.2 — upstream tag listing ───────────────────────


@router.get(
    "/{integration_id}/upstream-tags",
    summary="List tags available on the upstream",
)
async def list_upstream_tags(
    integration_id: str,
    _admin: AdminUser,
    session: SessionDep,
    registry: RegistryDep,
    bus: EventBusDep,
) -> dict[str, Any]:
    """For Sonarr / Radarr / Bazarr integrations, GET the
    upstream's ``/api/v3/tag`` endpoint and return the label
    list. The frontend uses this to populate the tag-
    allowlist / -denylist autocomplete chips: the operator
    sees only tags that actually exist on the upstream,
    eliminating typos.

    Other kinds return ``[]`` (no tag concept).
    """
    repo = IntegrationRepository(session)
    integration = await repo.get(integration_id)
    if integration is None:
        raise NotFoundError(f"Integration {integration_id!r} not found")

    if integration.kind not in ("sonarr", "radarr", "bazarr"):
        return {
            "integration_id": integration.id,
            "kind": integration.kind,
            "tags": [],
        }

    from app.core.http import async_client

    manager = _manager(session, registry, bus)
    try:
        config = manager.build_config(integration)
    except Exception:
        return {
            "integration_id": integration.id,
            "kind": integration.kind,
            "tags": [],
        }

    base_url = str(config.options.get("base_url", "")).rstrip("/")
    api_key = str(config.secrets.get("api_key", ""))
    if not base_url or not api_key:
        return {
            "integration_id": integration.id,
            "kind": integration.kind,
            "tags": [],
        }

    headers = {"X-Api-Key": api_key}
    try:
        import httpx

        async with async_client(
            base_url=base_url, headers=headers, timeout=15.0
        ) as client:
            # Sonarr/Radarr use /api/v3/tag; Bazarr doesn't have
            # a tag endpoint per se — we surface a synthetic
            # tag list (missing-subs:<lang>) derived from the
            # languages endpoint. Hidden behind the same surface.
            if integration.kind == "bazarr":
                # Bazarr's languages endpoint — used to
                # synthesize the "missing-subs:<lang>" tags
                # Auditarr generates.
                response = await client.get("/api/system/languages")
                response.raise_for_status()
                tags = _bazarr_language_tags(response.json())
            else:
                response = await client.get("/api/v3/tag")
                response.raise_for_status()
                payload = response.json() or []
                tags = [
                    str(entry.get("label"))
                    for entry in payload
                    if entry.get("label")
                ]
    except httpx.HTTPError:
        tags = []

    return {
        "integration_id": integration.id,
        "kind": integration.kind,
        "tags": sorted(set(tags)),
    }
