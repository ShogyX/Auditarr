"""Operator-supplied + auto-derived deployment context.

The proactive rule-suggestion engine needs two kinds of information
that the codebase can't infer just by looking at the media library:

  * **Operator-supplied hard facts** — the Plex/Jellyfin server's
    transcoder hardware, the outbound bandwidth ceiling, the
    typical number of concurrent streams. These shape every
    suggestion the engine makes (a rule that queues HEVC
    transcodes is wasted on a CPU-only host; a high-bitrate
    flag is wasted on a 10 Gb fiber connection).

  * **Auto-derived client profile** — what devices play what
    media, and which combinations end up transcoded. The
    playback poller already collects every session's
    ``device_id`` / ``platform`` / ``product``. We fold that
    into a single ``known_clients`` JSON blob the engine reads
    so heuristics don't have to re-query the playback table on
    every run.

There is exactly ONE row in this table per Auditarr install
(``id = 'default'``). A singleton-by-convention beats a
proper one-row pattern (CHECK ``id = 'default'`` + DEFAULT
``'default'``) because operators occasionally clone the row
to experiment with alternate configs before applying — the
"there should only be one" rule lives in the service layer
(``OperatorContextRepository.get`` always reads the
``default`` row), not in the schema.

This model lives separately from :class:`~app.core.settings.Settings`
because Settings is loaded once at startup from env vars; the
operator-context is mutable from the UI, persists in Postgres,
and is read on every suggestion-engine tick.
"""

from __future__ import annotations

import datetime as _dt

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.storage.base import Base, TimestampMixin


# Singleton row id — the service layer always reads / writes this.
DEFAULT_OPERATOR_CONTEXT_ID = "default"


class OperatorContext(Base, TimestampMixin):
    """Per-install context for the proactive rule-suggestion engine.

    Singleton-by-convention: ``id`` is always ``"default"``. The
    repository's ``get_or_create`` upserts on that primary key so
    every read yields the same row.

    Columns are split into three logical groups (no DB-level
    constraint enforces the grouping; the order is just
    documentation):

      * **Server specs** — the hardware + network the operator
        is running. Used to weight every heuristic.
      * **Auto-approval policy** — how aggressive Auditarr is
        allowed to be when the proactive engine produces a
        suggestion.
      * **AI customization** — the operator's system prompt and
        optional extra context that the AI suggestion service
        feeds into the LLM alongside the structured library
        snapshot.

    The single ``known_clients`` JSON column carries the auto-
    derived client capability snapshot; we refresh it on every
    proactive tick rather than maintaining a side table because
    its shape is consumer-driven (the engine + the AI prompt
    both want the same denormalized list).
    """

    __tablename__ = "operator_context"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=DEFAULT_OPERATOR_CONTEXT_ID,
    )

    # ── Server specs (operator-supplied) ──────────────────────
    # All optional — the engine degrades to "best guess" when a
    # given field is missing. Operators who haven't completed
    # the spec form still get suggestions, just lower-confidence
    # ones with a banner asking them to fill in the gaps.

    # Outbound bandwidth ceiling, megabits per second. Used to
    # flag files whose bitrate exceeds X% of this number — those
    # will buffer for remote viewers. Null = "unknown, don't
    # weight bandwidth in suggestions".
    max_upload_mbps: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    # Hardware transcoder family. One of:
    #   "none"          — CPU only. Heuristics avoid suggesting
    #                     large HEVC re-encodes.
    #   "intel_quicksync" — Intel iGPU with QuickSync.
    #   "nvidia_nvenc"  — NVIDIA dGPU with NVENC.
    #   "amd_amf"       — AMD with AMF/VCE.
    #   "apple_vt"      — Apple Silicon / Mac with VideoToolbox.
    # NULL = unknown.
    transcoder_hw: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )

    # Free-text model identifier the operator pastes in (e.g.
    # "Arc A380", "RTX 3060", "N100"). Optional even when
    # transcoder_hw is set — the engine doesn't dispatch on it
    # today, but it's persisted so a future heuristic can
    # match against known per-model limits (e.g. "Arc A380
    # struggles with HDR HEVC tonemap"). Plain ``String(64)``
    # rather than an enum because operators name hardware in
    # idiosyncratic ways.
    transcoder_hw_model: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )

    # Average concurrent transcode sessions the operator
    # actually sees. Distinct from the count of CONFIGURED
    # users — what matters is how many devices are usually
    # demanding transcodes at once. Used to refuse to queue an
    # "optimize every 4K file" rule when the server can't keep
    # up with three simultaneous streams.
    concurrent_users_avg: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    # ── Auto-approval policy ──────────────────────────────────
    # When False (the default), every suggestion lands in the
    # review queue and the operator has to click Deploy. When
    # True, suggestions matching the criteria below skip the
    # review queue and become Rule rows directly. Per-rule
    # auto-approval is intended for the LOOK-AHEAD class of
    # suggestion (the TV-progression heuristic that pre-queues
    # the next episode's transcode); blanket auto-approval is
    # not recommended and the UI warns about it.
    auto_approve_suggestions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # Where queued optimizations from auto-approved rules go.
    # Must match one of ``app.optimization.profile_schema``'s
    # routing targets: "in_process" | "plex" | "tdarr" |
    # "jellyfin". Validated at the schema layer; we store it as
    # a free string so adding new routing targets doesn't
    # require a migration.
    auto_approve_routing_target: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="in_process",
        server_default="in_process",
    )

    # How many media files a single auto-approved rule can
    # affect at once. The proactive engine applies this as a
    # gate on the queue tick — once an auto-approved rule has
    # this many items in non-terminal optimization states, no
    # more get queued until something completes. Prevents a
    # single look-ahead rule from filling the Tdarr / ffmpeg
    # queue and starving everything else.
    auto_approve_max_concurrent_items: Mapped[int] = mapped_column(
        Integer, nullable=False, default=2, server_default="2"
    )

    # ── AI customization ──────────────────────────────────────
    # Operator-authored system prompt the AI suggestion service
    # APPENDS to the built-in safety prompt. The built-in prompt
    # is kept so the model still sees the schema + safety
    # constraints regardless of what the operator writes; the
    # operator-supplied fragment is appended at the end as
    # "operator-supplied guidance — apply where compatible with
    # the constraints above". This is defense-in-depth rather
    # than a hard guarantee — LLMs don't deterministically obey
    # instruction order; treat operator-set prompts as somewhere
    # between trusted-author and untrusted-input.
    #
    # Length is capped (API layer) so an operator can't paste
    # megabytes of prompt into every AI call.
    ai_system_prompt: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    # Optional operator-supplied context appended to the user
    # message after the engine's structured library snapshot.
    # Useful for niche guidance the engine can't infer (e.g.
    # "Keep all 4K HDR content untouched — I have a dedicated
    # 4K-capable Apple TV"). Text rather than JSON because the
    # LLM ingests it verbatim.
    ai_extra_context: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    # ── Auto-derived: client capability snapshot ──────────────
    # JSON list of ``{device_id, name, platform, product,
    # spec_match, sessions_observed, transcode_ratio}``.
    # Refreshed on every proactive-engine tick from the playback
    # table — the engine reads this instead of re-querying.
    # ``spec_match`` is the key into ``app.services.proactive.
    # device_specs.DEVICE_SPECS`` (or None when no spec matched).
    known_clients: Mapped[list[dict]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )

    # Timestamp of the last proactive engine run. Lets the
    # dashboard show "Last analyzed: 3 minutes ago" and keeps
    # the engine from churning on every page render.
    last_analyzed_at: Mapped[_dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
