"""Dashboard router (``/api/v1/dashboard``)."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.auth_deps import CurrentUser
from app.api.dependencies import SessionDep, SettingsDep
from app.schemas.dashboard import (
    AttentionStatsRead,
    CategoryBreakdownRead,
    CompositionRead,
    DashboardOverviewRead,
    DashboardSeriesRead,
    ForeignAudioSummaryRead,
    IncompatibleMediaSummaryRead,
    IntegrationHealthRead,
    LibrarySeverityRead,
    ReclaimPreviewRead,
    ReclaimPreviewRequest,
    RecentJobRunRead,
    RecentScanRead,
    SidebarBadgesRead,
    TopRuleRead,
    TranscodeInsightsRead,
)
from app.services.dashboard import DashboardStats
from app.services.dashboard.composition import LibraryCompositionService
from app.services.dashboard.stats import resolve_issue_min_severity_rank

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _issue_min_rank(settings) -> int:
    """Resolve the configured issues-open threshold label to a rank.

    Stage 4 (audit follow-up): the dashboard tile and sidebar badge
    now honour ``dashboard_issue_min_severity``. Read at request time
    so a runtime-settings override applied via ``PUT /system/runtime-settings``
    takes effect immediately (no service restart required).
    """
    return resolve_issue_min_severity_rank(
        getattr(settings, "dashboard_issue_min_severity", "warn")
    )


@router.get(
    "/overview",
    response_model=DashboardOverviewRead,
    summary="Headline numbers for the dashboard",
)
async def overview(
    _user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> DashboardOverviewRead:
    data = await DashboardStats(
        session, issue_min_severity_rank=_issue_min_rank(settings)
    ).overview()
    return DashboardOverviewRead.model_validate(data)


@router.get(
    "/series",
    response_model=DashboardSeriesRead,
    summary="Daily rollups for sparkline charts (Stage 14.1)",
)
async def series(
    _user: CurrentUser,
    session: SessionDep,
    days: int = Query(30, ge=1, le=90),
) -> DashboardSeriesRead:
    data = await DashboardStats(session).series(days=days)
    return DashboardSeriesRead.model_validate(data)


@router.get(
    "/libraries",
    response_model=list[LibrarySeverityRead],
    summary="Per-library severity breakdown",
)
async def libraries(
    _user: CurrentUser, session: SessionDep
) -> list[LibrarySeverityRead]:
    rows = await DashboardStats(session).library_severity()
    return [LibrarySeverityRead.model_validate(row) for row in rows]


@router.get(
    "/severity-by-category",
    summary="Per-category severity counts (media / subtitle / image / metadata / junk)",
)
async def severity_by_category(
    _user: CurrentUser, session: SessionDep
) -> dict[str, dict]:
    """Stage 38 review fix — severity counts split per category.

    Drives the Library Health card's Media vs Subtitles donuts so
    each panel paints from a real category-filtered slice instead
    of the whole-library proxy the dashboard ran on initially.
    """
    rows = await DashboardStats(session).severity_by_category()
    return {
        category: {
            "ok": counts.ok,
            "info": counts.info,
            "warn": counts.warn,
            "high": counts.high,
            "error": counts.error,
            "crit": counts.crit,
            "total": counts.total,
        }
        for category, counts in rows.items()
    }


@router.get(
    "/integrations",
    response_model=list[IntegrationHealthRead],
    summary="Integration health snapshot",
)
async def integrations(
    _user: CurrentUser, session: SessionDep
) -> list[IntegrationHealthRead]:
    rows = await DashboardStats(session).integration_health()
    return [IntegrationHealthRead.model_validate(row) for row in rows]


@router.get(
    "/top-rules",
    response_model=list[TopRuleRead],
    summary="Rules ranked by current match count",
)
async def top_rules(
    _user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=5, ge=1, le=50),
) -> list[TopRuleRead]:
    rows = await DashboardStats(session).top_rules(limit=limit)
    return [TopRuleRead.model_validate(row) for row in rows]


@router.get(
    "/recent-scans",
    response_model=list[RecentScanRead],
    summary="Recent scan runs",
)
async def recent_scans(
    _user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=10, ge=1, le=100),
) -> list[RecentScanRead]:
    rows = await DashboardStats(session).recent_scans(limit=limit)
    return [RecentScanRead.model_validate(row) for row in rows]


@router.get(
    "/recent-job-runs",
    response_model=list[RecentJobRunRead],
    summary="Recent automation job runs",
)
async def recent_job_runs(
    _user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=10, ge=1, le=100),
) -> list[RecentJobRunRead]:
    rows = await DashboardStats(session).recent_job_runs(limit=limit)
    return [RecentJobRunRead.model_validate(row) for row in rows]


@router.get(
    "/sidebar-badges",
    response_model=SidebarBadgesRead,
    summary="Counters for the sidebar navigation badges",
)
async def sidebar_badges(
    _user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> SidebarBadgesRead:
    badges = await DashboardStats(
        session, issue_min_severity_rank=_issue_min_rank(settings)
    ).sidebar_badges()
    return SidebarBadgesRead(**badges)


# ── Stage 26: library composition ─────────────────────────────
@router.get(
    "/categories",
    response_model=list[CategoryBreakdownRead],
    summary="Library composition grouped by codec / container (Stage 26)",
)
async def categories(
    _user: CurrentUser,
    session: SessionDep,
    # v1.9 audit fix (LOG-AUDIT-1): the upper bound used to be
    # 50, but ``CodecFilterMenu`` legitimately fetches up to 64
    # to cover libraries with many distinct codecs/containers.
    # Every files-page render hit a 422 before this raise. We
    # cap at 128 — generous enough for any realistic library
    # without unbounded growth.
    limit: int = Query(default=12, ge=1, le=128),
) -> list[CategoryBreakdownRead]:
    """Returns up to ``limit`` rows per group, ordered by total size
    descending. The response interleaves the ``video_codec`` group
    and the ``container`` group; the UI partitions them by the
    ``group`` discriminator.

    Real data — sourced from probed ``video_codec`` and
    ``container`` columns on ``media_files`` that ffprobe populates
    during a scan. Files the scanner couldn't probe are collapsed
    into a single ``unknown`` row per group rather than padding the
    response with NULL entries — a non-trivial ``unknown`` count is
    a useful signal that the probe stage is failing on some files.
    """
    rows = await DashboardStats(session).categories(limit=limit)
    return [CategoryBreakdownRead.model_validate(row) for row in rows]


# ── v1.9 Stage 3.3 — Library composition ───────────────────────


@router.get(
    "/composition",
    response_model=CompositionRead,
    summary="Library composition payload for the redesigned Categories card",
)
async def composition(
    _user: CurrentUser,
    session: SessionDep,
    library_id: str | None = Query(default=None),
) -> CompositionRead:
    """Build the full composition payload in one call.

    v1.9 Stage 3.3 — replaces the bar-graph Categories card with a
    structured panel: resolutions, top extensions, normalized
    container labels, subtitle formats and languages, audio
    languages, unknown-track counts, internal-vs-external subtitle
    split, orphan count, and a per-cell median-bitrate matrix.

    All aggregations are scoped to ``category == 'media'`` rows
    (v1.9 Stage 3.5) — sidecar files (.nfo, .jpg, .srt) never
    inflate the counts. The external-subtitle row of the
    internal/external section is the one exception: it joins on
    ``category == 'subtitle'`` so the operator can compare
    embedded-stream coverage vs sidecar coverage on the same card.

    ``library_id`` scopes every section. Omit it to get a
    library-agnostic view across the whole install — useful for
    the dashboard's default state before the operator picks a
    library.
    """
    payload = await LibraryCompositionService(session).build(
        library_id=library_id
    )
    return CompositionRead.model_validate(payload)


# ── v1.9 Stage 9.5.7 (OP-8 / OP-9) ──────────────────────────────


@router.get(
    "/foreign-audio",
    response_model=ForeignAudioSummaryRead,
    summary="Files with non-preferred audio and no preferred subtitles",
)
async def foreign_audio(
    _user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> ForeignAudioSummaryRead:
    """v1.9 Stage 9.5.7 (OP-8) — dashboard surface for media
    whose primary audio is in a non-preferred language AND that
    carries no subtitle track in any preferred language.

    The preferences come from
    ``settings.preferred_audio_languages`` and
    ``settings.preferred_subtitle_languages`` (operator-editable
    in Settings → Workspace). When both lists are empty the
    surface reports zero — the operator hasn't asked for any
    filtering, so there's nothing to flag.
    """
    from app.services.dashboard.foreign_audio import (
        ForeignAudioService,
    )

    svc = ForeignAudioService(session=session, settings=settings)
    return await svc.summary()


@router.get(
    "/incompatible-media",
    response_model=IncompatibleMediaSummaryRead,
    summary="Files flagged by rules carrying incompatible-audio/video actions",
)
async def incompatible_media(
    _user: CurrentUser,
    session: SessionDep,
) -> IncompatibleMediaSummaryRead:
    """v1.9 Stage 9.5.7 (OP-9) — dashboard surface for media
    flagged by operator-authored rules whose action set carries
    ``incompatible_audio`` or ``incompatible_video`` semantics
    (via add_tag actions whose tag matches the conventional
    ``incompatible-audio`` / ``incompatible-video`` names).

    The matching rules are configured by the operator via the
    existing rule editor; this surface just counts files where
    any such rule fired. Zero counts when no such rule exists,
    or when no rule has matched any file yet.
    """
    from app.services.dashboard.incompatible_media import (
        IncompatibleMediaService,
    )

    return await IncompatibleMediaService(session=session).summary()


@router.get(
    "/attention-stats",
    response_model=AttentionStatsRead,
    summary="Extra counters for the dashboard's Needs-attention card",
)
async def attention_stats(
    _user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> AttentionStatsRead:
    """v1.11.1 — three batched counters the Needs-attention card
    needs alongside the existing critical / incompatible / foreign
    surfaces:

      * executables — files whose extension is in the operator's
        hash-worker allow-list. Surfaces malware-vector formats
        the operator probably wants to vet.
      * VT-flagged — files whose ``vt_status`` is ``malicious``
        or ``suspicious`` (addendum B.4). Pre-fix the operator
        had no dashboard-level signal for VT verdicts; they had
        to filter ``/files`` by vt_status manually.
      * Junk / Unknown — files in those two classifier buckets.
        Cleanup candidates.

    One endpoint instead of three so the card renders without N
    round-trips.
    """
    from app.services.dashboard.attention_stats import AttentionStatsService

    # v1.11.1 — honour the operator's executable allow-list. The
    # canonical setting key is ``hash_auto_extensions`` (defined
    # on ``Settings`` + in runtime_settings_schema); the same CSV
    # the hash worker uses to decide which files to hash for VT
    # lookup. Reusing it keeps "what counts as an executable" in
    # one place across the app. ``getattr`` is defensive against
    # older Settings shapes that predate the field. Empty / unset
    # → pass None so the service falls back to the static
    # ``classifier.EXECUTABLE_EXTS`` seed.
    raw = getattr(settings, "hash_auto_extensions", "") or ""
    parsed = {
        part.strip().lstrip(".").lower()
        for part in raw.split(",")
        if part.strip()
    }
    return await AttentionStatsService(session=session).summary(
        executable_exts=parsed or None,
    )


@router.get(
    "/transcode-insights",
    response_model=TranscodeInsightsRead,
    summary="Transcode breakdown for the dashboard Silently-costing card",
)
async def transcode_insights(
    _user: CurrentUser,
    session: SessionDep,
    days: int = Query(default=30, ge=1, le=365),
) -> TranscodeInsightsRead:
    """v1.11.1 — replaces the single "top transcoded files" list
    with a richer breakdown over the trailing ``days`` window:

      * top video + audio codecs forcing transcodes
      * top devices triggering transcodes + each device's most
        common transcode reasons ("what this device doesn't like")
      * top transcode reasons overall
      * average source bitrate split direct-play vs transcoded
        (operators want the per-stream weight, not aggregate
        traffic — transcoded streams that re-encode to a lower
        bitrate dominate when the source is a fat remux)

    All four breakdowns come from one service call so the card
    renders without N round-trips. Range mirrors the existing
    dashboard range selector (1–365 days)."""
    from app.services.dashboard.transcode_insights import (
        TranscodeInsightsService,
    )

    return await TranscodeInsightsService(session=session).summary(
        days=days
    )


@router.post(
    "/reclaim-preview",
    response_model=ReclaimPreviewRead,
    summary="Estimate reclaimable bytes for an operator-chosen transcode target",
)
async def reclaim_preview(
    body: ReclaimPreviewRequest,
    _user: CurrentUser,
    session: SessionDep,
) -> ReclaimPreviewRead:
    """v1.11.1 — drives the Dashboard's Reclaimable card
    interactive picker.

    The operator picks a target codec / container / bitrate and
    filters the source pool by current codec / container / size /
    bitrate. We compute the matching file count + estimated
    reclaim bytes + a top-N sample of candidate files (biggest
    individual reclaim first). The actual transcode is queued via
    the existing optimization-profile flow, not this endpoint —
    this is preview-only.
    """
    from app.services.dashboard.reclaim_preview import (
        ReclaimPreviewService,
    )

    return await ReclaimPreviewService(session=session).preview(body)
