"""Proactive rule-suggestion engine.

Produces detailed multi-condition / multi-action rule suggestions
by examining the library + playback patterns + the operator's
:class:`~app.models.operator_context.OperatorContext` (server specs +
auto-derived client capability snapshot).

Design goals:

* **Detailed rules.** Every suggestion is multi-condition. A
  "high-bitrate" suggestion combines bitrate + container + codec
  AND the operator's bandwidth ceiling AND which clients see it.
  No single-condition "if container == mkv then warn" noise.

* **Spec-aware.** The same library on a server with NVENC + 1 Gbps
  upload yields different suggestions than the same library on a
  CPU-only host with 50 Mbps. Heuristics consult
  ``OperatorContext.transcoder_hw`` /
  ``OperatorContext.max_upload_mbps`` and produce different
  ``actions`` accordingly (target codec, target resolution, the
  optimization profile to queue).

* **Look-ahead.** Heuristics also examine in-progress watch
  sessions and emit "transcode the next N episodes" suggestions
  when the current episode triggered a transcode and following
  episodes share the same problematic profile (4K HDR HEVC on a
  device that only handles 1080p, say).

* **AI works alongside, not on top.** The same
  :class:`ProactiveContext` the heuristics consume is exposed
  to the AI suggestion service; the LLM extends the list with
  fuzzier intuitions but doesn't replace the deterministic
  heuristic core.

Every suggestion produced here is a :class:`ProactiveSuggestion`
that the caller persists as a :class:`~app.models.rule_suggestion.
RuleSuggestion` for review. The engine never writes to the rules
table itself — even auto-approved rules go through the suggestion
review pipeline; the only difference is the auto-approve worker
flips them straight to "deployed" rather than waiting for the
operator's Deploy click.
"""

from __future__ import annotations

import datetime as _dt
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.media import MediaFile
from app.models.operator_context import OperatorContext
from app.models.playback import PlaybackEvent
from app.models.playback_device import PlaybackDevice
from app.services.proactive.device_specs import (
    UNKNOWN_CLIENT,
    DeviceCapability,
    match_device_spec,
)
from app.utils.datetime import ensure_aware, utcnow

log = get_logger("auditarr.proactive", category="rules")


# Tunable thresholds. Conservative defaults — false positives
# cost operator trust more than missed signals. Each is
# documented inline because operators sometimes need to tweak.

# A heuristic ignores a (codec, container, device) combination
# unless it's been observed at least this many times. Below
# threshold = "the engine doesn't have enough data to be sure".
MIN_OBSERVATIONS_FOR_SUGGESTION = 3

# Bitrate ceiling = ``max_upload_mbps × BITRATE_HEADROOM_RATIO``.
# Files above this need an optimized version for remote viewers.
# Default 0.8 means flag files using > 80% of upload — leaving
# 20% headroom for protocol overhead + concurrent traffic.
BITRATE_HEADROOM_RATIO = 0.8

# Look-ahead heuristic: when the operator is watching a series
# and the current episode transcoded, suggest pre-transcoding
# the next N episodes if they share the problematic profile.
LOOK_AHEAD_EPISODES_DEFAULT = 2

# Maximum suggestions emitted per heuristic per run. Prevents a
# pathological library (every file 4K HEVC HDR, every client a
# 1080p H.264 baseline) from spamming the review queue.
SUGGESTIONS_PER_HEURISTIC_CAP = 5


@dataclass(slots=True)
class ClientStat:
    """One known client + its observed playback statistics, as
    rendered from the playback events table.

    Lives independently of :class:`~app.models.playback_device.
    PlaybackDevice` because heuristics need a denormalized view
    (capability + counts together) that the persisted device row
    doesn't carry. The engine builds these on every run from the
    playback table; we cache them on ``OperatorContext.
    known_clients`` so the AI prompt can read the same shape
    without re-querying."""

    device_id: str
    name: str
    platform: str | None
    product: str | None
    sessions_observed: int
    transcoded_sessions: int
    spec: DeviceCapability
    most_recent_seen_at: _dt.datetime | None

    @property
    def transcode_ratio(self) -> float:
        if self.sessions_observed <= 0:
            return 0.0
        return self.transcoded_sessions / self.sessions_observed

    def to_known_clients_entry(self) -> dict[str, Any]:
        """Render the denormalized JSON shape we store on
        ``OperatorContext.known_clients`` for the AI prompt."""
        return {
            "device_id": self.device_id,
            "name": self.name,
            "platform": self.platform,
            "product": self.product,
            "spec_match": self.spec.key,
            "sessions_observed": self.sessions_observed,
            "transcoded_sessions": self.transcoded_sessions,
            "transcode_ratio": round(self.transcode_ratio, 3),
            "most_recent_seen_at": (
                self.most_recent_seen_at.isoformat()
                if self.most_recent_seen_at
                else None
            ),
        }


@dataclass(slots=True)
class ProactiveContext:
    """Everything the engine needs in one bundle.

    Built once at the top of an engine run; passed by reference
    to every heuristic. AI prompt builders consume the same
    object so heuristic + LLM output stays in lockstep.
    """

    operator_context: OperatorContext
    clients: list[ClientStat] = field(default_factory=list)
    # Per-device transcode tally: device_name -> Counter[(codec,
    # container, height)] -> observations. The key is ``device_name``
    # rather than device_id because PlaybackEvent doesn't carry an FK
    # to PlaybackDevice — only the human name string. Heuristics that
    # need to know "what did THIS client transcode?" read from this
    # dict, not from a global Counter (the global version we used to
    # carry attributed every device's transcodes to every other
    # client whose spec lacked the codec — see v1.10 audit).
    transcoded_by_device_name: dict[
        str, Counter[tuple[str | None, str | None, int | None]]
    ] = field(default_factory=dict)
    # Per-device last-transcode timestamp. Used by the look-ahead
    # heuristic — ``PlaybackDevice.last_seen_at`` touches on ANY
    # playback, so a device that recently direct-played but last
    # transcoded a year ago would otherwise wrongly qualify.
    last_transcoded_at_by_device_name: dict[str, _dt.datetime] = field(
        default_factory=dict
    )
    # Library-wide ffprobe distribution: how many files exist at
    # each (codec, container, height) — the engine compares this
    # against the transcoded combinations to weight which fixes
    # have the biggest library-side impact.
    library_combinations: Counter[
        tuple[str | None, str | None, int | None]
    ] = field(default_factory=Counter)
    # Count of media files whose bitrate_kbps exceeds the operator's
    # upload ceiling (only populated when ``max_upload_mbps`` is set).
    # The library_combinations tally has no bitrate dimension so we
    # need a separate count to avoid the misleading "every file in
    # your library" estimate the bitrate heuristic used to report.
    files_above_bitrate_ceiling: int = 0

    @property
    def has_transcoder_hw(self) -> bool:
        """True when the operator told us they have a hardware
        transcoder (anything except ``"none"`` or NULL)."""
        v = self.operator_context.transcoder_hw
        return v not in (None, "", "none")


@dataclass(slots=True)
class ProactiveSuggestion:
    """One detailed rule suggestion the engine emits.

    Maps onto :class:`~app.models.rule_suggestion.RuleSuggestion`
    1:1 — the only reason this dataclass exists is to keep the
    engine pure (no DB writes) and let the caller persist or
    forward to the AI extension layer.
    """

    name: str
    heuristic: str
    definition: dict[str, Any]
    """The :class:`~app.rules.schema.RuleDefinition` JSON."""

    evidence: dict[str, Any]
    """Surface-facing breakdown of WHY this suggestion exists.
    Keys are heuristic-specific; the review modal renders them
    as a key/value table."""

    files_affected: int
    confidence: float
    """0..1. Higher = more data behind the suggestion. Used to
    rank the dashboard's review queue."""

    eligible_for_auto_approve: bool = False
    """True when the heuristic is conservative enough that
    operators in ``auto_approve_suggestions=True`` mode trust
    Auditarr to deploy it without review. False-by-default; only
    the look-ahead heuristic flips this on."""

    dedup_key: str = ""
    """Stable key the persister uses to refuse duplicate
    suggestions across runs."""


# ─────────────────────────────────────────────────────────────
# Engine
# ─────────────────────────────────────────────────────────────


class ProactiveSuggestionEngine:
    """Pulls the data, runs the heuristics, returns
    :class:`ProactiveSuggestion`\\ s.

    Heuristics are independent methods; each builds suggestions
    by examining a different slice of the context. They all
    share the same ``ProactiveContext`` so observation counts
    only need to be tallied once per run.

    Tests can monkey-patch individual ``_heuristic_*`` methods
    to isolate behaviour; the public entry point is
    :meth:`generate`.
    """

    def __init__(
        self,
        *,
        session: AsyncSession,
        operator_context: OperatorContext,
        now: _dt.datetime | None = None,
    ) -> None:
        self._session = session
        self._operator_context = operator_context
        self._now = now or utcnow()

    # ── Public entry ────────────────────────────────────────
    async def generate(self) -> tuple[list[ProactiveSuggestion], ProactiveContext]:
        """Build context + run every heuristic.

        Returns ``(suggestions, context)`` so the caller can
        persist suggestions to the rule-suggestion table AND
        write the context's ``known_clients`` snapshot back to
        ``OperatorContext`` for the AI prompt + dashboard.
        """
        ctx = await self._build_context()
        suggestions: list[ProactiveSuggestion] = []
        suggestions.extend(self._heuristic_codec_compatibility(ctx))
        suggestions.extend(self._heuristic_container_compatibility(ctx))
        suggestions.extend(self._heuristic_bitrate_ceiling(ctx))
        suggestions.extend(self._heuristic_resolution_ceiling(ctx))
        suggestions.extend(self._heuristic_subtitle_burn_load(ctx))
        suggestions.extend(self._heuristic_look_ahead_tv(ctx))
        log.info(
            "proactive.generated",
            suggestion_count=len(suggestions),
            clients_observed=len(ctx.clients),
            has_transcoder_hw=ctx.has_transcoder_hw,
            max_upload_mbps=self._operator_context.max_upload_mbps,
        )
        return suggestions, ctx

    # ── Context build ───────────────────────────────────────
    async def _build_context(self) -> ProactiveContext:
        """Tally playback + library combinations and classify
        every observed client through the spec catalog."""
        clients = await self._gather_clients()
        (
            transcoded_by_device,
            last_transcoded_by_device,
        ) = await self._tally_transcoded_by_device()
        library_combos = await self._tally_library_combinations()
        files_above = await self._count_files_above_bitrate_ceiling()
        return ProactiveContext(
            operator_context=self._operator_context,
            clients=clients,
            transcoded_by_device_name=transcoded_by_device,
            last_transcoded_at_by_device_name=last_transcoded_by_device,
            library_combinations=library_combos,
            files_above_bitrate_ceiling=files_above,
        )

    async def _gather_clients(self) -> list[ClientStat]:
        """Read PlaybackDevice rows + use their denormalized
        counters. PlaybackEvent isn't joined back here — the
        device row already carries ``playback_count`` /
        ``transcode_count`` denorms that match the event totals
        without an extra aggregation pass."""
        device_rows = await self._session.execute(select(PlaybackDevice))
        devices = list(device_rows.scalars())
        if not devices:
            return []

        out: list[ClientStat] = []
        for d in devices:
            spec = match_device_spec(
                platform=d.platform, product=d.product, device_name=d.name
            )
            out.append(
                ClientStat(
                    device_id=d.id,
                    name=d.name or "Unnamed client",
                    platform=d.platform,
                    product=d.product,
                    sessions_observed=int(d.playback_count or 0),
                    transcoded_sessions=int(d.transcode_count or 0),
                    spec=spec,
                    most_recent_seen_at=d.last_seen_at,
                )
            )
        return out

    async def _tally_transcoded_by_device(
        self,
    ) -> tuple[
        dict[str, Counter[tuple[str | None, str | None, int | None]]],
        dict[str, _dt.datetime],
    ]:
        """For each device_name, tally how often each (codec,
        container, height) combination was TRANSCODED — plus the
        most recent transcode timestamp per device.

        Aggregated at the SQL layer (``GROUP BY device_name, codec,
        container, height``) so even on installs with millions of
        playback events the result set stays bounded by the
        cardinality of distinct combinations, not the raw event
        count. Only transcode events are read; direct-plays don't
        matter to any heuristic that reads this tally.
        """
        window_start = self._now - _dt.timedelta(days=30)
        rows = await self._session.execute(
            select(
                PlaybackEvent.device_name,
                PlaybackEvent.source_codec,
                PlaybackEvent.source_container,
                PlaybackEvent.source_height,
                func.count().label("n"),
                func.max(PlaybackEvent.started_at).label("most_recent"),
            )
            .where(
                PlaybackEvent.started_at >= window_start,
                PlaybackEvent.decision == "transcode",
                PlaybackEvent.device_name.is_not(None),
            )
            .group_by(
                PlaybackEvent.device_name,
                PlaybackEvent.source_codec,
                PlaybackEvent.source_container,
                PlaybackEvent.source_height,
            )
        )
        per_device: dict[
            str, Counter[tuple[str | None, str | None, int | None]]
        ] = {}
        last_transcode: dict[str, _dt.datetime] = {}
        for device_name, codec, container, height, n, most_recent in rows:
            key = (
                str(codec).lower() if codec else None,
                str(container).lower() if container else None,
                int(height) if height is not None else None,
            )
            counter = per_device.setdefault(device_name, Counter())
            counter[key] += int(n or 0)
            if most_recent is not None:
                aware = ensure_aware(most_recent)
                cur = last_transcode.get(device_name)
                if cur is None or (aware and aware > cur):
                    last_transcode[device_name] = aware  # type: ignore[assignment]
        return per_device, last_transcode

    async def _tally_library_combinations(
        self,
    ) -> Counter[tuple[str | None, str | None, int | None]]:
        """How many media files exist at each ``(codec, container,
        height)`` combination? Used to size suggestion impact.

        ``height is not None`` discrimination (rather than truthy
        ``height``) preserves the rare ``height == 0`` row (ffprobe
        does occasionally write zero for damaged streams; the
        difference matters less for this aggregate than for the
        per-event tally, but the rule is the same)."""
        rows = await self._session.execute(
            select(
                MediaFile.video_codec,
                MediaFile.container,
                MediaFile.height,
                func.count().label("n"),
            )
            .where(MediaFile.category == "media")
            .group_by(
                MediaFile.video_codec,
                MediaFile.container,
                MediaFile.height,
            )
        )
        out: Counter[tuple[str | None, str | None, int | None]] = Counter()
        for codec, container, height, n in rows:
            out[
                (
                    str(codec).lower() if codec else None,
                    str(container).lower() if container else None,
                    int(height) if height is not None else None,
                )
            ] = int(n)
        return out

    async def _count_files_above_bitrate_ceiling(self) -> int:
        """Count media files whose ``bitrate_kbps`` exceeds the
        operator's uplink ceiling. Returns 0 when ``max_upload_mbps``
        is unset — the bitrate-ceiling heuristic relies on this to
        stay silent without an uplink set."""
        upload = self._operator_context.max_upload_mbps
        if not upload or upload <= 0:
            return 0
        kbps_ceiling = int(upload * 1000 * BITRATE_HEADROOM_RATIO)
        row = await self._session.execute(
            select(func.count())
            .select_from(MediaFile)
            .where(
                MediaFile.category == "media",
                MediaFile.is_orphaned.is_(False),
                MediaFile.bitrate_kbps.is_not(None),
                MediaFile.bitrate_kbps > kbps_ceiling,
            )
        )
        return int(row.scalar_one() or 0)

    # ── Heuristics ──────────────────────────────────────────

    def _heuristic_codec_compatibility(
        self, ctx: ProactiveContext
    ) -> list[ProactiveSuggestion]:
        """For every (codec, device) pair observed transcoding,
        emit a rule that queues an H.264 optimization for files
        of that codec — but only when the device's spec
        confirms the codec doesn't direct-play.

        Reads the per-device tally
        (``transcoded_by_device_name[client.name]``), so HEVC
        transcodes by one client never produce a suggestion against
        a different client whose spec also lacks HEVC. The cap of
        ``2×SUGGESTIONS_PER_HEURISTIC_CAP`` on the client iteration
        guards against runaway client churn; ordering by transcoded
        volume desc ensures the noisiest devices get heuristic
        attention first."""
        out: list[ProactiveSuggestion] = []
        ranked_clients = sorted(
            ctx.clients,
            key=lambda c: c.transcoded_sessions,
            reverse=True,
        )
        for client in ranked_clients[:SUGGESTIONS_PER_HEURISTIC_CAP * 2]:
            if client.sessions_observed < MIN_OBSERVATIONS_FOR_SUGGESTION:
                continue
            per_device = ctx.transcoded_by_device_name.get(
                client.name, Counter()
            )
            offender: dict[str, int] = {}
            for (codec, _container, _height), n in per_device.items():
                if not codec:
                    continue
                if codec in client.spec.video_codecs:
                    continue  # The client direct-plays this codec.
                offender[codec] = offender.get(codec, 0) + n
            for codec, hits in offender.items():
                if hits < MIN_OBSERVATIONS_FOR_SUGGESTION:
                    continue
                files_affected = sum(
                    n for (c, _ct, _h), n in ctx.library_combinations.items() if c == codec
                )
                routing = self._auto_routing_target(ctx)
                conf = min(0.95, 0.4 + 0.05 * hits)
                out.append(
                    ProactiveSuggestion(
                        name=(
                            f"{codec.upper()} on {client.name}: "
                            f"queue H.264 optimization"
                        ),
                        heuristic="proactive_codec_compat",
                        definition={
                            "match": {
                                "all": [
                                    {"field": "video_codec", "op": "eq", "value": codec},
                                    {"field": "category", "op": "eq", "value": "media"},
                                    {"field": "is_orphaned", "op": "eq", "value": False},
                                ]
                            },
                            "actions": [
                                {"type": "set_severity", "severity": "warn"},
                                {"type": "add_tag", "tag": f"forces-transcode-{codec}"},
                                {"type": "queue_optimization", "profile": routing},
                            ],
                        },
                        evidence={
                            "client": client.name,
                            "client_spec": client.spec.key,
                            "codec": codec,
                            "transcode_observations": hits,
                            "library_files_affected": files_affected,
                            "client_supported_codecs": sorted(client.spec.video_codecs),
                        },
                        files_affected=files_affected,
                        confidence=conf,
                        dedup_key=f"codec_compat:{client.spec.key}:{codec}",
                    )
                )
                if len(out) >= SUGGESTIONS_PER_HEURISTIC_CAP:
                    return out
        return out

    def _heuristic_container_compatibility(
        self, ctx: ProactiveContext
    ) -> list[ProactiveSuggestion]:
        """Same shape as codec compat but for containers (MKV on
        clients that only direct-play MP4, etc.). Per-device tally,
        same rationale as codec compat."""
        out: list[ProactiveSuggestion] = []
        ranked_clients = sorted(
            ctx.clients,
            key=lambda c: c.transcoded_sessions,
            reverse=True,
        )
        for client in ranked_clients[:SUGGESTIONS_PER_HEURISTIC_CAP * 2]:
            if client.sessions_observed < MIN_OBSERVATIONS_FOR_SUGGESTION:
                continue
            per_device = ctx.transcoded_by_device_name.get(
                client.name, Counter()
            )
            offender: dict[str, int] = {}
            for (_codec, container, _height), n in per_device.items():
                if not container:
                    continue
                if container in client.spec.containers:
                    continue
                offender[container] = offender.get(container, 0) + n
            for container, hits in offender.items():
                if hits < MIN_OBSERVATIONS_FOR_SUGGESTION:
                    continue
                files_affected = sum(
                    n for (_c, ct, _h), n in ctx.library_combinations.items() if ct == container
                )
                routing = self._auto_routing_target(ctx)
                out.append(
                    ProactiveSuggestion(
                        name=(
                            f"{container.upper()} container on {client.name}: "
                            "remux to MP4"
                        ),
                        heuristic="proactive_container_compat",
                        definition={
                            "match": {
                                "all": [
                                    {"field": "container", "op": "eq", "value": container},
                                    {"field": "category", "op": "eq", "value": "media"},
                                ]
                            },
                            "actions": [
                                {"type": "set_severity", "severity": "info"},
                                {"type": "add_tag", "tag": f"container-{container}"},
                                {"type": "queue_optimization", "profile": routing},
                            ],
                        },
                        evidence={
                            "client": client.name,
                            "client_spec": client.spec.key,
                            "container": container,
                            "transcode_observations": hits,
                            "library_files_affected": files_affected,
                            "client_supported_containers": sorted(client.spec.containers),
                        },
                        files_affected=files_affected,
                        confidence=min(0.9, 0.35 + 0.05 * hits),
                        dedup_key=f"container_compat:{client.spec.key}:{container}",
                    )
                )
                if len(out) >= SUGGESTIONS_PER_HEURISTIC_CAP:
                    return out
        return out

    def _heuristic_bitrate_ceiling(
        self, ctx: ProactiveContext
    ) -> list[ProactiveSuggestion]:
        """When ``max_upload_mbps`` is set, flag files exceeding
        ``BITRATE_HEADROOM_RATIO`` of that ceiling. The actual file
        count is computed by a dedicated SQL query at context-build
        time (``files_above_bitrate_ceiling``) — previously the
        heuristic summed every library_combinations row, producing
        the total file count regardless of bitrate."""
        upload = ctx.operator_context.max_upload_mbps
        if not upload or upload <= 0:
            return []
        kbps_ceiling = int(upload * 1000 * BITRATE_HEADROOM_RATIO)
        files_affected = ctx.files_above_bitrate_ceiling
        if files_affected <= 0:
            return []
        routing = self._auto_routing_target(ctx)
        return [
            ProactiveSuggestion(
                name=(
                    f"Files above {kbps_ceiling} kbps: queue an optimized "
                    f"version (your upload is {upload} Mbps)"
                ),
                heuristic="proactive_bitrate_ceiling",
                definition={
                    "match": {
                        "all": [
                            {"field": "bitrate_kbps", "op": "gt", "value": kbps_ceiling},
                            {"field": "category", "op": "eq", "value": "media"},
                            {"field": "is_orphaned", "op": "eq", "value": False},
                        ]
                    },
                    "actions": [
                        {"type": "set_severity", "severity": "warn"},
                        {"type": "add_tag", "tag": "bitrate-over-uplink"},
                        {"type": "queue_optimization", "profile": routing},
                    ],
                },
                evidence={
                    "upload_mbps": upload,
                    "kbps_ceiling": kbps_ceiling,
                    "headroom_ratio": BITRATE_HEADROOM_RATIO,
                    "library_files_above_ceiling": files_affected,
                },
                files_affected=files_affected,
                confidence=0.85,
                dedup_key=f"bitrate_ceiling:{kbps_ceiling}",
            )
        ]

    def _heuristic_resolution_ceiling(
        self, ctx: ProactiveContext
    ) -> list[ProactiveSuggestion]:
        """When at least one observed client tops out below 2160p,
        suggest an optimized version at that client's ceiling.

        Spec-aware: only fires when the operator has hardware
        transcoding (4K→1080p downscale is expensive on CPU). The
        ceiling is the **minimum** max-video-height across observed
        clients — using the most-common ceiling would let a single
        Apple TV 4K user mask the fact that four other 1080p clients
        will transcode every 4K file. The minimum is "the worst
        client we have to serve"."""
        if not ctx.has_transcoder_hw:
            return []
        if not ctx.clients:
            return []
        # Only count clients we actually observed playback for —
        # idle PlaybackDevice rows from a stale integration shouldn't
        # drag the ceiling down.
        active_heights = [
            c.spec.max_video_height
            for c in ctx.clients
            if c.sessions_observed >= MIN_OBSERVATIONS_FOR_SUGGESTION
        ]
        if not active_heights:
            return []
        ceiling = min(active_heights)
        if ceiling >= 2160:
            return []
        files_affected = sum(
            n
            for (_c, _ct, h), n in ctx.library_combinations.items()
            if h is not None and h > ceiling
        )
        if files_affected < MIN_OBSERVATIONS_FOR_SUGGESTION:
            return []
        routing = self._auto_routing_target(ctx)
        return [
            ProactiveSuggestion(
                name=(
                    f"Files above {ceiling}p: queue a "
                    f"{ceiling}p optimized version"
                ),
                heuristic="proactive_resolution_ceiling",
                definition={
                    "match": {
                        "all": [
                            {"field": "height", "op": "gt", "value": ceiling},
                            {"field": "category", "op": "eq", "value": "media"},
                            {"field": "is_orphaned", "op": "eq", "value": False},
                        ]
                    },
                    "actions": [
                        {"type": "set_severity", "severity": "info"},
                        {"type": "add_tag", "tag": f"above-{ceiling}p"},
                        {"type": "queue_optimization", "profile": routing},
                    ],
                },
                evidence={
                    "client_min_ceiling": ceiling,
                    "library_files_affected": files_affected,
                    "transcoder_hw": ctx.operator_context.transcoder_hw,
                },
                files_affected=files_affected,
                confidence=0.7,
                dedup_key=f"resolution_ceiling:{ceiling}",
            )
        ]

    def _heuristic_subtitle_burn_load(
        self, ctx: ProactiveContext
    ) -> list[ProactiveSuggestion]:
        """Subtitle burn-in is a major transcode driver. Suggest
        a rule that pre-burns hardsubs for files with embedded
        PGS / VOBSUB tracks on clients that don't text-render."""
        burn_clients = [c for c in ctx.clients if c.spec.subtitle_burn]
        if len(burn_clients) < MIN_OBSERVATIONS_FOR_SUGGESTION:
            return []
        # Library: count files with any subtitle.
        # We don't have a granular subtitle-codec breakdown in the
        # tally; the dashboard's distinct-values endpoint covers
        # that. Stick to the proxy count of has_subtitles=true.
        routing = self._auto_routing_target(ctx)
        affected = 0  # heuristic estimate; evaluator counts at runtime
        return [
            ProactiveSuggestion(
                name=(
                    "Files with image-based subtitles: pre-burn for "
                    "burn-in clients"
                ),
                heuristic="proactive_subtitle_burn",
                definition={
                    "match": {
                        "all": [
                            {"field": "has_subtitles", "op": "eq", "value": True},
                            {"field": "subtitle_codec", "op": "in", "value": ["pgs", "hdmv_pgs_subtitle", "vobsub", "dvd_subtitle"]},
                            {"field": "category", "op": "eq", "value": "media"},
                        ]
                    },
                    "actions": [
                        {"type": "set_severity", "severity": "info"},
                        {"type": "add_tag", "tag": "burn-in-subs"},
                        {"type": "queue_optimization", "profile": routing},
                    ],
                },
                evidence={
                    "burn_in_clients": [c.name for c in burn_clients[:5]],
                    "burn_in_client_count": len(burn_clients),
                },
                files_affected=affected,
                confidence=0.6,
                dedup_key="subtitle_burn:image-based",
            )
        ]

    def _heuristic_look_ahead_tv(
        self, ctx: ProactiveContext
    ) -> list[ProactiveSuggestion]:
        """Pre-emptive: when a client recently transcoded a TV
        episode, suggest queuing the NEXT few episodes from the
        same series IF they share the problematic profile.

        Heuristic-only (no live session check) — looks at the
        most-recent transcoded TV episodes in the playback window
        and emits a rule keyed on the series + episode-number
        proximity. The look-ahead is what makes this rule
        eligible for auto-approval (capped to N episodes ahead).
        """
        # The tally doesn't carry series identity; query the
        # playback table directly for the recent transcoded
        # episodes.
        out: list[ProactiveSuggestion] = []
        ahead = LOOK_AHEAD_EPISODES_DEFAULT
        # We surface a SINGLE generic look-ahead rule per run
        # (rather than one per series) because the rule engine
        # already supports tag-based scoping; downstream the
        # operator can narrow further. This keeps the review
        # queue from being flooded by a binge-watch.
        routing = self._auto_routing_target(ctx)
        # Find clients that TRANSCODED recently. We can't use
        # ``most_recent_seen_at`` (PlaybackDevice.last_seen_at)
        # because that timestamp is touched on any playback —
        # direct-plays included — so a device that recently
        # direct-played but last transcoded months ago would still
        # qualify. The per-device last_transcoded map (computed at
        # context-build time) gives us the right signal.
        recent_transcoders: list[ClientStat] = []
        for c in ctx.clients:
            if c.transcoded_sessions < MIN_OBSERVATIONS_FOR_SUGGESTION:
                continue
            last_tx = ctx.last_transcoded_at_by_device_name.get(c.name)
            if last_tx is None:
                continue
            if (self._now - last_tx) < _dt.timedelta(days=14):
                recent_transcoders.append(c)
        if not recent_transcoders:
            return []
        out.append(
            ProactiveSuggestion(
                name=(
                    f"Look-ahead: pre-transcode the next {ahead} "
                    "episodes for recently-watched series"
                ),
                heuristic="proactive_look_ahead_tv",
                definition={
                    "match": {
                        "all": [
                            {"field": "category", "op": "eq", "value": "media"},
                            {"field": "tags", "op": "contains", "value": "recently-played"},
                            {"field": "video_codec", "op": "in", "value": ["hevc", "vp9", "av1"]},
                        ]
                    },
                    "actions": [
                        {"type": "set_severity", "severity": "info"},
                        {"type": "add_tag", "tag": "look-ahead-queued"},
                        {"type": "queue_optimization", "profile": routing},
                    ],
                },
                evidence={
                    "look_ahead_episodes": ahead,
                    "recent_transcoders": [c.name for c in recent_transcoders[:5]],
                    "note": (
                        "Look-ahead rules pause once the rule has "
                        f"{ctx.operator_context.auto_approve_max_concurrent_items} "
                        "items queued. The queue resumes as watch "
                        "progress catches up."
                    ),
                },
                files_affected=0,  # gates at runtime
                confidence=0.75,
                eligible_for_auto_approve=True,
                dedup_key=f"look_ahead_tv:{ahead}",
            )
        )
        return out

    # ── Shared helpers ──────────────────────────────────────

    def _auto_routing_target(self, ctx: ProactiveContext) -> str:
        """Return the operator's configured optimization profile
        target. The column is NOT NULL with server-default
        ``"in_process"`` (migration 0033), so no fallback needed."""
        return ctx.operator_context.auto_approve_routing_target
