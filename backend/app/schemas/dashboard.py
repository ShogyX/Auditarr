"""Dashboard API schemas."""

from __future__ import annotations

import datetime as _dt

from pydantic import BaseModel, ConfigDict, Field


class SeverityCountsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ok: int
    info: int
    warn: int
    high: int
    error: int
    crit: int
    total: int


class OptimizationCountsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    queued: int
    running: int
    completed: int
    failed: int


class DashboardOverviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    file_count: int
    library_count: int
    integration_count: int
    integration_ok_count: int
    rule_count: int
    rule_enabled_count: int
    severity_counts: SeverityCountsRead
    issues_open: int
    optimization_counts: OptimizationCountsRead
    last_scan_at: _dt.datetime | None
    total_size_bytes: int = 0


class LibrarySeverityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    library_id: str
    library_name: str
    file_count: int
    severity: SeverityCountsRead


class IntegrationHealthRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    integration_id: str
    name: str
    kind: str
    enabled: bool
    health_status: str
    health_detail: str | None
    health_checked_at: _dt.datetime | None


class TopRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule_id: str
    name: str
    enabled: bool
    match_count: int


class RecentScanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    library_id: str
    library_name: str
    mode: str
    status: str
    files_seen: int
    started_at: _dt.datetime | None
    finished_at: _dt.datetime | None


class RecentJobRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_kind: str
    status: str
    trigger: str
    started_at: _dt.datetime
    duration_ms: int | None
    error: str | None


class SidebarBadgesRead(BaseModel):
    issuesOpen: int
    rulesEnabled: int
    activeOptimizations: int


# Stage 14.1: dashboard sparkline series.
class DashboardSeriesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    days: int
    issues_opened: list[int]
    issues_resolved: list[int]
    integrity_score: list[float]
    files_seen: list[int]


# Stage 26: library composition by codec / container.
class CategoryBreakdownRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    group: str  # "video_codec" | "container"
    file_count: int
    total_size_bytes: int


# ── v1.9 Stage 3.3 — Composition ──────────────────────────────


class CompositionRowRead(BaseModel):
    """One row in any of the composition sections."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    count: int
    total_size_bytes: int = 0


class BitrateMatrixRowRead(BaseModel):
    """One row in the median-bitrate matrix."""

    model_config = ConfigDict(from_attributes=True)

    library_id: str | None
    library_name: str | None
    resolution_key: str
    video_codec: str | None
    container: str | None
    file_count: int
    median_bitrate_kbps: int


class CompositionRead(BaseModel):
    """Full composition payload for the new Categories card."""

    model_config = ConfigDict(from_attributes=True)

    resolutions: list[CompositionRowRead]
    extensions: list[CompositionRowRead]
    containers: list[CompositionRowRead]
    subtitle_formats: list[CompositionRowRead]
    subtitle_languages: list[CompositionRowRead]
    audio_languages: list[CompositionRowRead]
    unknown_tracks: dict[str, int]
    subtitles_internal_external: dict[str, int]
    orphan_count: int
    bitrate_matrix: list[BitrateMatrixRowRead]


# v1.9 Stage 9.5.7 (OP-8 / OP-9) — language-preference + rule-flagged surfaces.


class ForeignAudioSummaryRead(BaseModel):
    """Foreign-audio surfacing for the dashboard.

    A file qualifies when:
      * its primary audio track's language is NOT in
        ``preferred_audio_languages``, AND
      * it carries NO subtitle track in any of
        ``preferred_subtitle_languages``.

    The operator-configurable preferences are echoed back in
    the response so the UI's "settings → operator preferences"
    callout can render the active values without a second
    fetch.
    """

    model_config = ConfigDict(from_attributes=True)

    count: int
    sample_ids: list[str]
    preferred_audio_languages: list[str]
    preferred_subtitle_languages: list[str]


class IncompatibleMediaSummaryRead(BaseModel):
    """Rule-flagged incompatible-media count for the dashboard.

    Any file with at least one ``rule_evaluations`` row tagged
    by a rule whose action set carries ``incompatible_audio``
    or ``incompatible_video`` semantics (via the rule's
    actions_summary). The matching rules are operator-authored;
    this surface just counts files where any such rule fired.
    """

    model_config = ConfigDict(from_attributes=True)

    count: int
    sample_ids: list[str]


class AttentionStatsRead(BaseModel):
    """v1.11.1 — extra counters for the dashboard's
    Needs-your-attention card.

    Each field is a single batched COUNT(*); the endpoint returns
    them together so the card renders without N round-trips. The
    UI maps each non-zero count to its own row in the attention
    list and links to a pre-filtered ``/files`` query for drill-in.

    Fields:

    * ``executables_count`` — files whose extension is in the
      operator's hash-worker executable allow-list (or the
      seeded default when no override is configured). These are
      the highest-priority malware vectors in a media library
      and warrant a dedicated row.

    * ``vt_suspicious_count`` — files whose ``vt_status`` is
      ``"malicious"`` or ``"suspicious"`` per addendum B.4.
      Zero counts when VT isn't configured or no scan has
      surfaced bad reputations yet.

    * ``junk_unknown_count`` — files whose ``category`` is
      ``"junk"`` (recognised noise) or ``"unknown"`` (extension
      the scanner couldn't classify). Operators routinely treat
      these as cleanup candidates; pre-fix they had to filter
      ``/files`` manually to find the count.

    All three default to 0 so the response is always renderable
    even on a fresh install.
    """

    model_config = ConfigDict(from_attributes=True)

    executables_count: int = 0
    vt_suspicious_count: int = 0
    junk_unknown_count: int = 0


# ── v1.11.1 — Silently-costing card aggregates ─────────────────


class CodecCountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    codec: str
    count: int


class DeviceTranscodesRead(BaseModel):
    """Per-device transcode totals + each device's top reasons.

    ``device`` is the canonical label (``device_kind`` if set,
    falling back to ``device_name``). ``top_reasons`` is the
    most-common ``reason_code`` values for THIS device in the
    window — surfacing "what this device doesn't like" instead
    of just the overall reason mix.
    """

    model_config = ConfigDict(from_attributes=True)

    device: str
    count: int
    top_reasons: list[str]


class ReasonCountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reason: str
    count: int


class BitrateSplitRead(BaseModel):
    """Average source bitrate in kbps, split by playback decision.

    Both fields are nullable because a window with no events of
    that decision returns no row (rather than 0). The UI renders
    each side separately so it doesn't need to fabricate a value
    when one side is silent.
    """

    model_config = ConfigDict(from_attributes=True)

    direct_play_kbps: int | None = None
    transcode_kbps: int | None = None


class TranscodeInsightsRead(BaseModel):
    """v1.11.1 — Dashboard Silently-costing card payload.

    The dashboard's transcode insight surface used to be a flat
    "top transcoded files" list. The redesign decomposes the cost
    along the four axes the operator actually tunes: which codecs
    fail, which devices fail, why those devices fail, and how the
    average stream weight changes when a transcode kicks in.

    Bounded to one ``range_days`` window so it lines up with the
    existing range selector at the top of the dashboard.
    """

    model_config = ConfigDict(from_attributes=True)

    range_days: int
    transcode_total: int = 0
    direct_play_total: int = 0
    top_video_codecs: list[CodecCountRead] = []
    top_audio_codecs: list[CodecCountRead] = []
    top_devices: list[DeviceTranscodesRead] = []
    top_reasons: list[ReasonCountRead] = []
    avg_bitrate_kbps: BitrateSplitRead = BitrateSplitRead()


# ── v1.11.1 — Reclaim preview ─────────────────────────────────


class ReclaimPreviewRequest(BaseModel):
    """v1.11.1 — operator-driven reclaim preview filters.

    Drives the Dashboard's Reclaimable card interactive picker.
    Three target parameters describe the desired output (codec,
    container, combined bitrate) plus four filters narrow the
    source pool (current codec / container / size floor / bitrate
    floor). The service estimates total reclaim against the
    matching files; the actual transcode is queued via the
    existing optimization-profile flow.
    """

    model_config = ConfigDict(extra="forbid")

    # Targets. Codec + container are informational (echoed back
    # for the UI summary line); bitrate drives the estimate.
    target_codec: str = Field(min_length=1, max_length=32)
    target_container: str = Field(min_length=1, max_length=32)
    target_bitrate_kbps: int = Field(ge=100, le=200_000)

    # Filters. Empty lists / nulls mean "no constraint".
    source_codecs: list[str] = Field(default_factory=list, max_length=20)
    containers: list[str] = Field(default_factory=list, max_length=20)
    min_size_bytes: int | None = Field(default=None, ge=0)
    min_bitrate_kbps: int | None = Field(default=None, ge=0)


class ReclaimPreviewSampleRead(BaseModel):
    """One candidate file in the reclaim preview."""

    model_config = ConfigDict(from_attributes=True)

    media_file_id: str
    path: str
    filename: str
    current_size_bytes: int
    est_new_size_bytes: int
    est_reclaim_bytes: int
    source_codec: str | None
    container: str | None
    source_bitrate_kbps: int


class ReclaimPreviewRead(BaseModel):
    """Aggregate reclaim + top-N candidate samples.

    The candidate sample is bounded server-side so the dashboard
    payload stays under a few KB even when the filter matches
    thousands of files. ``candidate_count`` covers the full match;
    the operator's "queue all" CTA links to the optimization page
    where they can act on the full set.
    """

    model_config = ConfigDict(from_attributes=True)

    candidate_count: int
    total_current_bytes: int
    total_target_bytes: int
    est_reclaim_bytes: int
    target_codec: str
    target_container: str
    target_bitrate_kbps: int
    samples: list[ReclaimPreviewSampleRead]
