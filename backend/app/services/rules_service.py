"""Rule service.

Wraps the pure :mod:`app.rules.evaluator` with persistence:
* loads rules from the DB, parses their definition documents,
* materializes :class:`EvaluationInput` from media file rows + tags,
* aggregates per-rule decisions into a final per-file outcome,
* writes the result back to ``media_files`` (severity + aggregated tags)
  and ``rule_evaluations`` (audit log).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.events.bus import EventBus
from app.models.media import MediaFile
from app.models.rule import Rule
from app.models.rule_evaluation import RuleEvaluation
from app.models.tag import MediaTag
from app.rules.evaluator import (
    EvaluationInput,
    EvaluationResult,
    evaluate,
)
from app.rules.schema import SEVERITY_LEVELS, RuleDefinition
from app.services.repositories import (
    MediaRepository,
    RuleEvaluationRepository,
    RuleRepository,
)
from app.services.repositories.media import MediaFilter
from app.utils.datetime import utcnow

log = get_logger("auditarr.rules.service", category="rules")


def _eval_input_from_row(row: Any, tags: list[str]) -> EvaluationInput:
    """Build :class:`EvaluationInput` from a raw SQLAlchemy ``Row``.

    Used by :meth:`RulesService.evaluate_library` so the per-file
    matching loop never touches an ORM instance — no identity map,
    no lazy-load, no risk of ``MissingGreenlet`` from a detached
    row mid-walk. Keep the field map in sync with
    :class:`EvaluationInput` and the column tuple in
    ``evaluate_library``.
    """
    return EvaluationInput(
        media_file_id=row.id,
        path=row.path,
        filename=row.filename,
        extension=row.extension,
        category=row.category,
        container=row.container,
        video_codec=row.video_codec,
        audio_codec=row.audio_codec,
        subtitle_codec=row.subtitle_codec,
        width=row.width,
        height=row.height,
        duration_seconds=row.duration_seconds,
        bitrate_kbps=row.bitrate_kbps,
        framerate=row.framerate,
        size_bytes=row.size_bytes or 0,
        has_subtitles=bool(row.has_subtitles),
        is_orphaned=bool(row.is_orphaned),
        subtitle_languages=list(row.subtitle_languages or []),
        audio_languages=list(row.audio_languages or []),
        tags=tags,
        probe_failed=bool(row.probe_failed),
        vt_status=row.vt_status,
        video_profile=row.video_profile,
        audio_profile=row.audio_profile,
        video_level=row.video_level,
        bit_depth=row.bit_depth,
        pix_fmt=row.pix_fmt,
        color_transfer=row.color_transfer,
        color_primaries=row.color_primaries,
        chroma_subsampling=row.chroma_subsampling,
        field_order=row.field_order,
        framerate_mode=row.framerate_mode,
        sample_aspect_ratio=row.sample_aspect_ratio,
        display_aspect_ratio=row.display_aspect_ratio,
        is_hdr10=row.is_hdr10,
        is_hlg=row.is_hlg,
        is_hdr10plus=row.is_hdr10plus,
        is_dovi=row.is_dovi,
        dovi_profile=row.dovi_profile,
        dovi_bl_compat_id=row.dovi_bl_compat_id,
        dovi_el_present=row.dovi_el_present,
        dovi_rpu_present=row.dovi_rpu_present,
        audio_channels=row.audio_channels,
        audio_channel_layout=row.audio_channel_layout,
        audio_sample_rate=row.audio_sample_rate,
        audio_count=row.audio_count,
        subtitle_count=row.subtitle_count,
        video_track_count=row.video_track_count,
        start_time_seconds=row.start_time_seconds,
        video_stream_duration_seconds=row.video_stream_duration_seconds,
        embedded_title=row.embedded_title,
        has_max_cll=row.has_max_cll,
        has_mastering_display=row.has_mastering_display,
        dovi_dm_version=row.dovi_dm_version,
        dovi_fel=row.dovi_fel,
        audio_is_atmos=row.audio_is_atmos,
        audio_bitrate_kbps=row.audio_bitrate_kbps,
        has_forced_subtitle=row.has_forced_subtitle,
        has_default_subtitle=row.has_default_subtitle,
        subtitle_encoding=row.subtitle_encoding,
        has_index=row.has_index,
        moov_at_end=row.moov_at_end,
        has_attached_pic_video=row.has_attached_pic_video,
        has_empty_stream=row.has_empty_stream,
        bit_depth_consistent=row.bit_depth_consistent,
        chroma_consistent=row.chroma_consistent,
        dar_consistent=row.dar_consistent,
        width_mod2=row.width_mod2,
        height_mod2=row.height_mod2,
        duration_consistent=row.duration_consistent,
        is_telecine_suspect=row.is_telecine_suspect,
        bitrate_mbps=row.bitrate_mbps,
    )


@dataclass(slots=True, frozen=True)
class _RuleSnapshot:
    """Plain-data view of a Rule row captured at ``load_enabled``
    time so the per-file evaluator and the service-level side-
    effect dispatcher can refer to the rule without touching the
    ORM-attached instance later. The detachment fault that
    motivated the raw-SQL eval persist path also breaks
    ``rule.name`` reads inside dispatch — snapshotting once keeps
    the dispatcher detachment-immune."""

    id: str
    name: str
    definition: RuleDefinition


@dataclass(slots=True)
class FileOutcome:
    """Aggregated result after running every enabled rule against one file."""

    media_file_id: str
    severity: str
    severity_rank: int
    add_tags: list[str]
    matched_rule_ids: list[str]


class RulesService:
    def __init__(
        self,
        *,
        session: AsyncSession,
        event_bus: EventBus | None = None,
        registry=None,
    ) -> None:
        self._session = session
        self._bus = event_bus
        # Registry is optional — when not provided, ``notify`` actions
        # still get recorded in ``rule_evaluations.actions_summary`` but
        # don't dispatch to channels. This keeps unit tests and dry-run
        # paths working without forcing them to build a registry.
        self._registry = registry
        self._rules = RuleRepository(session)
        self._evals = RuleEvaluationRepository(session)
        self._media = MediaRepository(session)

    # ── Loaders ──────────────────────────────────────────────────
    async def load_enabled(self) -> list[tuple[Rule, RuleDefinition]]:
        """Fetch + parse every enabled rule. Rules whose definitions fail
        validation are skipped (with a warning) so a single bad rule can't
        take down evaluation.

        v1.11 — ``client_scope`` is no longer a gating filter. The
        previous behaviour silently dropped rules whose scope didn't
        match the ``rules_client_target`` setting, which left the
        operator with no way to tell why "Evaluate all" reported
        zero matches for those rules (their ``last_evaluated_at``
        was still bumped by :meth:`evaluate_library`, hiding the
        skip). Every enabled rule now actually runs; ``client_scope``
        remains as a UI-presentation field (badge on the rule card).
        Operators who want to suppress a scoped rule can disable it
        explicitly.
        """
        rules = await self._rules.list_all(enabled_only=True)
        out: list[tuple[Rule, RuleDefinition]] = []
        for rule in rules:
            try:
                out.append((rule, RuleDefinition.model_validate(rule.definition)))
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "rules.skip_invalid",
                    rule_id=rule.id,
                    name=rule.name,
                    error=str(exc),
                )
        return out

    # ── Input materialization ────────────────────────────────────
    async def build_input(self, media_file: MediaFile) -> EvaluationInput:
        """Look up the file's tags and bundle the row into an EvaluationInput."""
        tag_rows = await self._session.execute(
            select(MediaTag.name).where(MediaTag.media_file_id == media_file.id)
        )
        tags = [r[0] for r in tag_rows]
        return EvaluationInput(
            media_file_id=media_file.id,
            path=media_file.path,
            filename=media_file.filename,
            extension=media_file.extension,
            category=media_file.category,
            container=media_file.container,
            video_codec=media_file.video_codec,
            audio_codec=media_file.audio_codec,
            subtitle_codec=media_file.subtitle_codec,
            width=media_file.width,
            height=media_file.height,
            duration_seconds=media_file.duration_seconds,
            bitrate_kbps=media_file.bitrate_kbps,
            framerate=media_file.framerate,
            size_bytes=media_file.size_bytes or 0,
            has_subtitles=bool(media_file.has_subtitles),
            is_orphaned=bool(media_file.is_orphaned),
            subtitle_languages=list(media_file.subtitle_languages or []),
            audio_languages=list(media_file.audio_languages or []),
            tags=tags,
            # Stage 06 (v1.7) — rule engine extensions. ``probe_failed``
            # is a non-nullable bool; ``vt_status`` is the nullable
            # VT result column (NULL means "never looked up", which
            # is distinct from the literal ``not_found``).
            probe_failed=bool(media_file.probe_failed),
            vt_status=media_file.vt_status,
            # v1.10 sweep — extra ffprobe-derived fields the
            # rule catalog references. All nullable on the row;
            # the evaluator handles None values per-condition.
            video_profile=media_file.video_profile,
            audio_profile=media_file.audio_profile,
            video_level=media_file.video_level,
            bit_depth=media_file.bit_depth,
            pix_fmt=media_file.pix_fmt,
            color_transfer=media_file.color_transfer,
            color_primaries=media_file.color_primaries,
            chroma_subsampling=media_file.chroma_subsampling,
            field_order=media_file.field_order,
            framerate_mode=media_file.framerate_mode,
            sample_aspect_ratio=media_file.sample_aspect_ratio,
            display_aspect_ratio=media_file.display_aspect_ratio,
            is_hdr10=media_file.is_hdr10,
            is_hlg=media_file.is_hlg,
            is_hdr10plus=media_file.is_hdr10plus,
            is_dovi=media_file.is_dovi,
            dovi_profile=media_file.dovi_profile,
            dovi_bl_compat_id=media_file.dovi_bl_compat_id,
            dovi_el_present=media_file.dovi_el_present,
            dovi_rpu_present=media_file.dovi_rpu_present,
            audio_channels=media_file.audio_channels,
            audio_channel_layout=media_file.audio_channel_layout,
            audio_sample_rate=media_file.audio_sample_rate,
            audio_count=media_file.audio_count,
            subtitle_count=media_file.subtitle_count,
            video_track_count=media_file.video_track_count,
            # v1.10 sweep migration 0040
            start_time_seconds=media_file.start_time_seconds,
            video_stream_duration_seconds=media_file.video_stream_duration_seconds,
            embedded_title=media_file.embedded_title,
            has_max_cll=media_file.has_max_cll,
            has_mastering_display=media_file.has_mastering_display,
            dovi_dm_version=media_file.dovi_dm_version,
            dovi_fel=media_file.dovi_fel,
            audio_is_atmos=media_file.audio_is_atmos,
            audio_bitrate_kbps=media_file.audio_bitrate_kbps,
            has_forced_subtitle=media_file.has_forced_subtitle,
            has_default_subtitle=media_file.has_default_subtitle,
            subtitle_encoding=media_file.subtitle_encoding,
            has_index=media_file.has_index,
            moov_at_end=media_file.moov_at_end,
            has_attached_pic_video=media_file.has_attached_pic_video,
            has_empty_stream=media_file.has_empty_stream,
            bit_depth_consistent=media_file.bit_depth_consistent,
            chroma_consistent=media_file.chroma_consistent,
            dar_consistent=media_file.dar_consistent,
            width_mod2=media_file.width_mod2,
            height_mod2=media_file.height_mod2,
            duration_consistent=media_file.duration_consistent,
            is_telecine_suspect=media_file.is_telecine_suspect,
            bitrate_mbps=media_file.bitrate_mbps,
        )

    # ── Per-file evaluation ──────────────────────────────────────
    async def evaluate_file(
        self,
        media_file: MediaFile,
        rules: Sequence[tuple[Rule, RuleDefinition]] | None = None,
        *,
        persist: bool = True,
    ) -> FileOutcome:
        """Evaluate every enabled rule against one file.

        When ``persist`` is True (the default), this also:
        * upserts a RuleEvaluation row per matched (file, rule),
        * deletes evaluation rows for previously-matched rules that no
          longer match,
        * writes the aggregated severity to ``media_files``,
        * adds any rule-generated tags to ``media_tags``.
        """
        if rules is None:
            rules = await self.load_enabled()

        # v1.11 — capture the id BEFORE any attribute access. Reading
        # ``InstanceState.identity`` bypasses the lazy-load (which
        # fails under async asyncpg with ``MissingGreenlet`` when the
        # row's session binding has been lost — see below).
        from sqlalchemy import inspect as _sa_inspect

        _identity = _sa_inspect(media_file).identity
        media_file_id = _identity[0] if _identity else None
        if media_file_id is None:
            # Pending (not-yet-flushed) instance — tests exercise this
            # path by handing in a freshly-constructed row. The
            # attribute is safe because nothing has detached it.
            media_file_id = media_file.id

        # v1.11 — under a large evaluate-all walk the MediaFile
        # instances returned by the earlier ``_media.list`` page query
        # lose their session binding by the time we reach this loop
        # (an early transaction-state failure detaches every object
        # bound to the connection). The first attribute access on a
        # detached row triggers SQLAlchemy's sync lazy-load, which
        # under the async asyncpg dialect fails with
        # ``MissingGreenlet`` — every subsequent file in the loop
        # then 500s in turn and the operator sees evaluate-all return
        # a partial answer or a 500. Re-fetching the row by PK here
        # restores a session-bound, fully-populated instance for the
        # rest of this function so attribute reads (in
        # :meth:`build_input`, the persist branch, etc.) work
        # normally. The extra query is cheap relative to the rule
        # evaluation it gates and only fires on the targeted-eval +
        # evaluate-all paths.
        from sqlalchemy import inspect as _sa_inspect2

        if not _sa_inspect2(media_file).persistent:
            refetched = await self._session.get(MediaFile, media_file_id)
            if refetched is None:
                # Row was deleted out from under us — skip cleanly.
                return FileOutcome(
                    media_file_id=media_file_id,
                    severity="ok",
                    severity_rank=SEVERITY_LEVELS["ok"],
                    add_tags=[],
                    matched_rule_ids=[],
                )
            media_file = refetched
        eval_input = await self.build_input(media_file)
        aggregate = EvaluationResult(
            matched=False, severity="ok", severity_rank=SEVERITY_LEVELS["ok"]
        )
        matched_rule_ids: list[str] = []
        now = utcnow()

        for rule, definition in rules:
            result = evaluate(definition, eval_input)
            if not result.matched:
                continue
            matched_rule_ids.append(rule.id)
            result.merge_into(aggregate)

            if persist:
                await self._evals.upsert(
                    RuleEvaluation(
                        media_file_id=media_file.id,
                        rule_id=rule.id,
                        severity=result.severity or "ok",
                        severity_rank=result.severity_rank,
                        actions_summary={
                            "add_tags": result.add_tags,
                            "queue_optimizations": result.queue_optimizations,
                            "notifications": result.notifications,
                        },
                        evaluated_at=now,
                    )
                )
                # Feed the Stage 7 optimization queue. We do this per-rule
                # so each item knows which rule queued it (audit trail) and
                # so the (file, profile) unique constraint can dedupe
                # across multiple rules that happen to queue the same
                # profile.
                #
                # Stage 07 (v1.7): when a profile has a non-empty
                # ``tag_scope``, the file must carry EVERY listed
                # tag to be eligible (plan §398). Files that
                # don't satisfy the scope are not queued; the
                # rule still records its match (severity/tags)
                # but the queue action is a no-op for that file.
                # This is a soft reject — the rules pipeline
                # doesn't crash, and the operator sees the skip
                # in the structured log.
                if result.queue_optimizations:
                    from app.models.optimization_profile import (
                        OptimizationProfile,
                    )
                    from app.optimization.profile_schema import (
                        ProfileDefinition,
                    )
                    from app.services.repositories import OptimizationRepository

                    opt_repo = OptimizationRepository(self._session)
                    # File's current tag set — read once per rule
                    # rather than once per profile.
                    file_tag_set = set(eval_input.tags)
                    for profile_name in result.queue_optimizations:
                        # Stage 07 tag_scope gate. We look up the
                        # profile to read its schema; if the
                        # profile doesn't exist, fall through to
                        # the legacy upsert (the worker will fail
                        # the item cleanly with "profile not
                        # found", which preserves the pre-Stage-07
                        # behaviour).
                        profile_row_q = await self._session.execute(
                            select(OptimizationProfile).where(
                                OptimizationProfile.name == profile_name
                            )
                        )
                        profile_row = profile_row_q.scalar_one_or_none()
                        if profile_row is not None:
                            try:
                                pdef = ProfileDefinition.model_validate(
                                    profile_row.settings
                                )
                            except Exception:  # noqa: BLE001
                                pdef = None
                            if pdef is not None and pdef.tag_scope:
                                missing = [
                                    t for t in pdef.tag_scope
                                    if t not in file_tag_set
                                ]
                                if missing:
                                    log.info(
                                        "rules.queue_skipped_tag_scope",
                                        rule_id=rule.id,
                                        profile=profile_name,
                                        media_file_id=media_file.id,
                                        missing_tags=missing,
                                    )
                                    continue
                        await opt_repo.upsert_queued(
                            media_file_id=media_file.id,
                            profile=profile_name,
                            rule_id=rule.id,
                            queued_at=now,
                        )

                # Fan ``notify`` actions out to notification channels.
                # We dispatch one-per-rule so the audit log can attribute
                # each delivery to the rule that triggered it.
                #
                # Stage 06 (v1.7):
                #   * If the Notify action carries a ``throttle``
                #     config, gate the dispatch through
                #     ``_throttle_gate`` which atomically increments
                #     the per-(rule, window) counter and decides
                #     send-vs-suppress. Suppressed sends emit
                #     ``rule.throttled`` and write ONE summary
                #     audit-log entry per (rule, window) per the
                #     addendum A.2 §125 contract.
                #   * When the SAME rule's actions include both a
                #     ``delete`` and a ``notify``, the dispatcher's
                #     context gets ``auto_delete: True`` so the
                #     email template can render "No action required
                #     — the file is being deleted" (plan §359).
                if result.notifications and self._registry is not None:
                    from app.notifications.dispatcher import NotificationDispatcher

                    dispatcher = NotificationDispatcher(
                        session=self._session,
                        registry=self._registry,
                        event_bus=self._bus,
                    )
                    # Stage 06: rule-level auto_delete signal —
                    # any Delete action on the same rule.
                    auto_delete = any(
                        getattr(a, "type", None) == "delete"
                        for a in definition.actions
                    )
                    for notif in result.notifications:
                        # Stage 06 — apply throttle gate.
                        throttle = notif.get("throttle")
                        if throttle is not None:
                            allow = await self._throttle_gate(
                                rule_id=rule.id,
                                rule_name=rule.name,
                                window_seconds=int(throttle["window_seconds"]),
                                max_per_window=int(throttle["max_per_window"]),
                                now=now,
                            )
                            if not allow:
                                # Suppressed by throttle — skip dispatch.
                                continue
                        try:
                            await dispatcher.dispatch(
                                severity=result.severity or aggregate.severity or "info",
                                rule_id=rule.id,
                                rule_name=rule.name,
                                media_file_id=media_file.id,
                                context={
                                    "path": media_file.path,
                                    "filename": media_file.filename,
                                    # The library_name lookup would be one
                                    # extra query per file; skip for now
                                    # and let templates fall back to "".
                                    "channel": notif.get("channel"),
                                    # Stage 06: signals the email
                                    # template to render the "auto-
                                    # deleting; no action required"
                                    # badge when this rule also
                                    # deletes the file.
                                    "auto_delete": auto_delete,
                                },
                                message_override=notif.get("message"),
                            )
                        except Exception as exc:  # noqa: BLE001
                            log.warning(
                                "rules.notify_dispatch_failed",
                                rule_id=rule.id,
                                error=str(exc),
                            )

        if persist:
            # Drop stale evaluation rows for rules that no longer
            # match — but only for rules included in *this* pass.
            # When the caller hands us a subset (e.g. ``evaluate_rule``
            # firing one rule against every file), the rows for rules
            # that weren't evaluated must be left untouched; otherwise
            # a single-rule re-run would wipe every other rule's
            # history on those files.
            evaluated_rule_ids = [rule.id for rule, _ in rules]
            if evaluated_rule_ids:
                matched_set = set(matched_rule_ids)
                stale = await self._session.execute(
                    select(RuleEvaluation).where(
                        RuleEvaluation.media_file_id == media_file.id,
                        RuleEvaluation.rule_id.in_(evaluated_rule_ids),
                    )
                )
                for row in stale.scalars().all():
                    if row.rule_id not in matched_set:
                        await self._session.delete(row)

            # Apply severity + tags to the media row.
            #
            # Stage 22 (audit fix) — when this pass evaluated a SUBSET
            # of rules (e.g. ``evaluate_rule`` firing one rule against
            # every file), the aggregate only carries that subset's
            # severity contribution. Naïvely writing it would clobber
            # severity contributed by OTHER still-matching rules,
            # silently demoting them to "ok". We compute the file's
            # true severity from the union of (this pass's matches)
            # plus the surviving RuleEvaluation rows for rules NOT in
            # this pass.
            file_severity = aggregate.severity or "ok"
            file_severity_rank = aggregate.severity_rank
            # v1.11 fix — JOIN on ``Rule.enabled`` so evaluations from
            # rules the operator has disabled don't keep contributing
            # severity. Pre-fix: disabling a rule left its
            # ``rule_evaluations`` rows in place; the next per-file
            # severity recompute pulled them in here and the file
            # stayed at the disabled rule's severity. Joining on
            # ``rules.enabled`` is the right shape semantically — the
            # eval row is still useful for audit / "last match"
            # display, but it shouldn't drive the active severity.
            other_evals = await self._session.execute(
                select(RuleEvaluation)
                .join(Rule, Rule.id == RuleEvaluation.rule_id)
                .where(
                    RuleEvaluation.media_file_id == media_file.id,
                    ~RuleEvaluation.rule_id.in_(evaluated_rule_ids),
                    Rule.enabled.is_(True),
                )
            )
            for other in other_evals.scalars().all():
                rank = SEVERITY_LEVELS.get(other.severity or "ok", 0)
                if rank > file_severity_rank:
                    file_severity = other.severity or "ok"
                    file_severity_rank = rank
            media_file.severity = file_severity
            media_file.severity_rank = file_severity_rank

            for tag in aggregate.add_tags:
                await self._upsert_tag(media_file.id, tag)

            # Stage 05 (v1.7) — "delete means delete" (Section A.0).
            # The pre-Stage-05 quarantine branch is gone; every
            # ``Delete`` action surfaced in ``aggregate.delete_paths``
            # is applied unconditionally. ``aggregate.delete_reasons``
            # carries the operator-supplied reason (or a synthesized
            # one if none was provided). The audit-log entry picks
            # ``reasons[0]`` because one file produces one delete
            # entry regardless of how many rules matched (the row
            # disappears either way).
            if aggregate.delete_paths:
                reason = (
                    aggregate.delete_reasons[0]
                    if aggregate.delete_reasons
                    else "Deleted by rule"
                )
                await self._hard_delete_media(media_file, reason=reason)

            # v1.9 Stage 4.6 — VT lookup as a rule action.
            # When any matching rule's ``vt_lookup`` action fires,
            # the aggregate carries the flag; we enqueue the file
            # for the VT plugin's worker. The enqueue is idempotent
            # on ``media_file_id`` (the vt_queue table has a unique
            # constraint), so multiple rules matching on the same
            # file still result in one queue row. Same write
            # target as the scanner's auto-enqueue path — the VT
            # worker treats them identically once queued.
            #
            # The local import mirrors the scanner's pattern: keeps
            # the rules layer free of a hard dependency on the VT
            # plugin (the plugin can be absent from installs that
            # don't carry it).
            if aggregate.vt_lookup_requested:
                try:
                    from plugins.virustotal.backend import (
                        enqueue_for_vt_lookup,
                    )

                    await enqueue_for_vt_lookup(
                        self._session, media_file_id=media_file_id
                    )
                except ImportError:
                    # VT plugin not present — operator authored a
                    # rule with a vt_lookup action on an install
                    # without the plugin. Log + continue rather
                    # than failing the whole rule evaluation.
                    log.warning(
                        "rule.vt_lookup_action_plugin_missing",
                        media_file_id=media_file_id,
                    )

            # v1.9 Stage 5.1 — search_upstream rule action. The
            # aggregate carries a list of {target, integration_id}
            # dicts (one per matched ``search_upstream`` action).
            # Dedupe by (integration_id, media_file_id) so
            # multiple rules requesting the same search on the
            # same file fire it once. The actual upstream call
            # happens inline — same shape as the existing inline
            # actions (delete, vt_lookup). Audit + WS events emit
            # per (integration_id, file, status).
            if aggregate.search_upstream_requests:
                await self._trigger_upstream_searches(
                    media_file, aggregate.search_upstream_requests
                )

            await self._session.flush()

        return FileOutcome(
            media_file_id=media_file_id,
            severity=aggregate.severity or "ok",
            severity_rank=aggregate.severity_rank,
            add_tags=list(aggregate.add_tags),
            matched_rule_ids=matched_rule_ids,
        )

    async def _dispatch_rule_side_effects(
        self,
        *,
        file_id: str,
        matched: list[tuple[str, EvaluationResult]],
        rule_snapshots: dict[str, _RuleSnapshot],
        now,
    ) -> None:
        """Fire rule side-effects for a file matched by the
        raw-SQL fast path.

        Handles every rule action that needs service-level
        orchestration: ``queue_optimizations`` (with tag_scope
        gating), ``notifications`` (with throttle), ``delete``
        (hard delete + audit), ``vt_lookup`` (idempotent enqueue),
        ``search_upstream`` (per-integration deduped trigger).

        Called from :meth:`evaluate_library` after the per-page
        raw-SQL persist completes. The method never raises into
        its caller — every per-action failure is logged and
        swallowed so one bad rule (e.g. a notification dispatch
        failure) doesn't sink the evaluate-library pass.
        """
        # Refetch a session-bound MediaFile for the file. It can
        # have been detached / evicted between the per-page query
        # and now; ``session.get`` returns a fresh, attached row.
        # ``None`` means the row was deleted out from under us,
        # which is a clean skip.
        try:
            media_file = await self._session.get(MediaFile, file_id)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "rules.side_effects.fetch_failed",
                media_file_id=file_id,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return
        if media_file is None:
            return

        # Merge per-rule results into the aggregate so the
        # delete / search_upstream / vt_lookup branches (which
        # only read the aggregate, not per-rule state) decide
        # uniformly.
        aggregate = EvaluationResult(
            matched=False, severity="ok", severity_rank=SEVERITY_LEVELS["ok"]
        )
        for _rid, result in matched:
            result.merge_into(aggregate)

        # Per-rule actions: queue_optimizations + notifications.
        # ``queue_optimizations`` carries a tag_scope gate (Stage
        # 07 plan §398); ``notifications`` carries an optional
        # per-window throttle. Both behave exactly as
        # :meth:`evaluate_file` does, but driven off the raw-SQL
        # path's matched list.
        for rid, result in matched:
            snap = rule_snapshots.get(rid)
            if snap is None:
                continue

            if result.queue_optimizations:
                from app.models.optimization_profile import (
                    OptimizationProfile,
                )
                from app.optimization.profile_schema import (
                    ProfileDefinition,
                )
                from app.services.repositories import (
                    OptimizationRepository,
                )

                opt_repo = OptimizationRepository(self._session)
                # File's current tag set (read once per rule —
                # snap.definition is already plain data).
                file_tag_set: set[str] = set()
                try:
                    tag_rows = await self._session.execute(
                        select(MediaTag.name).where(
                            MediaTag.media_file_id == media_file.id
                        )
                    )
                    file_tag_set = {n for (n,) in tag_rows.all()}
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "rules.side_effects.tag_lookup_failed",
                        rule_id=rid,
                        media_file_id=media_file.id,
                        error=str(exc),
                    )
                for profile_name in result.queue_optimizations:
                    try:
                        profile_row_q = await self._session.execute(
                            select(OptimizationProfile).where(
                                OptimizationProfile.name == profile_name
                            )
                        )
                        profile_row = profile_row_q.scalar_one_or_none()
                        if profile_row is not None:
                            try:
                                pdef = ProfileDefinition.model_validate(
                                    profile_row.settings
                                )
                            except Exception:  # noqa: BLE001
                                pdef = None
                            if pdef is not None and pdef.tag_scope:
                                missing = [
                                    t for t in pdef.tag_scope
                                    if t not in file_tag_set
                                ]
                                if missing:
                                    log.info(
                                        "rules.queue_skipped_tag_scope",
                                        rule_id=rid,
                                        profile=profile_name,
                                        media_file_id=media_file.id,
                                        missing_tags=missing,
                                    )
                                    continue
                        await opt_repo.upsert_queued(
                            media_file_id=media_file.id,
                            profile=profile_name,
                            rule_id=rid,
                            queued_at=now,
                        )
                    except Exception as exc:  # noqa: BLE001
                        log.warning(
                            "rules.queue_optimization_failed",
                            rule_id=rid,
                            profile=profile_name,
                            media_file_id=media_file.id,
                            error=str(exc),
                            error_type=type(exc).__name__,
                        )

            if result.notifications and self._registry is not None:
                from app.notifications.dispatcher import (
                    NotificationDispatcher,
                )

                dispatcher = NotificationDispatcher(
                    session=self._session,
                    registry=self._registry,
                    event_bus=self._bus,
                )
                # Stage 06 — rule-level auto_delete signal: any
                # Delete action on the same rule.
                auto_delete = any(
                    getattr(a, "type", None) == "delete"
                    for a in snap.definition.actions
                )
                for notif in result.notifications:
                    throttle = notif.get("throttle")
                    if throttle is not None:
                        try:
                            allow = await self._throttle_gate(
                                rule_id=rid,
                                rule_name=snap.name,
                                window_seconds=int(throttle["window_seconds"]),
                                max_per_window=int(throttle["max_per_window"]),
                                now=now,
                            )
                        except Exception as exc:  # noqa: BLE001
                            log.warning(
                                "rules.throttle_gate_failed",
                                rule_id=rid,
                                error=str(exc),
                            )
                            allow = True  # fail open on gate error
                        if not allow:
                            continue
                    try:
                        await dispatcher.dispatch(
                            severity=(
                                result.severity
                                or aggregate.severity
                                or "info"
                            ),
                            rule_id=rid,
                            rule_name=snap.name,
                            media_file_id=media_file.id,
                            context={
                                "path": media_file.path,
                                "filename": media_file.filename,
                                "channel": notif.get("channel"),
                                "auto_delete": auto_delete,
                            },
                            message_override=notif.get("message"),
                        )
                    except Exception as exc:  # noqa: BLE001
                        log.warning(
                            "rules.notify_dispatch_failed",
                            rule_id=rid,
                            error=str(exc),
                        )

        # Aggregate-level actions: delete, vt_lookup,
        # search_upstream. These don't carry per-rule state
        # beyond the merged aggregate. Order matters — VT
        # enqueue and search both touch the file row that
        # ``_hard_delete_media`` would remove, so delete runs
        # last (matches :meth:`evaluate_file`'s ordering for
        # the same reason).
        if aggregate.vt_lookup_requested:
            try:
                from plugins.virustotal.backend import (
                    enqueue_for_vt_lookup,
                )

                await enqueue_for_vt_lookup(
                    self._session, media_file_id=media_file.id
                )
            except ImportError:
                # VT plugin absent — operator authored a rule
                # with a vt_lookup action on an install without
                # the plugin. Log + continue rather than failing
                # the whole side-effect dispatch.
                log.warning(
                    "rule.vt_lookup_action_plugin_missing",
                    media_file_id=media_file.id,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "rules.vt_enqueue_failed",
                    media_file_id=media_file.id,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )

        if aggregate.search_upstream_requests:
            try:
                await self._trigger_upstream_searches(
                    media_file, aggregate.search_upstream_requests
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "rules.search_upstream_failed",
                    media_file_id=media_file.id,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )

        if aggregate.delete_paths:
            reason = (
                aggregate.delete_reasons[0]
                if aggregate.delete_reasons
                else "Deleted by rule"
            )
            try:
                await self._hard_delete_media(media_file, reason=reason)
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "rules.delete_failed",
                    media_file_id=media_file.id,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )

    async def _throttle_gate(
        self,
        *,
        rule_id: str,
        rule_name: str,
        window_seconds: int,
        max_per_window: int,
        now,
    ) -> bool:
        """Stage 06 (v1.7) — notification throttle gate.

        Per plan §358, throttle survives restart via a DB-backed
        counter (``rule_notification_windows``). One row per
        ``(rule_id, window_start)`` pair.

        Returns ``True`` if the dispatcher should proceed (counter
        was below ``max_per_window`` and has been incremented);
        ``False`` if the dispatch is suppressed.

        On suppression:
          1. Emits a ``rule.throttled`` bus event so the dashboard
             can surface "X notifications suppressed by throttle"
             (addendum A.1 §113).
          2. Writes ONE summary audit-log entry per (rule_id,
             window_start) — addendum A.2 §125 explicitly: "every
             throttle-suppressed notification → one summary entry
             per window per rule (not per suppressed event)". The
             once-per-window guard is the
             ``suppressed_audit_logged`` flag on the row.

        Concurrent calls inside the same evaluation pass are not a
        concern (rules service runs single-threaded per session);
        the once-per-window contract still holds because the row's
        boolean flag is the source of truth and SQLite's row-level
        write lock serialises the UPDATE.
        """
        from datetime import datetime, timedelta

        from app.models.rule_notification_window import (
            RuleNotificationWindow,
        )
        from app.services.audit_service import AuditService

        # Floor ``now`` to the window-seconds boundary so all matches
        # in the same window land on the same row. Using integer
        # seconds since epoch keeps the math obvious and
        # tz-correct (utcnow returns aware datetimes).
        epoch = int(now.timestamp())
        bucket = epoch - (epoch % window_seconds)
        window_start = datetime.fromtimestamp(
            bucket, tz=now.tzinfo
        )
        window_end = window_start + timedelta(seconds=window_seconds)

        # Look up the existing row (if any) for this (rule, window).
        # ``with_for_update`` serializes concurrent throttle checks
        # for the same window across processes — without this, two
        # API workers both reading ``count == max_per_window - 1``
        # would each take the "deliver, then transition to max"
        # branch and BOTH write an audit row + send a notification.
        existing_q = await self._session.execute(
            select(RuleNotificationWindow)
            .where(
                RuleNotificationWindow.rule_id == rule_id,
                RuleNotificationWindow.window_start == window_start,
            )
            .with_for_update()
        )
        row = existing_q.scalar_one_or_none()
        if row is None:
            # First match in this window — create the row at
            # count=1 (we're about to deliver) and allow.
            row = RuleNotificationWindow(
                rule_id=rule_id,
                window_start=window_start,
                window_end=window_end,
                count=1,
            )
            self._session.add(row)
            await self._session.flush()
            return True

        if row.count < max_per_window:
            # Under the cap — increment and allow.
            row.count += 1
            await self._session.flush()
            return True

        # ── Throttled ──
        # Suppress this dispatch. Emit the bus event always (the
        # dashboard subscriber can count its own occurrences). The
        # audit log entry, however, is once per (rule, window) per
        # addendum A.2 §125; we use the ``count == max_per_window``
        # transition as the marker — but that's exactly the point
        # we just crossed, and any subsequent suppressed event in
        # the same window will see ``count > max_per_window``.
        if self._bus is not None:
            await self._bus.emit(
                "rule.throttled",
                {
                    "rule_id": rule_id,
                    "rule_name": rule_name,
                    "window_start": window_start.isoformat(),
                    "window_end": window_end.isoformat(),
                    "max_per_window": max_per_window,
                },
                source="rules",
            )

        # Audit-log once per (rule, window). The row's count is the
        # natural signal: exactly when we cross from ``count ==
        # max_per_window`` to ``count == max_per_window + 1`` we
        # write the audit entry; further suppressions in the same
        # window just bump count without re-logging.
        already_logged = row.count > max_per_window
        row.count += 1
        await self._session.flush()
        if not already_logged:
            try:
                audit = AuditService(self._session)
                await audit.record(
                    action="rule.throttled",
                    actor_id=None,
                    actor_label="rules",
                    target_type="rule",
                    target_id=rule_id,
                    metadata={
                        "rule_name": rule_name,
                        "window_start": window_start.isoformat(),
                        "window_end": window_end.isoformat(),
                        "max_per_window": max_per_window,
                    },
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "rules.throttle_audit_failed",
                    rule_id=rule_id,
                    error=str(exc),
                )
        return False

    async def _hard_delete_media(
        self, media_file: MediaFile, *, reason: str
    ) -> None:
        """Move ``media_file`` to the trash directory and remove the
        ``MediaFile`` row. Filesystem failures are logged but do not
        crash the rules pipeline.

        Stage 05 (v1.7): every successful delete records an audit
        log entry tagged ``file.deleted`` with the operator-supplied
        reason. The entry persists even if the bus event later
        fails to dispatch — the audit trail is the source of truth.

        v1.11: the trash now lives inside the source file's library
        root (``<library_root>/.auditarr-trash/<date>/<slug>/``) so
        the rename is always same-filesystem and the container's
        rootfs never holds a copy of the media payload. See
        :mod:`app.services.trash_layout` for the why.
        """
        from app.services.audit_service import AuditService
        from app.services.trash_layout import (
            fresh_bucket_slug,
            move_media_to_trash,
        )

        dst_path = None
        try:
            outcome = move_media_to_trash(
                media_file, bucket_slug=fresh_bucket_slug()
            )
            if outcome.moved and outcome.dest is not None:
                dst_path = outcome.dest
                log.info(
                    "rules.hard_delete.moved_to_trash",
                    media_file_id=media_file.id,
                    src=media_file.path,
                    dst=str(outcome.dest),
                )
            else:
                log.warning(
                    "rules.hard_delete.source_missing",
                    media_file_id=media_file.id,
                    path=media_file.path,
                )
        except Exception as exc:  # noqa: BLE001
            log.error(
                "rules.hard_delete.failed",
                media_file_id=media_file.id,
                error=str(exc),
                errno=getattr(exc, "errno", None),
            )
            # Don't remove the row if we couldn't trash the file —
            # otherwise the operator loses both the file and the
            # record of it.
            return

        # Stage 05 (v1.7) — audit-log every delete. ``actor_id`` is
        # null here because the rules pipeline runs as the system,
        # not as a specific user; ``actor_label="rules"`` keeps the
        # entry readable. The original path is preserved in metadata
        # so a forensic reader can correlate the trash entry back
        # to the source location even after the row is gone.
        try:
            audit = AuditService(self._session)
            await audit.record(
                action="file.deleted",
                actor_id=None,
                actor_label="rules",
                target_type="media_file",
                target_id=media_file.id,
                metadata={
                    "path": media_file.path,
                    "reason": reason,
                    "trash_path": str(dst_path) if dst_path else None,
                },
            )
        except Exception as exc:  # noqa: BLE001
            # An audit-log write failure shouldn't tank the delete —
            # the file has already been moved to trash. Log loudly
            # so the operator notices the audit gap.
            log.error(
                "rules.hard_delete.audit_failed",
                media_file_id=media_file.id,
                error=str(exc),
            )

        if self._bus is not None:
            await self._bus.emit(
                "media.deleted",
                {
                    "id": media_file.id,
                    "path": media_file.path,
                    "reason": reason,
                },
                source="rules",
            )
        await self._session.delete(media_file)

    # ── v1.9 Stage 5.1 — search_upstream rule action ─────────────
    async def _trigger_upstream_searches(
        self,
        media_file: MediaFile,
        requests: list[dict[str, str]],
    ) -> None:
        """Dispatch a search trigger to each requested integration.

        ``requests`` is a list of ``{"target": str, "integration_id":
        str}`` dicts as accumulated by the evaluator. We dedupe by
        ``integration_id`` (multiple rules matching the same file
        with the same integration → one upstream call), then per
        unique integration we:

          1. Load the Integration row. Skip + log if missing or
             disabled — operator may have disabled the integration
             since the rule was authored; we don't want a rule
             pinned to a removed integration to error every scan.
          2. Resolve the provider via the registry. Skip + log if
             unregistered (operator removed the plugin).
          3. Confirm the resolved provider's kind matches the rule's
             declared ``target``. Mismatch logs a warning and skips
             — typically means the operator moved an integration to
             a different kind, which is degenerate but recoverable.
          4. Call ``provider.trigger_search(config, media_file.path)``
             via ``hasattr`` to gracefully skip providers without
             the method (older plugin versions).
          5. Persist an audit log entry tagged
             ``rule.action.search_upstream`` with the outcome.
          6. Emit a ``rule.action.search_upstream`` bus event so
             the UI can surface activity live.

        Exceptions from individual providers are caught and
        converted to status=error rows in the audit log — one
        broken integration must not abort the rule pipeline for
        the file (or for the rest of the matched integrations).
        """
        from app.integrations.types import SearchTriggerResult
        from app.models.integration import Integration
        from app.services.audit_service import AuditService

        # Dedupe by integration_id. Preserve the first-seen target
        # so the audit entry reflects what the operator actually
        # wrote (the target is also re-validated against the
        # resolved integration's kind below).
        seen_integration_ids: set[str] = set()
        unique_requests: list[dict[str, str]] = []
        for req in requests:
            iid = req.get("integration_id") or ""
            if not iid or iid in seen_integration_ids:
                continue
            seen_integration_ids.add(iid)
            unique_requests.append(req)

        audit = AuditService(self._session)

        for req in unique_requests:
            integration_id = req["integration_id"]
            target = req.get("target") or ""

            # 1. Load the integration row.
            integration = await self._session.get(Integration, integration_id)
            if integration is None:
                log.warning(
                    "rule.search_upstream.integration_missing",
                    integration_id=integration_id,
                    media_file_id=media_file.id,
                )
                await self._emit_search_upstream_audit(
                    audit,
                    media_file=media_file,
                    integration_id=integration_id,
                    target=target,
                    result=SearchTriggerResult(
                        status="error",
                        detail="Integration not found",
                    ),
                )
                continue
            if not integration.enabled:
                log.info(
                    "rule.search_upstream.integration_disabled",
                    integration_id=integration_id,
                    media_file_id=media_file.id,
                )
                await self._emit_search_upstream_audit(
                    audit,
                    media_file=media_file,
                    integration_id=integration_id,
                    target=target,
                    result=SearchTriggerResult(
                        status="error",
                        detail="Integration disabled",
                    ),
                )
                continue

            # 2. Resolve the provider.
            if self._registry is None:
                # No registry on a dry-run/test path. Skip silently
                # rather than logging an error — these contexts
                # don't ship audit log entries either.
                continue
            provider = self._provider_for_integration(integration)
            if provider is None:
                log.warning(
                    "rule.search_upstream.provider_unregistered",
                    integration_id=integration_id,
                    kind=integration.kind,
                )
                await self._emit_search_upstream_audit(
                    audit,
                    media_file=media_file,
                    integration_id=integration_id,
                    target=target,
                    result=SearchTriggerResult(
                        status="error",
                        detail=f"No provider registered for kind {integration.kind!r}",
                    ),
                )
                continue

            # 3. Target / kind sanity check.
            if target and target != integration.kind:
                log.warning(
                    "rule.search_upstream.target_kind_mismatch",
                    integration_id=integration_id,
                    rule_target=target,
                    integration_kind=integration.kind,
                )
                await self._emit_search_upstream_audit(
                    audit,
                    media_file=media_file,
                    integration_id=integration_id,
                    target=target,
                    result=SearchTriggerResult(
                        status="error",
                        detail=(
                            f"Rule target {target!r} doesn't match "
                            f"integration kind {integration.kind!r}"
                        ),
                    ),
                )
                continue

            # 4. Capability + call.
            if not hasattr(provider, "trigger_search"):
                log.info(
                    "rule.search_upstream.provider_no_trigger_search",
                    integration_id=integration_id,
                    kind=integration.kind,
                )
                await self._emit_search_upstream_audit(
                    audit,
                    media_file=media_file,
                    integration_id=integration_id,
                    target=target,
                    result=SearchTriggerResult(
                        status="error",
                        detail=(
                            f"{integration.kind!r} provider does not "
                            f"implement trigger_search"
                        ),
                    ),
                )
                continue

            config = self._build_integration_config(integration)
            try:
                result = await provider.trigger_search(
                    config, media_file.path
                )
            except Exception as exc:  # noqa: BLE001
                log.error(
                    "rule.search_upstream.provider_exception",
                    integration_id=integration_id,
                    kind=integration.kind,
                    error=str(exc),
                )
                result = SearchTriggerResult(
                    status="error",
                    detail=f"Provider exception: {exc}",
                )

            # 5 + 6. Audit + WS emit.
            await self._emit_search_upstream_audit(
                audit,
                media_file=media_file,
                integration_id=integration_id,
                target=target or integration.kind,
                result=result,
            )

    async def _emit_search_upstream_audit(
        self,
        audit,
        *,
        media_file: MediaFile,
        integration_id: str,
        target: str,
        result,
    ) -> None:
        """Persist the audit log entry + emit the WS event for one
        search_upstream attempt. Both surfaces carry the same payload
        so the UI can render the Audit Log row and the "Recent
        activity" timeline from either source."""
        payload: dict[str, Any] = {
            "integration_id": integration_id,
            "media_file_id": media_file.id,
            "media_file_path": media_file.path,
            "target": target,
            "status": result.status,
            "upstream_id": result.upstream_id,
            "detail": result.detail,
        }
        try:
            await audit.record(
                action="rule.action.search_upstream",
                actor_id=None,
                actor_label="rules",
                target_type="media_file",
                target_id=media_file.id,
                metadata=payload,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "rule.search_upstream.audit_failed",
                integration_id=integration_id,
                media_file_id=media_file.id,
                error=str(exc),
            )
        if self._bus is not None:
            try:
                await self._bus.emit(
                    "rule.action.search_upstream",
                    payload,
                    source="rules",
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "rule.search_upstream.bus_emit_failed",
                    integration_id=integration_id,
                    media_file_id=media_file.id,
                    error=str(exc),
                )

    def _provider_for_integration(self, integration):
        """Return the IntegrationProvider registered for
        ``integration.kind``, or None if unregistered.

        Mirrors ``IntegrationManager.provider_for`` but kept inline
        here so RulesService doesn't have to build a full manager
        (which would require a SecretBox we don't otherwise need).
        ``registry.providers_for`` returns a list because the
        plugin system allows multiple providers per capability;
        the first hit is canonical."""
        cap = f"integration.{integration.kind}"
        providers = self._registry.providers_for(cap) if self._registry else []
        return providers[0] if providers else None

    def _build_integration_config(self, integration):
        """Build an IntegrationConfig from a row. Decrypts the
        secrets dict via the global secret box.

        Lifted from ``IntegrationManager.build_config`` rather than
        instantiating a full manager — see the note on
        ``_provider_for_integration``. Decryption failures bubble
        as exceptions; the call site catches them and records an
        error audit row."""
        from app.integrations.types import IntegrationConfig
        from app.security.secrets import get_secret_box

        secrets: dict[str, Any] = {}
        if integration.secrets_ciphertext:
            box = get_secret_box()
            secrets = box.decrypt_dict(integration.secrets_ciphertext)
        return IntegrationConfig(
            integration_id=integration.id,
            name=integration.name,
            kind=integration.kind,
            options=dict(integration.config or {}),
            secrets=secrets,
        )

    # ── Bulk evaluation ──────────────────────────────────────────
    async def evaluate_rule(self, rule_id: str) -> int:
        """v1.9 OP-15 — run a SINGLE rule against every file in
        every library.

        Operator workflow: after creating or editing a rule (esp.
        one with a ``vt_lookup`` action), the operator wants to
        see it fire against the existing library without a full
        all-rules re-evaluation. This method is the targeted
        path — it loads only the named rule, walks every library,
        and runs the file → outcome pipeline for each. Tags,
        severity updates, VT queue inserts, and search_upstream
        actions all fire as they would in a full re-evaluation
        because we use the standard ``evaluate_file`` entry point;
        just with a single-rule rule list.

        Returns the total file count examined across all
        libraries.
        """
        rule = await self._rules.get(rule_id)
        if rule is None:
            raise ValueError(f"Rule {rule_id!r} not found")
        if not rule.enabled:
            # Evaluating a disabled rule is almost certainly
            # operator error — the rule wouldn't fire on the
            # automatic path either. Surface a clear error
            # rather than silently doing nothing.
            raise ValueError(
                f"Rule {rule_id!r} is disabled. Enable it before "
                "running a targeted evaluation."
            )

        # Parse the rule's definition once.
        from app.rules.schema import RuleDefinition

        try:
            definition = RuleDefinition.model_validate(rule.definition)
        except Exception as exc:
            raise ValueError(
                f"Rule {rule_id!r} has an invalid definition: {exc}"
            ) from exc

        single_rule_list: list[tuple[Rule, RuleDefinition]] = [
            (rule, definition)
        ]

        # Walk every library.
        from app.models.library import Library

        library_rows = (
            await self._session.execute(select(Library))
        ).scalars().all()

        total_examined = 0
        now = utcnow()
        match_count = 0
        # Stage 23 (audit fix) — walk every library in pages instead of
        # capping at 10_000 files. The previous one-shot ``limit=10_000``
        # silently skipped any library larger than that, leaving stale
        # severity/tags on every file past the cap.
        PAGE_SIZE = 1000
        for lib in library_rows:
            filt = MediaFilter(library_id=lib.id)
            offset = 0
            while True:
                page = await self._media.list(
                    filt=filt, offset=offset, limit=PAGE_SIZE
                )
                if not page.items:
                    break
                for media_file in page.items:
                    outcome = await self.evaluate_file(
                        media_file, single_rule_list
                    )
                    if rule.id in outcome.matched_rule_ids:
                        match_count += 1
                    total_examined += 1
                if len(page.items) < PAGE_SIZE:
                    break
                offset += PAGE_SIZE

        # Update rule-level tracking for the freshly-run rule.
        rule.last_evaluated_at = now
        rule.last_match_count = match_count
        await self._session.flush()

        return total_examined

    async def evaluate_files(
        self, media_files: Iterable[MediaFile]
    ) -> list[FileOutcome]:
        rules = await self.load_enabled()
        out: list[FileOutcome] = []
        # v1.11 — isolate per-file failures so one bad row doesn't
        # 500 the entire ``evaluate_all_libraries`` walk and leave
        # the remaining files unevaluated. Per-file exceptions are
        # logged with structured context; the walk continues.
        #
        # Critical: rollback the session inside the except clause.
        # asyncpg's transaction enters an aborted state on the
        # first error and every subsequent statement raises
        # ``InFailedSqlTransaction``. The eventual ``commit()`` the
        # session dependency runs after the endpoint returns also
        # fails, and Starlette wraps that in an ``ExceptionGroup``
        # via its anyio TaskGroup so the outer ``except Exception``
        # in the dependency never sees the underlying error — the
        # request 500s even though every per-file outcome was
        # accounted for. Rolling back here puts the session back
        # into a usable state so the next file's evaluation (and
        # the endpoint's final commit) work normally.
        for media_file in media_files:
            # Capture the id WITHOUT relying on attribute access —
            # ``media_file.id`` (and ``getattr(media_file, "id")``)
            # would re-trigger the same MissingGreenlet inside the
            # except handler if the row is detached, leaving the
            # exception unhandled and 500ing the request. Read the
            # PK off the SQLAlchemy instance state instead, which
            # is always available regardless of attachment.
            try:
                from sqlalchemy import inspect as _sa_inspect

                state = _sa_inspect(media_file)
                ident = state.identity
                mf_id = ident[0] if ident else "<unknown>"
            except Exception:  # noqa: BLE001
                mf_id = "<unknown>"
            try:
                out.append(await self.evaluate_file(media_file, rules))
            except Exception as exc:  # noqa: BLE001
                log.error(
                    "rules.evaluate_file_failed",
                    media_file_id=mf_id,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                try:
                    await self._session.rollback()
                except Exception as rb_exc:  # noqa: BLE001
                    # If the rollback itself fails the session is
                    # past saving — bail rather than churning
                    # through every remaining file with broken
                    # state.
                    log.error(
                        "rules.evaluate_files.rollback_failed",
                        error=str(rb_exc),
                    )
                    break
        return out

    async def evaluate_library(
        self,
        library_id: str,
        *,
        tags_any: list[str] | None = None,
        progress_cb: Callable[[int], Awaitable[None]] | None = None,
    ) -> int:
        """Re-evaluate every file in a library. Returns the file count.

        Stage 18 (audit follow-up): ``tags_any`` scopes the
        re-evaluation to files carrying any of the listed tag names.

        v1.11.1: ``progress_cb`` (optional, async) is invoked with
        the running file count after each page (every PAGE_SIZE
        files), so long-running callers can surface progress
        without polling the engine. The callback must NOT touch the
        evaluator's session — use a separate handle for any DB
        writes (see ``_run_evaluate_all_libraries`` for the
        canonical pattern). Exceptions raised by the callback
        propagate; pass a try/except wrapper if best-effort is
        wanted.

        v1.11 — streams files via raw column SELECTs instead of
        accumulating ORM instances. On the original ORM-walk, large
        libraries (27k+ files) tripped a session-detachment failure
        mid-walk: the MediaFile instances loaded via ``MediaRepository.list``
        lost their session binding, every subsequent attribute
        access fired SQLAlchemy's sync lazy-load, and that lazy-
        load hit ``MissingGreenlet`` under the async asyncpg
        dialect (the attribute ``__get__`` is sync; the lazy-load
        needs the connection's async machinery, which isn't in
        scope from inside a regular getter). The whole walk 500'd
        partway through and most files never got evaluated.

        New shape:
          1. Stream pages of plain column rows — no ORM identity-map
             entries, no lazy-load possible.
          2. Build :class:`EvaluationInput` directly from each row +
             a batched tag lookup.
          3. Run the pure :func:`evaluate` predicate against every
             enabled rule.
          4. Only fetch a fresh ORM ``MediaFile`` (via
             ``session.get``) when the file actually matches a rule
             OR has surviving evaluation rows that need cleanup —
             the persist branch (severity write, tag upsert, queue
             optimizations, etc.) still runs through the existing
             :meth:`evaluate_file` path. The vast majority of files
             never reach that branch, so the cost of one ORM fetch
             per matching file is dwarfed by what the old approach
             paid for every file regardless.
        """
        # Stage 23 (audit fix) — walk pages so libraries larger than
        # 10k files still get every row re-evaluated.
        rules = await self.load_enabled()
        PAGE_SIZE = 500
        offset = 0
        total = 0

        # v1.11 — the raw-SQL inner loop below runs the
        # eval-row DELETE + INSERT and tag upsert for EVERY file,
        # so there's no longer a ``needs_persist`` gate or
        # pre-cached "files with stale severity" set the way the
        # pre-refactor ORM path required. The final pure-SQL
        # severity sweep at the tail of this method handles both
        # case A (no surviving enabled-rule evals → reset to
        # ``ok``) and case B (recompute from the max enabled-eval
        # rank) in two batched ``UPDATE`` statements.

        # v1.11 — extract a plain-data snapshot of the rule set
        # right after ``load_enabled`` so neither the inner loop
        # nor the side-effect dispatcher ever has to touch the
        # ORM-attached Rule instances again. After the paged
        # ``select(*cols)`` queries below run, the Rule rows can
        # drift into a detached state and the next attribute
        # read (``rule_entry.id`` / ``rule_entry.name``) trips
        # the same ``MissingGreenlet`` the eval refactor was
        # supposed to escape. ``inspect``'s identity tuple is set
        # when the row entered the session and survives detachment
        # — read the PK off that. ``name`` is read here, once,
        # while the Rule is guaranteed-attached.
        from sqlalchemy import inspect as _sa_rule_inspect

        rule_snapshots: dict[str, _RuleSnapshot] = {}
        for rule_entry, definition in rules:
            ident = _sa_rule_inspect(rule_entry).identity
            rid = ident[0] if ident else None
            if rid is None:
                continue
            rule_snapshots[rid] = _RuleSnapshot(
                id=rid,
                name=rule_entry.name,
                definition=definition,
            )
        rule_data: list[tuple[str, RuleDefinition]] = [
            (snap.id, snap.definition) for snap in rule_snapshots.values()
        ]

        # Columns the evaluator needs. Listed explicitly so the
        # query touches only what's relevant and so an EvaluationInput
        # built from the resulting row matches the dataclass shape
        # exactly. Keep in sync with :class:`EvaluationInput`.
        cols = (
            MediaFile.id,
            MediaFile.path,
            MediaFile.filename,
            MediaFile.extension,
            MediaFile.category,
            MediaFile.container,
            MediaFile.video_codec,
            MediaFile.audio_codec,
            MediaFile.subtitle_codec,
            MediaFile.width,
            MediaFile.height,
            MediaFile.duration_seconds,
            MediaFile.bitrate_kbps,
            MediaFile.framerate,
            MediaFile.size_bytes,
            MediaFile.has_subtitles,
            MediaFile.is_orphaned,
            MediaFile.subtitle_languages,
            MediaFile.audio_languages,
            MediaFile.probe_failed,
            MediaFile.vt_status,
            MediaFile.video_profile,
            MediaFile.audio_profile,
            MediaFile.video_level,
            MediaFile.bit_depth,
            MediaFile.pix_fmt,
            MediaFile.color_transfer,
            MediaFile.color_primaries,
            MediaFile.chroma_subsampling,
            MediaFile.field_order,
            MediaFile.framerate_mode,
            MediaFile.sample_aspect_ratio,
            MediaFile.display_aspect_ratio,
            MediaFile.is_hdr10,
            MediaFile.is_hlg,
            MediaFile.is_hdr10plus,
            MediaFile.is_dovi,
            MediaFile.dovi_profile,
            MediaFile.dovi_bl_compat_id,
            MediaFile.dovi_el_present,
            MediaFile.dovi_rpu_present,
            MediaFile.audio_channels,
            MediaFile.audio_channel_layout,
            MediaFile.audio_sample_rate,
            MediaFile.audio_count,
            MediaFile.subtitle_count,
            MediaFile.video_track_count,
            MediaFile.start_time_seconds,
            MediaFile.video_stream_duration_seconds,
            MediaFile.embedded_title,
            MediaFile.has_max_cll,
            MediaFile.has_mastering_display,
            MediaFile.dovi_dm_version,
            MediaFile.dovi_fel,
            MediaFile.audio_is_atmos,
            MediaFile.audio_bitrate_kbps,
            MediaFile.has_forced_subtitle,
            MediaFile.has_default_subtitle,
            MediaFile.subtitle_encoding,
            MediaFile.has_index,
            MediaFile.moov_at_end,
            MediaFile.has_attached_pic_video,
            MediaFile.has_empty_stream,
            MediaFile.bit_depth_consistent,
            MediaFile.chroma_consistent,
            MediaFile.dar_consistent,
            MediaFile.width_mod2,
            MediaFile.height_mod2,
            MediaFile.duration_consistent,
            MediaFile.is_telecine_suspect,
            MediaFile.bitrate_mbps,
        )

        while True:
            stmt = (
                select(*cols)
                .where(MediaFile.library_id == library_id)
                .order_by(MediaFile.id)
                .offset(offset)
                .limit(PAGE_SIZE)
            )
            if tags_any:
                stmt = stmt.where(
                    MediaFile.id.in_(
                        select(MediaTag.media_file_id)
                        .where(MediaTag.name.in_(tags_any))
                        .distinct()
                    )
                )
            rows = (await self._session.execute(stmt)).all()
            if not rows:
                break

            # Batched tag lookup for this page (one SELECT instead
            # of one per file).
            row_ids = [r.id for r in rows]
            tag_rows = await self._session.execute(
                select(MediaTag.media_file_id, MediaTag.name)
                .where(MediaTag.media_file_id.in_(row_ids))
            )
            tags_by_id: dict[str, list[str]] = {}
            for fid, name in tag_rows.all():
                tags_by_id.setdefault(fid, []).append(name)

            from sqlalchemy import delete as sa_delete
            from sqlalchemy import insert as sa_insert

            rule_ids_in_pass = [rid for rid, _ in rule_data]
            now = utcnow()

            # v1.11 — files whose matched rules carry a side-effect
            # action (``delete`` / ``vt_lookup`` / ``search_upstream``
            # / ``notify`` / ``queue_optimizations``) accumulate
            # here with their matched-result list, so the
            # service-level dispatcher can fan them out AFTER the
            # raw-SQL persist of every file in the page lands.
            # Keeping the raw-SQL eval-row/tag updates separate
            # from the ORM-touching side-effect path means a
            # dispatcher failure on one file can't roll back the
            # batched severity work for any other.
            side_effect_work: list[
                tuple[str, list[tuple[str, EvaluationResult]]]
            ] = []

            for row in rows:
                total += 1
                # v1.11 follow-up — wrap each file in a SAVEPOINT
                # so a per-file failure (constraint violation,
                # dialect error, etc.) rolls back ONLY this file's
                # raw-SQL writes, not the sibling files' work in
                # the same page. The earlier shape called
                # ``session.rollback()`` on failure, which discarded
                # every file's bulk DELETE/INSERT in the current
                # transaction. The final ``_sweep_severity_via_evals``
                # below is still the convergence safety net for the
                # eventual consistency story; SAVEPOINT pulls that
                # convergence into the *current* tick.
                try:
                    async with self._session.begin_nested():
                        eval_input = _eval_input_from_row(
                            row, tags_by_id.get(row.id, [])
                        )
                        # Pure evaluation — capture every match
                        # and the full :class:`EvaluationResult`
                        # so we can persist the eval rows + tag
                        # additions via raw SQL below without
                        # going through the ORM. Iterates the
                        # pre-extracted ``rule_data`` (id,
                        # definition) so no attribute access on
                        # the ORM-bound Rule rows can trip the
                        # detachment fault.
                        matched: list[tuple[str, EvaluationResult]] = []
                        needs_side_effects = False
                        for rid, definition in rule_data:
                            result = evaluate(definition, eval_input)
                            if not result.matched:
                                continue
                            matched.append((rid, result))
                            if (
                                result.delete_paths
                                or result.vt_lookup_requested
                                or result.search_upstream_requests
                                or result.notifications
                                or result.queue_optimizations
                            ):
                                needs_side_effects = True

                        # v1.11 — DELETE every eval row for this
                        # file whose referenced rule is in the
                        # current pass. Wipes both stale-no-longer-
                        # matching rows AND matched rows; the
                        # matched ones are immediately re-inserted
                        # below with fresh severity / actions_summary.
                        if rule_ids_in_pass:
                            await self._session.execute(
                                sa_delete(RuleEvaluation).where(
                                    RuleEvaluation.media_file_id == row.id,
                                    RuleEvaluation.rule_id.in_(rule_ids_in_pass),
                                )
                            )

                        # Re-insert matched eval rows via raw bulk
                        # INSERT. Bypasses the ORM identity map so
                        # the detachment-induced MissingGreenlet
                        # can't fire here.
                        if matched:
                            await self._session.execute(
                                sa_insert(RuleEvaluation),
                                [
                                    {
                                        "media_file_id": row.id,
                                        "rule_id": rid,
                                        "severity": result.severity or "ok",
                                        "severity_rank": result.severity_rank,
                                        "actions_summary": {
                                            "add_tags": result.add_tags,
                                            "queue_optimizations": result.queue_optimizations,
                                            "notifications": result.notifications,
                                        },
                                        "evaluated_at": now,
                                    }
                                    for rid, result in matched
                                ],
                            )

                        # Add new tags from matched rules with an
                        # existence pre-check so we don't need a
                        # dialect-specific ON CONFLICT clause.
                        all_new_tags: set[str] = set()
                        for _rid, result in matched:
                            all_new_tags.update(result.add_tags)
                        if all_new_tags:
                            existing_tag_rows = await self._session.execute(
                                select(MediaTag.name)
                                .where(MediaTag.media_file_id == row.id)
                                .where(MediaTag.name.in_(list(all_new_tags)))
                                .where(MediaTag.source == "rule")
                            )
                            existing = {n for (n,) in existing_tag_rows.all()}
                            new_tags = [
                                t for t in all_new_tags if t not in existing
                            ]
                            if new_tags:
                                await self._session.execute(
                                    sa_insert(MediaTag),
                                    [
                                        {
                                            "media_file_id": row.id,
                                            "name": t,
                                            "source": "rule",
                                        }
                                        for t in new_tags
                                    ],
                                )

                    # Outside the SAVEPOINT block: queue side-
                    # effect dispatch only after the savepoint
                    # has been released. If the inner block raised,
                    # the ``async with`` already rolled the
                    # savepoint back and we won't reach this line.
                    if needs_side_effects:
                        side_effect_work.append((row.id, matched))
                except Exception as exc:  # noqa: BLE001
                    log.error(
                        "rules.evaluate_file_failed",
                        media_file_id=row.id,
                        error=str(exc),
                        error_type=type(exc).__name__,
                    )
                    # The SAVEPOINT auto-rolled-back on exit; the
                    # outer transaction is intact so other files'
                    # raw-SQL work survives. No explicit
                    # ``session.rollback()`` here.

            # v1.11 follow-up — service-level side-effect dispatch
            # for every file matched by a rule with a non-eval
            # action. Runs once per page so each file's MediaFile
            # fetch + dispatcher cost is amortised, but kept
            # outside the SAVEPOINT-wrapped per-file block so a
            # dispatcher failure for one file can't roll back the
            # batched severity / eval-row work for any other.
            for file_id, matched in side_effect_work:
                await self._dispatch_rule_side_effects(
                    file_id=file_id,
                    matched=matched,
                    rule_snapshots=rule_snapshots,
                    now=now,
                )

            # v1.11.1 — emit progress AFTER side effects for this
            # page have dispatched so the count the UI sees matches
            # what the operator can verify on the Files page.
            if progress_cb is not None:
                await progress_cb(total)

            if len(rows) < PAGE_SIZE:
                break
            offset += PAGE_SIZE

        # v1.11 — pure-SQL safety net. Reconcile every file in the
        # library against the surviving enabled-rule evaluation
        # rows via raw UPDATE statements (no ORM, no lazy-load,
        # no risk of detachment-induced MissingGreenlet). Belt-
        # and-suspenders backstop for the ORM persist branch above:
        #   * Files with no enabled-rule eval row → reset severity
        #     to ``ok``. Catches the "rule was deleted" case where
        #     CASCADE wipes the eval rows but leaves the
        #     ``media_files.severity`` column untouched.
        #   * Files whose current ``severity_rank`` doesn't match
        #     the max enabled-eval rank → write the recomputed
        #     value. Catches the "rule severity was lowered" case
        #     where the eval row carries the new severity but the
        #     ``media_files`` write got rolled back upstream.
        await self._sweep_severity_via_evals(library_id)

        # Update rule-level "last evaluated" tracking. One grouped
        # COUNT(*) instead of N per-rule SELECTs.
        all_rules = await self._rules.list_all(enabled_only=True)
        match_counts = await self._evals.counts_by_rule()
        now = utcnow()
        for rule in all_rules:
            rule.last_evaluated_at = now
            rule.last_match_count = match_counts.get(rule.id, 0)

        return total

    async def _sweep_severity_via_evals(self, library_id: str) -> int:
        """Reconcile ``media_files.severity`` against surviving
        enabled-rule ``rule_evaluations`` for one library.

        Pure SQL — no ORM identity map, so cannot hit the
        detachment-induced ``MissingGreenlet`` that the per-file
        ORM persist branch is prone to under heavy load. Two
        updates:

          1. Files in the library whose ``severity_rank`` sits
             above ``ok`` AND whose only matching evaluations are
             for disabled / deleted rules (or who have no
             evaluations at all) → reset to ``ok``.
          2. Files whose current ``severity_rank`` differs from
             the max ``severity_rank`` across their enabled-rule
             evaluations → write the recomputed values.

        Returns the number of media_files rows the sweep updated.
        Called at the tail of :meth:`evaluate_library` so the
        user's "stale severity won't reset" report is fixed even
        when the per-file persist branch failed to flush.
        """
        from sqlalchemy import func
        from sqlalchemy import update as sa_update

        ok_rank = SEVERITY_LEVELS["ok"]
        rank_to_name = {v: k for k, v in SEVERITY_LEVELS.items()}

        # Compute max enabled-eval severity_rank per file in this
        # library. One grouped SELECT — cheap on the
        # ``ix_rule_eval_severity`` index.
        agg_q = (
            select(
                RuleEvaluation.media_file_id,
                func.max(RuleEvaluation.severity_rank).label("max_rank"),
            )
            .select_from(RuleEvaluation)
            .join(Rule, Rule.id == RuleEvaluation.rule_id)
            .join(MediaFile, MediaFile.id == RuleEvaluation.media_file_id)
            .where(MediaFile.library_id == library_id)
            .where(Rule.enabled.is_(True))
            .group_by(RuleEvaluation.media_file_id)
        )
        max_rank_by_file: dict[str, int] = {
            row[0]: int(row[1])
            for row in (await self._session.execute(agg_q)).all()
        }

        files_with_eval_ids: list[str] = list(max_rank_by_file.keys())
        updated = 0

        # Step 1: Reset to ok any file with no enabled-rule eval
        # AND a current non-ok severity.
        reset_where = [
            MediaFile.library_id == library_id,
            MediaFile.severity_rank > ok_rank,
        ]
        if files_with_eval_ids:
            reset_where.append(~MediaFile.id.in_(files_with_eval_ids))
        reset_result = await self._session.execute(
            sa_update(MediaFile)
            .where(*reset_where)
            .values(severity="ok", severity_rank=ok_rank)
        )
        updated += int(reset_result.rowcount or 0)

        # Step 2: For files that DO have enabled-rule evals but
        # whose current severity_rank doesn't match the computed
        # max, write the corrected severity. Batch by rank to
        # collapse the per-file updates into one statement per
        # distinct severity level.
        by_rank: dict[int, list[str]] = {}
        for fid, rank in max_rank_by_file.items():
            by_rank.setdefault(rank, []).append(fid)
        for rank, fids in by_rank.items():
            sev_name = rank_to_name.get(rank, "ok")
            sync_result = await self._session.execute(
                sa_update(MediaFile)
                .where(MediaFile.id.in_(fids))
                .where(
                    (MediaFile.severity_rank != rank)
                    | (MediaFile.severity != sev_name)
                )
                .values(severity=sev_name, severity_rank=rank)
            )
            updated += int(sync_result.rowcount or 0)

        if updated:
            log.info(
                "rules.severity_sweep",
                library_id=library_id,
                rows_reset=int(reset_result.rowcount or 0),
                rows_corrected=updated - int(reset_result.rowcount or 0),
            )
        return updated

    async def recompute_severity_from_evaluations(
        self, file_ids: list[str] | None = None
    ) -> int:
        """Recompute ``MediaFile.severity`` from the ``rule_evaluations``
        of currently-enabled rules only.

        Fast path used when a rule is disabled (or re-enabled) — we
        don't need to re-run the predicate, just re-aggregate from
        the surviving rows. Pass ``file_ids`` to scope to the files
        the rule actually matched; ``None`` recomputes every file
        the rule engine has ever evaluated.

        Returns the number of rows whose ``severity`` actually
        changed (no-op rows aren't counted, so the caller can log
        a meaningful number).
        """
        from sqlalchemy import func

        agg_q = (
            select(
                RuleEvaluation.media_file_id,
                func.max(RuleEvaluation.severity_rank).label("rank"),
            )
            .join(Rule, Rule.id == RuleEvaluation.rule_id)
            .where(Rule.enabled.is_(True))
            .group_by(RuleEvaluation.media_file_id)
        )
        if file_ids:
            agg_q = agg_q.where(RuleEvaluation.media_file_id.in_(file_ids))
        agg = await self._session.execute(agg_q)
        max_rank_by_file: dict[str, int] = {
            row[0]: int(row[1]) for row in agg.all()
        }

        # Map rank back to a severity string. Pick the LOWEST severity
        # name with the matching rank so "high" wins over "warn" even
        # when both share a rank (they shouldn't but the lookup is
        # defensive).
        rank_to_name = {
            v: k
            for k, v in sorted(
                SEVERITY_LEVELS.items(), key=lambda kv: kv[1]
            )
        }

        # Walk the affected MediaFiles + apply.
        if file_ids:
            files_stmt = select(MediaFile).where(MediaFile.id.in_(file_ids))
        else:
            # No scoped list — touch only rows that had an evaluation
            # so we don't rewrite every row in the table.
            files_stmt = select(MediaFile).where(
                MediaFile.id.in_(
                    select(RuleEvaluation.media_file_id).distinct()
                )
            )
        files_rs = await self._session.execute(files_stmt)
        ok_rank = SEVERITY_LEVELS["ok"]
        updated = 0
        for mf in files_rs.scalars().all():
            new_rank = max_rank_by_file.get(mf.id, ok_rank)
            new_sev = rank_to_name.get(new_rank, "ok")
            if mf.severity_rank != new_rank or mf.severity != new_sev:
                mf.severity = new_sev
                mf.severity_rank = new_rank
                updated += 1
        # v1.11 — always flush when we made changes, regardless of
        # whether ``file_ids`` was passed. The previous ``if scope:``
        # gate was equivalent to ``if file_ids:`` (``scope`` is just
        # the list comprehension over ``file_ids or []``) and meant
        # the unscoped "recompute everything that has an evaluation"
        # path silently relied on the caller's session-commit
        # behaviour. A caller that read the affected rows back
        # inside the same transaction would see the stale severity.
        # Flushing only when we actually wrote keeps the trip free
        # in the no-op case.
        if updated:
            await self._session.flush()
        return updated

    async def evaluate_all_libraries(self) -> tuple[int, int]:
        """Re-evaluate every file in every library against all enabled rules.

        Returns ``(libraries_evaluated, files_evaluated)``. Walks
        libraries server-side so the operator gets one HTTP call and
        one transaction surface; per-library bookkeeping (last_evaluated_at,
        last_match_count) still happens via ``evaluate_library``.
        """
        from app.models.library import Library

        library_rows = (
            await self._session.execute(select(Library))
        ).scalars().all()
        files_total = 0
        for lib in library_rows:
            files_total += await self.evaluate_library(lib.id)
        return len(library_rows), files_total

    # ── Helpers ──────────────────────────────────────────────────
    async def _upsert_tag(self, media_file_id: str, tag: str) -> None:
        """Add a tag to a media file if not already present.

        Tags added by rules carry ``source='rule'`` so they can be cleaned
        up when a rule is disabled or deleted (see
        :meth:`cleanup_tags_for_rule`).
        """
        existing = await self._session.execute(
            select(MediaTag).where(
                MediaTag.media_file_id == media_file_id,
                MediaTag.name == tag,
                MediaTag.source == "rule",
            )
        )
        if existing.scalar_one_or_none() is not None:
            return
        self._session.add(
            MediaTag(media_file_id=media_file_id, name=tag, source="rule")
        )

    # ── Tag reversal on rule disable / delete ───────────────────
    async def cleanup_tags_for_rule(self, rule_id: str) -> int:
        """Remove rule-sourced tags this rule added that no other
        currently-enabled rule is contributing.

        Background: ``_upsert_tag`` writes every rule-added tag with
        ``source='rule'`` (NOT keyed on rule_id), so there's no direct
        "tag X came from rule Y" link in ``media_tags``. The audit
        trail that DOES carry that link is ``rule_evaluations`` —
        each row stores ``actions_summary.add_tags`` listing the tags
        the rule contributed on that match. We use that audit log to
        derive what to remove: for every (file, tag) pair this rule
        contributed, drop the MediaTag iff no other still-enabled
        rule's evaluation on the same file is also contributing it.

        Two callers, same semantics:
          * **Rule disabled** (PATCH ``enabled=false``): reverse the
            tagging immediately so the Files page reflects the new
            enabled-rule set within one request, rather than waiting
            for the next library re-evaluation.
          * **Rule deleted**: ``ON DELETE CASCADE`` on
            ``rule_evaluations.rule_id`` wipes the audit trail before
            we'd have a chance to read it, so call this method
            BEFORE removing the rule.

        Returns the number of MediaTag rows removed. Idempotent — a
        second call after the cleanup ran finds nothing to do and
        returns 0.
        """
        from sqlalchemy import delete as sa_delete

        # Collect (file_id, tag_name) pairs this rule contributed.
        # Rule evaluations are the only place the rule→tag link is
        # captured (MediaTag stores ``source='rule'`` without a rule
        # FK, so we can't query by rule_id on the tag table alone).
        my_evals = await self._session.execute(
            select(RuleEvaluation).where(RuleEvaluation.rule_id == rule_id)
        )
        contributions: dict[str, set[str]] = {}
        for ev in my_evals.scalars():
            tags = (ev.actions_summary or {}).get("add_tags") or []
            if tags:
                contributions.setdefault(ev.media_file_id, set()).update(
                    str(t) for t in tags if isinstance(t, str)
                )

        if not contributions:
            return 0

        # Single query for every other enabled rule's evaluation row
        # on the affected files — avoids one-round-trip-per-file on
        # bulk disables of a heavily-matched rule.
        file_ids = list(contributions.keys())
        backing_q = await self._session.execute(
            select(
                RuleEvaluation.media_file_id,
                RuleEvaluation.actions_summary,
            )
            .join(Rule, Rule.id == RuleEvaluation.rule_id)
            .where(
                RuleEvaluation.media_file_id.in_(file_ids),
                RuleEvaluation.rule_id != rule_id,
                Rule.enabled.is_(True),
            )
        )
        backed: dict[str, set[str]] = {}
        for file_id, summary in backing_q.all():
            tags = (summary or {}).get("add_tags") or []
            if tags:
                backed.setdefault(file_id, set()).update(
                    str(t) for t in tags if isinstance(t, str)
                )

        removed = 0
        for file_id, tag_names in contributions.items():
            to_remove = tag_names - backed.get(file_id, set())
            if not to_remove:
                continue
            result = await self._session.execute(
                sa_delete(MediaTag).where(
                    MediaTag.media_file_id == file_id,
                    MediaTag.name.in_(to_remove),
                    MediaTag.source == "rule",
                )
            )
            removed += int(result.rowcount or 0)

        log.info(
            "rules.cleanup_tags",
            rule_id=rule_id,
            files_touched=len(contributions),
            tags_removed=removed,
        )
        return removed
