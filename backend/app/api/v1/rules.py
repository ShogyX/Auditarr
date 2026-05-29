"""Rules router (``/api/v1/rules``)."""

from __future__ import annotations

from fastapi import APIRouter, Request, status
from pydantic import BaseModel, ValidationError as PydanticValidationError
from sqlalchemy import select

from app.api.auth_deps import AdminUser, CurrentUser
from app.api.dependencies import EventBusDep, RedisDep, RegistryDep, SessionDep
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models.rule import Rule
from app.rules.evaluator import EvaluationResult, evaluate
from app.rules.schema import (
    ARRAY_FIELDS,
    BOOL_FIELDS,
    BOOL_OPS,
    NUMERIC_FIELDS,
    NUMERIC_OPS,
    SEVERITY_LEVELS,
    SET_OPS,
    STRING_OPS,
    SUPPORTED_FIELDS,
    RuleDefinition,
)
from app.schemas.rule_suggestion import (
    AnalyzePlaybackRunResponse,
    RuleSuggestionRead,
    SuggestionDeployRequest,
    SuggestionDismissRequest,
)
from app.schemas.rules import (
    RuleCreate,
    RuleDryRunRequest,
    RuleDryRunResponse,
    RuleEvaluateAllLibrariesResponse,
    RuleEvaluateLibraryResponse,
    RuleEvaluateRuleResponse,
    RuleEvaluationFileRow,
    RuleEvaluationRead,
    RuleExportBundle,
    RuleExportEntry,
    RuleImportOutcome,
    RuleImportRequest,
    RuleImportResponse,
    RuleRead,
    RuleUpdate,
    RuleVocabularyAction,
    RuleVocabularyField,
    RuleVocabularyRead,
)
from app.services.repositories import (
    MediaRepository,
    RuleEvaluationRepository,
    RuleRepository,
)
from app.services.rules_service import RulesService

router = APIRouter(prefix="/rules", tags=["rules"])
log = get_logger("auditarr.api.rules", category="api")


def _validate_definition(definition: dict) -> RuleDefinition:
    try:
        return RuleDefinition.model_validate(definition)
    except PydanticValidationError as exc:
        # Pydantic embeds the underlying exception object in error['ctx'];
        # stringify it so the JSON error envelope can serialize cleanly.
        errors = []
        for err in exc.errors(include_url=False):
            entry = dict(err)
            if "ctx" in entry and isinstance(entry["ctx"], dict):
                entry["ctx"] = {
                    k: str(v) if isinstance(v, BaseException) else v
                    for k, v in entry["ctx"].items()
                }
            errors.append(entry)
        raise ValidationError(
            "Rule definition is invalid",
            details={"errors": errors},
        ) from exc


@router.get(
    "/vocabulary",
    response_model=RuleVocabularyRead,
    summary="Field, operator, and action vocabulary for the visual builder",
)
async def vocabulary(_user: CurrentUser) -> RuleVocabularyRead:
    """Stage 15: everything the visual rule builder needs in one call.

    The builder mounts this once and uses the response to render typed
    condition rows (a string field gets a text input + string ops; a
    numeric field gets a number input + numeric ops, etc.). Kept on a
    single endpoint rather than split per-type so the frontend never
    has to coordinate multiple loading states.
    """
    # Field display labels — turn ``video_codec`` into ``Video codec``
    # and special-case the ones that don't autoformat well.
    def _label(key: str) -> str:
        special = {
            "bitrate_kbps": "Bitrate (kbps)",
            "size_bytes": "Size (bytes)",
            "duration_seconds": "Duration (s)",
            "has_subtitles": "Has subtitles",
            "is_orphaned": "Orphaned",
        }
        if key in special:
            return special[key]
        return key.replace("_", " ").capitalize()

    def _type_for(key: str) -> str:
        if key in NUMERIC_FIELDS:
            return "numeric"
        if key in BOOL_FIELDS:
            return "bool"
        if key in ARRAY_FIELDS:
            return "array"
        return "string"

    # A handful of string fields have a finite known value set; surfacing
    # that lets the builder render a dropdown rather than a free-text
    # input. We hard-code the ones we know about; other strings stay
    # free-form.
    #
    # Stage 06 (v1.7) added ``vt_status`` to ``SUPPORTED_FIELDS`` with
    # a fixed literal value set (per addendum B.4); surface those
    # values here so the builder renders the right dropdown.
    from app.rules.schema import VT_STATUS_VALUES

    enums: dict[str, list[str]] = {
        "category": ["media", "subtitle", "image", "metadata", "junk", "unknown"],
        "vt_status": sorted(VT_STATUS_VALUES),
    }

    fields_out: list[RuleVocabularyField] = []
    for key in sorted(SUPPORTED_FIELDS):
        fields_out.append(
            RuleVocabularyField(
                key=key,
                label=_label(key),
                type=_type_for(key),
                enum=enums.get(key),
            )
        )

    ops_by_type: dict[str, list[str]] = {
        "numeric": sorted(NUMERIC_OPS),
        "string": sorted(STRING_OPS),
        "bool": sorted(BOOL_OPS),
        "array": sorted(SET_OPS),
    }

    actions_out = [
        RuleVocabularyAction(
            type="set_severity",
            label="Set severity",
            args_schema={
                "severity": {
                    "type": "string",
                    "enum": list(SEVERITY_LEVELS.keys()),
                    "required": True,
                }
            },
        ),
        RuleVocabularyAction(
            type="add_tag",
            label="Add tag",
            args_schema={
                "tag": {"type": "string", "minLength": 1, "maxLength": 64, "required": True}
            },
        ),
        RuleVocabularyAction(
            type="queue_optimization",
            label="Queue optimization",
            args_schema={
                "profile": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 64,
                    "required": True,
                    "hint": "Optimization profile name (configure under Optimization)",
                }
            },
        ),
        RuleVocabularyAction(
            type="notify",
            label="Notify",
            args_schema={
                "channel": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 64,
                    "required": True,
                    "hint": "Notification channel name (configure under Notifications)",
                },
                "message": {
                    "type": "string",
                    "maxLength": 512,
                    "required": False,
                },
                # Stage 06 (v1.7): optional notification throttle.
                # Per plan §352 + the schema's ``NotifyThrottle``
                # model: window_seconds >= 60, max_per_window >= 1.
                # The builder renders this as a collapsed "Throttle"
                # section that expands into two numeric inputs.
                "throttle": {
                    "type": "object",
                    "required": False,
                    "hint": (
                        "Cap deliveries to N per rolling window. "
                        "Beyond the cap, the rule emits "
                        "``rule.throttled`` and audit-logs one "
                        "summary entry per (rule, window)."
                    ),
                    "properties": {
                        "window_seconds": {
                            "type": "numeric",
                            "minimum": 60,
                            "required": True,
                            "hint": "Window length (≥ 60 seconds)",
                        },
                        "max_per_window": {
                            "type": "numeric",
                            "minimum": 1,
                            "required": True,
                            "hint": (
                                "Max notifications inside the window "
                                "(≥ 1; use 0 by disabling the rule)"
                            ),
                        },
                    },
                },
            },
        ),
        # Stage 9 (audit follow-up), updated Stage 05 (v1.7): Stage
        # 05 retired the Quarantine action entirely (Section A.0 —
        # "delete means delete") and dropped Delete's ``confirm``
        # flag. The Delete action is now unconditional; the
        # operator-supplied ``reason`` flows to the audit log entry
        # the service emits for every successful delete.
        RuleVocabularyAction(
            type="delete",
            label="Delete",
            args_schema={
                "reason": {
                    "type": "string",
                    "maxLength": 256,
                    "required": False,
                    "hint": (
                        "Optional human-readable reason recorded in "
                        "the audit log when the rule deletes a file. "
                        "Recommended so operators reviewing the audit "
                        "trail see WHY a file was removed."
                    ),
                },
            },
        ),
        # v1.9 Stage 4.6: VT lookup. No params today (the action
        # ``extra="forbid"``s any keys), but surfacing it in the
        # builder so the operator can pick it from the action
        # dropdown rather than hand-editing JSON.
        RuleVocabularyAction(
            type="vt_lookup",
            label="VirusTotal lookup",
            args_schema={},
        ),
        # v1.9 Stage 5.1: cross-integration search trigger.
        # ``target`` is an enum (sonarr / radarr / bazarr) so the
        # builder renders it as a select. ``integration_id`` is a
        # special string with a hint flagging it for the special
        # integration-picker treatment in the frontend; the
        # frontend filters its integration list by ``target``.
        RuleVocabularyAction(
            type="search_upstream",
            label="Search in upstream",
            args_schema={
                "target": {
                    "type": "string",
                    "enum": ["sonarr", "radarr", "bazarr"],
                    "required": True,
                    "hint": (
                        "Upstream service kind. The integration "
                        "picker below filters to enabled "
                        "integrations of this kind."
                    ),
                },
                "integration_id": {
                    "type": "string",
                    "required": True,
                    "format": "integration_picker",
                    "hint": (
                        "Pick which configured integration row "
                        "to call. Operators with multiple Sonarr "
                        "instances must pick one explicitly."
                    ),
                },
            },
        ),
    ]

    return RuleVocabularyRead(
        fields=fields_out,
        ops=ops_by_type,
        severities=list(SEVERITY_LEVELS.keys()),
        actions=actions_out,
        # Stage 06 (v1.7): rule-level flags the builder must
        # surface. Today only the destructive-action ack flag
        # (addendum A.0.1). Frontend renders it as a checkbox
        # whose visibility is gated by whether any action in
        # the rule's actions list is type=delete.
        rule_flags={
            "acknowledged_destructive": {
                "type": "bool",
                "label": "I understand this rule deletes files from disk.",
                "required_when": {"any_action_type": "delete"},
                "hint": (
                    "Auditarr's defensive layer for destructive rules. "
                    "A rule containing a 'delete' action will not save "
                    "without this acknowledgement. The flag is forbidden "
                    "on rules that don't contain a delete action."
                ),
            },
        },
    )


# ── Stage 16 Turn 2: rule suggestions ─────────────────────────
@router.get(
    "/suggestions",
    response_model=list[RuleSuggestionRead],
    summary="Pending data-driven rule suggestions",
)
async def list_suggestions(
    _user: CurrentUser,
    session: SessionDep,
) -> list[RuleSuggestionRead]:
    """The dashboard "Rule suggestions" card consumes this. Returns
    only ``status=pending`` suggestions ordered by confidence
    descending; deployed and dismissed entries are filtered out."""
    from app.services.repositories import RuleSuggestionRepository

    repo = RuleSuggestionRepository(session)
    rows = await repo.list_pending()
    return [RuleSuggestionRead.model_validate(r) for r in rows]


# v1.10 — AI provider usage summary. Surfaces per-integration
# call counts in the rolling 24h window vs the configured
# ``daily_call_budget``. Registered BEFORE the
# ``/suggestions/{suggestion_id}`` wildcard so the static path
# wins the FastAPI route match — otherwise ``ai-usage`` would
# be captured as a suggestion id and produce a 404.
@router.get(
    "/suggestions/ai-usage",
    summary="Per-integration AI call counts vs configured budget",
)
async def ai_usage_summary(
    _admin: AdminUser,
    session: SessionDep,
) -> dict[str, object]:
    """Returns one entry per enabled AI-provider integration with
    the count of AI suggestion calls in the last 24 hours, the
    configured daily budget, the remaining headroom, and whether
    the budget has been exceeded.

    The window is rolling-24h (not calendar-day). Operators with
    a calendar-day expectation see the same data; the difference
    only matters within 24h of a budget-exceeding burst.
    """
    from app.models.integration import Integration as _Integration
    from app.services.ai.suggestions import AISuggestionService
    from sqlalchemy import select

    integrations = (
        await session.execute(
            select(_Integration).where(
                _Integration.kind == "ai-provider"
            )
        )
    ).scalars().all()

    service = AISuggestionService(session=session)
    rows = []
    for ig in integrations:
        if not ig.enabled:
            continue
        rows.append(await service.usage_summary(ig))

    return {"integrations": rows}


# v1.9 Stage 9.2 — stale rule suggestions. Registered BEFORE the
# ``/suggestions/{suggestion_id}`` wildcard for the same reason
# as ``/suggestions/ai-usage`` above: otherwise FastAPI matches
# "stale" as a suggestion_id and the endpoint 404s.
@router.get(
    "/suggestions/stale",
    summary="Active rules that look stale (inactive or overzealous)",
)
async def list_stale_rule_suggestions(
    _user: CurrentUser,
    session: SessionDep,
) -> dict[str, object]:
    """v1.9 Stage 9.2 — rule-removal / severity-lowering hints.

    Surfaces two kinds of observations:

      * ``inactive`` — the rule was evaluated recently but
        matched zero files. Likely a candidate for
        disable / delete.
      * ``overzealous`` — the rule fires AND most observed
        playback in the analysis window was direct_play.
        Consider lowering severity rather than removing.

    Read-only: this endpoint returns observations only. The
    operator decides what to do via the existing rule edit /
    delete surfaces."""
    from app.services.playback.stale_rule_analyzer import StaleRuleAnalyzer

    analyzer = StaleRuleAnalyzer(session=session)
    outcome = await analyzer.analyze()
    return {
        "suggestions": [s.to_dict() for s in outcome.suggestions],
        "rules_examined": outcome.rules_examined,
    }


@router.get(
    "/suggestions/{suggestion_id}",
    response_model=RuleSuggestionRead,
    summary="Suggestion detail (used by the review modal)",
)
async def get_suggestion(
    suggestion_id: str,
    _user: CurrentUser,
    session: SessionDep,
) -> RuleSuggestionRead:
    from app.services.repositories import RuleSuggestionRepository

    suggestion = await RuleSuggestionRepository(session).get(suggestion_id)
    if suggestion is None:
        raise NotFoundError(
            "Suggestion not found", details={"id": suggestion_id}
        )
    return RuleSuggestionRead.model_validate(suggestion)


@router.post(
    "/suggestions/{suggestion_id}/deploy",
    response_model=RuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Deploy a suggestion as a real rule",
)
async def deploy_suggestion(
    suggestion_id: str,
    body: SuggestionDeployRequest,
    _admin: AdminUser,
    session: SessionDep,
) -> RuleRead:
    """Create a :class:`Rule` from a suggestion's definition and mark
    the suggestion as deployed. The operator may pass overrides for
    name / description / priority / enabled, plus a tweaked
    ``definition`` JSON if they edited it in the visual builder."""
    from app.services.repositories import (
        RuleRepository,
        RuleSuggestionRepository,
    )

    suggestions = RuleSuggestionRepository(session)
    rules = RuleRepository(session)

    suggestion = await suggestions.get(suggestion_id)
    if suggestion is None:
        raise NotFoundError(
            "Suggestion not found", details={"id": suggestion_id}
        )
    if suggestion.status != "pending":
        raise ConflictError(
            f"Suggestion is {suggestion.status}, cannot deploy",
            details={"id": suggestion_id, "status": suggestion.status},
        )

    # Validate any overridden definition against the rule schema.
    final_definition = body.definition or suggestion.definition
    _validate_definition(final_definition)

    rule_name = body.name or suggestion.name
    # Suggestions may share names with each other (e.g. two HEVC
    # suggestions) — defensively ensure uniqueness.
    if await rules.get_by_name(rule_name):
        rule_name = f"{rule_name} ({_dt_now_short()})"

    # v1.10 — tag rules deployed from proactive suggestions as
    # ``proactive_manual`` so the auto-approval cap counter (which
    # only counts ``proactive_auto``) doesn't include them, AND so
    # dashboards can distinguish operator-vetted proactive rules
    # from arbitrary manual rules. Heuristics produced by the
    # proactive engine all start with ``proactive_``.
    if suggestion.heuristic.startswith("proactive_"):
        rule_origin = "proactive_manual"
    else:
        rule_origin = "manual"

    rule = Rule(
        name=rule_name,
        description=body.description
        or f"Deployed from suggestion ({suggestion.heuristic})",
        enabled=body.enabled if body.enabled is not None else True,
        priority=body.priority if body.priority is not None else 100,
        definition=final_definition,
        origin=rule_origin,
    )
    await rules.add(rule)

    suggestion.status = "deployed"
    suggestion.deployed_rule_id = rule.id
    suggestion.deployed_at = _dt_utcnow()

    await session.commit()
    return RuleRead.model_validate(rule)


@router.post(
    "/suggestions/{suggestion_id}/dismiss",
    response_model=RuleSuggestionRead,
    summary="Dismiss a suggestion (sticky for 30 days)",
)
async def dismiss_suggestion(
    suggestion_id: str,
    body: SuggestionDismissRequest,
    _admin: AdminUser,
    session: SessionDep,
) -> RuleSuggestionRead:
    from app.services.repositories import RuleSuggestionRepository

    suggestions = RuleSuggestionRepository(session)
    suggestion = await suggestions.get(suggestion_id)
    if suggestion is None:
        raise NotFoundError(
            "Suggestion not found", details={"id": suggestion_id}
        )
    if suggestion.status == "deployed":
        raise ConflictError(
            "Suggestion already deployed", details={"id": suggestion_id}
        )
    suggestion.status = "dismissed"
    suggestion.dismissed_at = _dt_utcnow()
    suggestion.dismissed_reason = body.reason
    await session.commit()
    return RuleSuggestionRead.model_validate(suggestion)


@router.post(
    "/analyze-playback/run",
    response_model=AnalyzePlaybackRunResponse,
    summary="Run the playback analyzer right now (admin)",
)
async def run_analyzer(
    _admin: AdminUser,
    session: SessionDep,
) -> AnalyzePlaybackRunResponse:
    """Manual trigger for the analyzer that the cron normally runs
    daily. Useful for debugging fresh installs and for the smoke test
    that runs after setting up playback telemetry."""
    from app.services.playback import PlaybackAnalyzer

    analyzer = PlaybackAnalyzer(session=session)
    outcome = await analyzer.analyze()
    return AnalyzePlaybackRunResponse(
        examined_events=outcome.examined_events,
        candidates_generated=outcome.candidates_generated,
        suggestions_created=outcome.suggestions_created,
        skipped_deduped=outcome.skipped_deduped,
        skipped_dismissed=outcome.skipped_dismissed,
        skipped_deployed=outcome.skipped_deployed,
        skipped_redundant=outcome.skipped_redundant,
        skipped_too_few_events=outcome.skipped_too_few_events,
        # Stage 09 (plan §482) — surface the count split so the
        # recommendation card shows the true total and a
        # path-mapping hint when applicable.
        examined_events_total=outcome.examined_events_total,
        examined_events_resolved=outcome.examined_events_resolved,
        examined_events_unresolved=outcome.examined_events_unresolved,
    )


def _dt_utcnow():
    from app.utils.datetime import utcnow

    return utcnow()


def _dt_now_short() -> str:
    from app.utils.datetime import utcnow

    return utcnow().strftime("%Y%m%d-%H%M%S")


@router.get("", response_model=list[RuleRead], summary="List rules")
async def list_rules(
    _user: CurrentUser,
    session: SessionDep,
    is_builtin: bool | None = None,
) -> list[RuleRead]:
    """List rules, optionally filtered by origin.

    Stage 29 ``is_builtin`` filter:
      - ``None`` (default): return everything (custom + builtin)
      - ``True``: only builtins — used by the "Built-in" tab
      - ``False``: only custom — used by the "Custom" tab
    """
    rules = await RuleRepository(session).list_all()
    if is_builtin is not None:
        rules = [r for r in rules if r.is_builtin == is_builtin]
    return [RuleRead.model_validate(r) for r in rules]


@router.post(
    "",
    response_model=RuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a rule",
)
async def create_rule(
    body: RuleCreate, _admin: AdminUser, session: SessionDep
) -> RuleRead:
    _validate_definition(body.definition)
    repo = RuleRepository(session)
    if await repo.get_by_name(body.name):
        raise ConflictError("A rule with that name already exists")
    rule = Rule(
        name=body.name,
        description=body.description,
        enabled=body.enabled,
        priority=body.priority,
        definition=body.definition,
    )
    await repo.add(rule)
    return RuleRead.model_validate(rule)


# ── v1.10 — proactive engine + operator context ─────────────
# These routes are registered BEFORE ``/{rule_id}`` so the
# literal ``/operator-context`` path isn't shadowed by the
# path-param route (FastAPI matches routes in registration
# order; ``/{rule_id}`` would otherwise treat
# ``operator-context`` as a rule_id).


class OperatorContextRead(BaseModel):
    """Read-side shape of the singleton operator context."""

    max_upload_mbps: int | None = None
    transcoder_hw: str | None = None
    transcoder_hw_model: str | None = None
    concurrent_users_avg: int | None = None
    auto_approve_suggestions: bool = False
    auto_approve_routing_target: str = "in_process"
    auto_approve_max_concurrent_items: int = 2
    ai_system_prompt: str | None = None
    ai_extra_context: str | None = None
    known_clients: list[dict] = []
    last_analyzed_at: str | None = None


# Maximum length for operator-supplied AI prompt text. Hard
# cap because the prompt is sent on every AI call and pasted
# megabytes would blow the model's context + the cost budget.
_AI_PROMPT_MAX_LENGTH = 8192

# Columns that are NOT NULL on the OperatorContext table — a
# payload that sends ``null`` for any of these is rejected
# (clearing them via PATCH would crash the commit). Nullable
# columns can be cleared with an explicit ``null``.
_NOT_NULL_PATCH_FIELDS = frozenset(
    {
        "auto_approve_suggestions",
        "auto_approve_routing_target",
        "auto_approve_max_concurrent_items",
    }
)

_VALID_ROUTING_TARGETS = frozenset(
    {"in_process", "plex", "tdarr", "jellyfin"}
)


class OperatorContextPatch(BaseModel):
    """Patch shape — every field optional; unset fields preserve
    the current value. ``known_clients`` is auto-derived from the
    proactive engine and intentionally not patchable.

    ``null`` is honored only on truly-nullable fields. Sending
    ``{"auto_approve_suggestions": null}`` (or any other field in
    :data:`_NOT_NULL_PATCH_FIELDS`) is rejected with 422 — the
    underlying column is NOT NULL and the commit would otherwise
    crash with IntegrityError.
    """

    max_upload_mbps: int | None = None
    transcoder_hw: str | None = None
    transcoder_hw_model: str | None = None
    concurrent_users_avg: int | None = None
    auto_approve_suggestions: bool | None = None
    auto_approve_routing_target: str | None = None
    auto_approve_max_concurrent_items: int | None = None
    ai_system_prompt: str | None = None
    ai_extra_context: str | None = None


def _opctx_to_read(opctx) -> OperatorContextRead:
    return OperatorContextRead(
        max_upload_mbps=opctx.max_upload_mbps,
        transcoder_hw=opctx.transcoder_hw,
        transcoder_hw_model=opctx.transcoder_hw_model,
        concurrent_users_avg=opctx.concurrent_users_avg,
        auto_approve_suggestions=opctx.auto_approve_suggestions,
        auto_approve_routing_target=opctx.auto_approve_routing_target,
        auto_approve_max_concurrent_items=(
            opctx.auto_approve_max_concurrent_items
        ),
        ai_system_prompt=opctx.ai_system_prompt,
        ai_extra_context=opctx.ai_extra_context,
        known_clients=list(opctx.known_clients or []),
        last_analyzed_at=(
            opctx.last_analyzed_at.isoformat()
            if opctx.last_analyzed_at
            else None
        ),
    )


async def _get_or_create_operator_context(session):
    """Fetch the singleton row, race-safely creating it if the
    seed migration didn't run (test schemas). Uses INSERT ... ON
    CONFLICT semantics by catching the IntegrityError from a
    concurrent first-request inserter rather than relying on
    SELECT-then-INSERT (which races)."""
    from sqlalchemy.exc import IntegrityError

    from app.models.operator_context import (
        DEFAULT_OPERATOR_CONTEXT_ID,
        OperatorContext,
    )

    opctx = await session.scalar(
        select(OperatorContext).where(
            OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
        )
    )
    if opctx is not None:
        return opctx
    opctx = OperatorContext(id=DEFAULT_OPERATOR_CONTEXT_ID)
    session.add(opctx)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
    return opctx


@router.get(
    "/operator-context",
    response_model=OperatorContextRead,
    summary="Read the operator-supplied server context",
)
async def get_operator_context(
    _user: CurrentUser,
    session: SessionDep,
) -> OperatorContextRead:
    """v1.10 — return the singleton operator context. The row is
    seeded by migration 0033 on a real install; we still lazy-
    create it here for in-memory test schemas that never ran the
    migration."""
    opctx = await _get_or_create_operator_context(session)
    return _opctx_to_read(opctx)


@router.patch(
    "/operator-context",
    response_model=OperatorContextRead,
    summary="Update operator-supplied server specs / AI prompt / auto-approval",
)
async def patch_operator_context(
    body: OperatorContextPatch,
    _admin: AdminUser,
    session: SessionDep,
) -> OperatorContextRead:
    """v1.10 — admin-only operator context updates.

    Rejects payloads that attempt to null-out NOT NULL columns
    (``auto_approve_*``) and validates ``auto_approve_routing_target``
    against the known set. AI prompt fields are length-capped
    (sent on every AI call — unbounded prompts would blow the
    model context + cost budget).
    """
    updates = body.model_dump(exclude_unset=True)

    for field_name in _NOT_NULL_PATCH_FIELDS:
        if field_name in updates and updates[field_name] is None:
            raise ValidationError(
                f"{field_name} cannot be cleared (column is NOT NULL)",
                details={"field": field_name},
            )

    if (
        "auto_approve_routing_target" in updates
        and updates["auto_approve_routing_target"]
        not in _VALID_ROUTING_TARGETS
    ):
        raise ValidationError(
            "Unsupported auto-approval routing target",
            details={
                "value": updates["auto_approve_routing_target"],
                "allowed": sorted(_VALID_ROUTING_TARGETS),
            },
        )
    if (
        "auto_approve_max_concurrent_items" in updates
        and updates["auto_approve_max_concurrent_items"] < 1
    ):
        raise ValidationError(
            "auto_approve_max_concurrent_items must be >= 1",
            details={
                "value": updates["auto_approve_max_concurrent_items"],
            },
        )
    for prompt_field in ("ai_system_prompt", "ai_extra_context"):
        val = updates.get(prompt_field)
        if val is not None and len(val) > _AI_PROMPT_MAX_LENGTH:
            raise ValidationError(
                f"{prompt_field} exceeds {_AI_PROMPT_MAX_LENGTH} characters",
                details={
                    "field": prompt_field,
                    "length": len(val),
                    "max": _AI_PROMPT_MAX_LENGTH,
                },
            )

    opctx = await _get_or_create_operator_context(session)
    for field_name, value in updates.items():
        setattr(opctx, field_name, value)
    await session.commit()
    await session.refresh(opctx)
    return _opctx_to_read(opctx)


@router.post(
    "/suggestions/proactive-run",
    summary="Run the proactive engine + auto-deploy eligible suggestions",
)
async def run_proactive_pipeline(
    _admin: AdminUser,
    session: SessionDep,
) -> dict[str, object]:
    """v1.10 — admin-only on-demand trigger for the proactive
    suggestion engine + auto-approval pipeline."""
    from app.services.proactive import ProactiveAutoApprovalService

    svc = ProactiveAutoApprovalService(session=session)
    result = await svc.run_once()
    return {
        "suggestions_generated": result.suggestions_generated,
        "suggestions_persisted": result.suggestions_persisted,
        "suggestions_skipped_existing": (
            result.suggestions_skipped_existing
        ),
        "suggestions_skipped_dismissal": (
            result.suggestions_skipped_dismissal
        ),
        "rules_auto_deployed": result.rules_auto_deployed,
        "rules_blocked_by_concurrency_cap": (
            result.rules_blocked_by_concurrency_cap
        ),
        "rules_blocked_by_per_run_cap": (
            result.rules_blocked_by_per_run_cap
        ),
        "auto_approve_active": result.auto_approve_active,
        "deployed_rule_names": result.deployed_rule_names,
    }


@router.get("/{rule_id}", response_model=RuleRead, summary="Get a rule")
async def get_rule(
    rule_id: str, _user: CurrentUser, session: SessionDep
) -> RuleRead:
    rule = await RuleRepository(session).get(rule_id)
    if rule is None:
        raise NotFoundError("Rule not found")
    return RuleRead.model_validate(rule)


@router.patch("/{rule_id}", response_model=RuleRead, summary="Update a rule")
async def update_rule(
    rule_id: str,
    body: RuleUpdate,
    _admin: AdminUser,
    session: SessionDep,
) -> RuleRead:
    repo = RuleRepository(session)
    rule = await repo.get(rule_id)
    if rule is None:
        raise NotFoundError("Rule not found")

    # Stage 29: built-in rules are codebase-owned. Operators can
    # toggle ``enabled`` and adjust ``priority`` (per-installation
    # tuning), but cannot rename, edit the body, or change the
    # description. Any attempt to touch the codebase-owned fields
    # returns 422 with a clear message; the rest of the patch is
    # rejected wholesale rather than partially applied so the
    # operator can correct the request and retry.
    if rule.is_builtin:
        forbidden_fields = []
        if body.name is not None and body.name != rule.name:
            forbidden_fields.append("name")
        if (
            body.description is not None
            and body.description != rule.description
        ):
            forbidden_fields.append("description")
        if body.definition is not None:
            forbidden_fields.append("definition")
        if forbidden_fields:
            raise ValidationError(
                "Cannot edit built-in rule fields: "
                + ", ".join(forbidden_fields)
                + ". Duplicate the rule to create a writable custom copy.",
                details={"forbidden_fields": forbidden_fields},
            )

    if body.definition is not None:
        _validate_definition(body.definition)
        rule.definition = body.definition
    if body.name is not None:
        rule.name = body.name
    if body.description is not None:
        rule.description = body.description
    enable_transition: bool | None = None
    if body.enabled is not None:
        # Capture the transition so we can run the rule's tag
        # cleanup AFTER the row is flushed — cleanup_tags_for_rule
        # joins on ``rules.enabled`` to figure out which other
        # rules are still backing each tag, so the row needs to
        # show the new enabled state before the cleanup runs.
        if rule.enabled and not body.enabled:
            enable_transition = False
        elif not rule.enabled and body.enabled:
            enable_transition = True
        rule.enabled = body.enabled
    if body.priority is not None:
        rule.priority = body.priority
    await session.flush()

    if enable_transition is False:
        # Rule just flipped enabled→disabled. Reverse its tagging
        # so the Files page reflects the new enabled-rule set
        # immediately, rather than waiting for the next library
        # re-evaluation to drift the tag set back.
        svc = RulesService(session=session)
        # Capture the set of files this rule actually matched BEFORE
        # the cleanup so the severity recompute below knows which
        # rows to refresh. We can do this in one query since the
        # ``rule_evaluations`` audit table stores the link.
        from sqlalchemy import select as _select

        from app.models.rule_evaluation import RuleEvaluation

        affected_files = [
            r[0]
            for r in (
                await session.execute(
                    _select(RuleEvaluation.media_file_id)
                    .where(RuleEvaluation.rule_id == rule.id)
                    .distinct()
                )
            ).all()
        ]
        await svc.cleanup_tags_for_rule(rule.id)
        # v1.11 fix — also recompute severity for every file the rule
        # used to match. Before this, ``MediaFile.severity`` kept the
        # disabled rule's contribution forever; an operator who
        # disabled "Very high bitrate (>40 Mbps)" still saw matching
        # files painted as ``info`` until a library scan + re-eval
        # touched them. The recompute walks only the affected rows
        # and re-aggregates from the rule_evaluations of
        # currently-enabled rules, so the drop is instant + cheap.
        if affected_files:
            await svc.recompute_severity_from_evaluations(affected_files)
        await session.flush()
        await session.commit()
        log.info(
            "rules.disabled_severity_recomputed",
            rule_id=rule.id,
            affected_files=len(affected_files),
        )

    elif enable_transition is True:
        # Rule just flipped disabled→enabled. Any existing
        # ``rule_evaluations`` rows for this rule were ignored by the
        # severity aggregation while it was disabled; now they
        # contribute again. Recompute so files immediately reflect
        # the rule without waiting for "Evaluate all". Tags are
        # re-added on the next evaluate_files pass — they live in
        # ``media_tags`` keyed by name + source, and there's no easy
        # way to know which were "the rule's tags" without re-running
        # the predicate. The severity recompute is the high-impact
        # half; tag drift is reconciled at the next per-file eval.
        from sqlalchemy import select as _select

        from app.models.rule_evaluation import RuleEvaluation

        affected_files = [
            r[0]
            for r in (
                await session.execute(
                    _select(RuleEvaluation.media_file_id)
                    .where(RuleEvaluation.rule_id == rule.id)
                    .distinct()
                )
            ).all()
        ]
        if affected_files:
            await RulesService(
                session=session
            ).recompute_severity_from_evaluations(affected_files)
            await session.flush()
            await session.commit()
            log.info(
                "rules.enabled_severity_recomputed",
                rule_id=rule.id,
                affected_files=len(affected_files),
            )

    return RuleRead.model_validate(rule)


@router.delete(
    "/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a rule (and its evaluation history)",
)
async def delete_rule(
    rule_id: str, _admin: AdminUser, session: SessionDep
) -> None:
    repo = RuleRepository(session)
    rule = await repo.get(rule_id)
    if rule is None:
        raise NotFoundError("Rule not found")
    # Stage 29: built-in rules can't be deleted — they'd come back
    # on the next startup anyway. The operator-facing answer is
    # "disable it" via PATCH /enabled=false.
    if rule.is_builtin:
        raise ValidationError(
            "Cannot delete a built-in rule. Disable it instead.",
            details={"rule_id": rule_id, "rule_name": rule.name},
        )
    # Reverse the rule's tagging BEFORE deleting the row.
    # ``rule_evaluations.rule_id`` has ``ON DELETE CASCADE`` — the
    # join cleanup_tags_for_rule relies on would be wiped out the
    # moment we delete the rule, leaving rule-sourced tags
    # orphaned on every previously-matched file. Running it first
    # mirrors the disable path: tags only stick around when some
    # OTHER enabled rule is still backing them.
    await RulesService(session=session).cleanup_tags_for_rule(rule.id)
    await repo.delete(rule)


@router.get(
    "/{rule_id}/evaluations",
    response_model=list[RuleEvaluationRead],
    summary="Recent evaluation matches for this rule",
)
async def list_rule_evaluations(
    rule_id: str,
    _user: CurrentUser,
    session: SessionDep,
    limit: int = 50,
) -> list[RuleEvaluationRead]:
    repo = RuleEvaluationRepository(session)
    return [
        RuleEvaluationRead.model_validate(row)
        for row in await repo.list_for_rule(rule_id, limit=limit)
    ]


@router.get(
    "/{rule_id}/matched-files",
    response_model=list[RuleEvaluationFileRow],
    summary="Stage 14b: files this rule has matched, with path joined",
)
async def list_rule_matched_files(
    rule_id: str,
    _user: CurrentUser,
    session: SessionDep,
    limit: int = 200,
) -> list[RuleEvaluationFileRow]:
    """Stage 14b (audit follow-up): backs the per-rule "Matched
    files" tab in the rule editor. Returns a lightweight, file-
    joined row per evaluation — enough to render filename + severity
    in a table and click-through to the Files page drawer.

    Returns 404 when the rule does not exist; an empty array when
    the rule exists but has zero evaluations (distinct cases — the
    UI handles them differently)."""
    rule = await RuleRepository(session).get(rule_id)
    if rule is None:
        raise NotFoundError("Rule not found")
    repo = RuleEvaluationRepository(session)
    summaries = await repo.list_for_rule_with_files(rule_id, limit=limit)
    return [RuleEvaluationFileRow.model_validate(s) for s in summaries]


@router.post(
    "/dry-run",
    response_model=RuleDryRunResponse,
    summary="Evaluate a candidate rule definition against an existing file",
)
async def dry_run(
    body: RuleDryRunRequest,
    _user: CurrentUser,
    session: SessionDep,
) -> RuleDryRunResponse:
    definition = _validate_definition(body.definition)
    media = await MediaRepository(session).get(body.media_file_id)
    if media is None:
        raise NotFoundError("Media file not found")
    service = RulesService(session=session)
    eval_input = await service.build_input(media)
    result: EvaluationResult = evaluate(definition, eval_input)
    return RuleDryRunResponse(
        matched=result.matched,
        severity=result.severity,
        severity_rank=result.severity_rank,
        add_tags=result.add_tags,
        queue_optimizations=result.queue_optimizations,
    )


@router.post(
    "/libraries/{library_id}/evaluate",
    response_model=RuleEvaluateLibraryResponse,
    summary="Re-evaluate every file in a library against all enabled rules",
)
async def evaluate_library(
    library_id: str,
    _admin: AdminUser,
    session: SessionDep,
    bus: EventBusDep,
    registry: RegistryDep,
) -> RuleEvaluateLibraryResponse:
    service = RulesService(session=session, event_bus=bus, registry=registry)
    count = await service.evaluate_library(library_id)
    return RuleEvaluateLibraryResponse(
        library_id=library_id, files_evaluated=count
    )


@router.post(
    "/libraries/evaluate-all",
    response_model=RuleEvaluateAllLibrariesResponse,
    summary="Re-evaluate every file in every library against all enabled rules",
)
async def evaluate_all_libraries(
    _admin: AdminUser,
    redis: RedisDep,
    session: SessionDep,
) -> RuleEvaluateAllLibrariesResponse:
    """v1.11 follow-up — enqueues an arq job instead of running
    inline.

    Pre-fix this handler blocked the HTTP request thread for the
    full evaluation run. On a 100k-file install with N libraries
    each driving Sonarr/Radarr metadata fetches per file, the
    walk can take ~minutes to ~hours — well past every default
    browser / proxy timeout. The UI's "Evaluate all libraries"
    button never saw a 200; it timed out and the operator
    assumed the trigger broke.

    The work continued server-side in those cases (the request
    was disconnected but the eval thread kept going), so the
    operator also couldn't safely re-click without spawning a
    second concurrent run that hammered the same Sonarr/Radarr
    APIs.

    Now we enqueue the existing ``evaluate_all_libraries``
    catalogue job (worker side), return immediately with the
    arq job id, and let the UI poll the latest JobRun (filtered
    by ``job_kind=evaluate_all_libraries``) for progress.

    v1.11.1 — three changes here:

      1. **Wider dedupe window.** Pre-fix the ``_job_id`` keyed
         off ``time() // 60`` (minute buckets), so two clicks in
         adjacent minutes spawned two concurrent runs that raced
         on ``uq_rule_eval_file_rule`` and threw IntegrityErrors
         mid-pass. Bumping to a 10-minute bucket gives the runner
         a realistic completion window before a second click can
         trigger a fresh job.

      2. **Pre-flight 409 when a run is active.** If the live
         install already has a ``running`` evaluate_all JobRun,
         short-circuit with a 409 + ``active_run_id`` so the UI
         can attach to the existing run's progress stream rather
         than queue a no-op redundant click. The worker also
         enforces this defensively (see jobs.py) but failing fast
         at the API saves a worker round-trip.
    """
    import time as _time

    from sqlalchemy import select

    from app.models.job_run import JobRun

    # 409 if there's already a running pass — surface the active
    # run id so the UI can immediately switch to its progress
    # stream.
    active = (
        await session.execute(
            select(JobRun)
            .where(
                JobRun.job_kind == "evaluate_all_libraries",
                JobRun.status == "running",
            )
            .order_by(JobRun.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if active is not None:
        raise ConflictError(
            (
                "An evaluate-all-libraries run is already in progress; "
                "watch it complete (or cancel from the Automation Runs "
                "history) before queueing another."
            ),
            details={"active_run_id": active.id, "job_kind": active.job_kind},
        )

    # 10-minute dedupe bucket — covers typical "one operator,
    # impatient re-click" patterns on libraries that take several
    # minutes to walk. Two genuine concurrent operators 11 minutes
    # apart still serialise via the JobRun.status check above.
    dedupe_id = f"evaluate-all-libraries:{int(_time.time() // 600)}"
    job_id = await redis.enqueue(
        "run_catalogue_job",
        job_kind="evaluate_all_libraries",
        args={},
        trigger="manual",
        _job_id=dedupe_id,
    )
    # The eval counts come from the worker's JobRun.result as the
    # run progresses — see ``GET /automation/runs?job_kind=
    # evaluate_all_libraries&limit=1`` for the live progress
    # snapshot.
    return RuleEvaluateAllLibrariesResponse(
        libraries_evaluated=0,
        files_evaluated=0,
        job_id=job_id,
    )


# v1.9 OP-15 — targeted re-evaluation of a single rule across
# every library.
@router.post(
    "/{rule_id}/evaluate-now",
    response_model=RuleEvaluateRuleResponse,
    summary="Re-evaluate this specific rule against every file in every library",
)
async def evaluate_rule_now(
    rule_id: str,
    _admin: AdminUser,
    session: SessionDep,
    bus: EventBusDep,
    registry: RegistryDep,
) -> RuleEvaluateRuleResponse:
    """v1.9 OP-15 — operator-facing "fire this rule now" trigger.

    Use case: operator creates or edits a rule (especially one
    with a ``vt_lookup`` or ``search_upstream`` action) and wants
    to see it fire against existing library files immediately,
    without running the full all-rules evaluation. Targeted: just
    this one rule, just the files it would match.

    Returns the total file count examined across all libraries —
    the actual match count is visible via the rule's
    ``last_match_count`` field after the call returns.

    Errors:
      * 404 — rule not found
      * 400 — rule is disabled or has an invalid definition
    """
    service = RulesService(session=session, event_bus=bus, registry=registry)
    try:
        count = await service.evaluate_rule(rule_id)
    except ValueError as exc:
        msg = str(exc)
        if "not found" in msg.lower():
            raise NotFoundError(msg) from exc
        raise ValidationError(msg) from exc
    return RuleEvaluateRuleResponse(
        rule_id=rule_id, files_evaluated=count
    )


# ── Stage 24: duplicate / export / import ─────────────────────


@router.post(
    "/{rule_id}/duplicate",
    response_model=RuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Duplicate an existing rule",
)
async def duplicate_rule(
    rule_id: str,
    _admin: AdminUser,
    session: SessionDep,
) -> RuleRead:
    """Create a copy of an existing rule with a guaranteed-unique
    name. The copy is created disabled so it can be reviewed before
    becoming live — duplicating to immediately diverge from the
    original is the only reason an operator does this, and shipping
    the divergent rule in enabled state without inspection would be
    the failure mode we want to prevent. The original is untouched.
    """
    repo = RuleRepository(session)
    rule = await repo.get(rule_id)
    if rule is None:
        raise NotFoundError("Rule not found", details={"id": rule_id})

    # Build a copy name that doesn't collide. The naive "{name} (copy)"
    # collides when duplicating twice; cycle through " (copy 2)", "...3"
    # until we find a free slot. Bounded loop because Rule.name is
    # CHAR(120); we cap at 99 attempts to avoid a runaway in pathological
    # cases (operator already has "Foo (copy)" through "Foo (copy 98)").
    base = rule.name
    candidate = f"{base} (copy)"
    n = 2
    while await repo.get_by_name(candidate):
        candidate = f"{base} (copy {n})"
        n += 1
        if n > 100:
            # Bail with a timestamp suffix rather than loop forever.
            candidate = f"{base} (copy {_dt_now_short()})"
            break

    copy = Rule(
        name=candidate,
        description=rule.description,
        # Copies start disabled — see docstring.
        enabled=False,
        priority=rule.priority,
        definition=rule.definition,
        # Stage 29: duplication always produces a writable custom
        # rule, even when duplicating a builtin. That's the
        # "duplicate as custom rule" UX — the operator wanted a
        # divergent version, and divergence requires editability.
        is_builtin=False,
    )
    await repo.add(copy)
    await session.commit()
    return RuleRead.model_validate(copy)


@router.get(
    "/bundle/export",
    response_model=RuleExportBundle,
    summary="Export every rule as a portable bundle",
)
async def export_rules(
    _user: CurrentUser,
    session: SessionDep,
    include_builtins: bool = False,
) -> RuleExportBundle:
    """Returns every rule's definition in a content-addressable
    bundle. Volatile state (id, timestamps, evaluation counters) is
    excluded so two instances importing the same bundle land identical
    rules. Non-admin readable — exports are typically used to seed a
    second instance or to back up the configuration, neither of which
    requires admin gating to perform.

    Stage 29: built-in rules are excluded from the export by
    default. Every Auditarr installation has the same builtins
    seeded at startup, so re-importing them would just generate
    collision noise. Pass ``include_builtins=true`` to include them
    anyway (useful for diffing one installation's customized state
    against the codebase defaults).
    """
    rules = await RuleRepository(session).list_all()
    if not include_builtins:
        rules = [r for r in rules if not r.is_builtin]
    entries = [
        RuleExportEntry(
            name=r.name,
            description=r.description,
            enabled=r.enabled,
            priority=r.priority,
            definition=r.definition,
        )
        for r in rules
    ]
    return RuleExportBundle(
        version="1",
        exported_at=_dt_utcnow(),
        rules=entries,
    )


@router.post(
    "/bundle/import",
    response_model=RuleImportResponse,
    summary="Import a rule bundle with conflict resolution",
)
async def import_rules(
    body: RuleImportRequest,
    _admin: AdminUser,
    session: SessionDep,
) -> RuleImportResponse:
    """Import rules from an :class:`RuleExportBundle`. Each entry is
    validated against the rule schema; entries with invalid
    definitions are reported in the outcomes list with
    ``action="error"`` rather than blowing up the whole import — the
    operator can fix the offenders in the source bundle and re-run.

    Bundle version is checked against the supported set. We accept
    only ``version="1"`` today; future bumps may broaden this.
    """
    if body.bundle.version != "1":
        raise ValidationError(
            f"Unsupported bundle version {body.bundle.version!r}; "
            "this server reads version '1'",
        )

    repo = RuleRepository(session)
    outcomes: list[RuleImportOutcome] = []
    created = skipped = renamed = overwritten = errors = 0

    # Track names we mint during this import so a single bundle that
    # repeats a name doesn't collide with itself.
    minted_names: set[str] = set()

    for entry in body.bundle.rules:
        # Validate the definition up front. A bundle that mixes good
        # and bad entries should still import the good ones.
        try:
            _validate_definition(entry.definition)
        except ValidationError as exc:
            outcomes.append(
                RuleImportOutcome(
                    name=entry.name,
                    final_name=entry.name,
                    action="error",
                    error=exc.message,
                )
            )
            errors += 1
            continue

        existing = await repo.get_by_name(entry.name)
        if existing is None and entry.name not in minted_names:
            # No collision — straight create.
            rule = Rule(
                name=entry.name,
                description=entry.description,
                enabled=entry.enabled,
                priority=entry.priority,
                definition=entry.definition,
            )
            await repo.add(rule)
            minted_names.add(entry.name)
            outcomes.append(
                RuleImportOutcome(
                    name=entry.name,
                    final_name=entry.name,
                    action="created",
                    rule_id=rule.id,
                )
            )
            created += 1
            continue

        # Collision. Strategy decides what happens next.
        if body.on_conflict == "skip":
            outcomes.append(
                RuleImportOutcome(
                    name=entry.name,
                    final_name=entry.name,
                    action="skipped",
                    rule_id=existing.id if existing else None,
                )
            )
            skipped += 1
        elif body.on_conflict == "overwrite":
            # Existing must be in the DB (not just freshly-minted in
            # this batch) to actually overwrite; otherwise we'd be
            # mutating the in-memory rule we just created and the
            # operator's mental model would break.
            if existing is None:
                # Minted-this-batch collision under overwrite → treat
                # as rename to avoid clobbering the prior entry.
                resolved = await _next_available_name(
                    entry.name, minted_names, repo
                )
                rule = Rule(
                    name=resolved,
                    description=entry.description,
                    enabled=entry.enabled,
                    priority=entry.priority,
                    definition=entry.definition,
                )
                await repo.add(rule)
                minted_names.add(resolved)
                outcomes.append(
                    RuleImportOutcome(
                        name=entry.name,
                        final_name=resolved,
                        action="renamed",
                        rule_id=rule.id,
                    )
                )
                renamed += 1
            else:
                # Stage 29: never overwrite a builtin via import.
                # The codebase owns the canonical definition; an
                # operator-supplied overwrite would be transient
                # (next startup re-seeds). Surface as a skip with
                # a clear action so the import report tells the
                # operator what happened.
                if existing.is_builtin:
                    outcomes.append(
                        RuleImportOutcome(
                            name=entry.name,
                            final_name=entry.name,
                            action="skipped",
                            rule_id=existing.id,
                            error=(
                                "Cannot overwrite a built-in rule. "
                                "Duplicate the builtin first if you need a custom variant."
                            ),
                        )
                    )
                    skipped += 1
                    continue
                existing.description = entry.description
                existing.enabled = entry.enabled
                existing.priority = entry.priority
                existing.definition = entry.definition
                outcomes.append(
                    RuleImportOutcome(
                        name=entry.name,
                        final_name=entry.name,
                        action="overwritten",
                        rule_id=existing.id,
                    )
                )
                overwritten += 1
        else:  # rename
            resolved = await _next_available_name(
                entry.name, minted_names, repo
            )
            rule = Rule(
                name=resolved,
                description=entry.description,
                enabled=entry.enabled,
                priority=entry.priority,
                definition=entry.definition,
            )
            await repo.add(rule)
            minted_names.add(resolved)
            outcomes.append(
                RuleImportOutcome(
                    name=entry.name,
                    final_name=resolved,
                    action="renamed",
                    rule_id=rule.id,
                )
            )
            renamed += 1

    await session.commit()
    return RuleImportResponse(
        created=created,
        skipped=skipped,
        renamed=renamed,
        overwritten=overwritten,
        errors=errors,
        outcomes=outcomes,
    )


async def _next_available_name(
    base: str, minted: set[str], repo: RuleRepository
) -> str:
    """Find the next ``base (n)`` not used in the DB and not minted in
    the current import batch. Mirrors the duplicate-rule loop with the
    same 100-attempt cap + timestamp bail."""
    n = 2
    candidate = f"{base} (imported)"
    if candidate not in minted and await repo.get_by_name(candidate) is None:
        return candidate
    while True:
        candidate = f"{base} (imported {n})"
        if candidate not in minted and await repo.get_by_name(candidate) is None:
            return candidate
        n += 1
        if n > 100:
            return f"{base} (imported {_dt_now_short()})"


# ── v1.9 Stage 9.3 — AI suggestion generator ────────────────────


class AIGenerateRequest(BaseModel):
    """Optional body for the AI suggestion endpoint. When
    ``provider_integration_id`` is unset, the service picks the
    first enabled ``ai_provider`` Integration."""

    provider_integration_id: str | None = None


@router.post(
    "/suggestions/ai-generate",
    summary="Ask the configured AI provider to propose new rules",
)
async def ai_generate_suggestions(
    request: Request,
    _admin: AdminUser,
    session: SessionDep,
    body: AIGenerateRequest | None = None,
) -> dict[str, object]:
    """v1.9 Stage 9.3 — admin-only endpoint that triggers the AI
    suggestion generator.

    Returns a structured outcome:
      * ``suggestions_created`` — int, count of new RuleSuggestion
        rows persisted.
      * ``candidates_received`` — int, raw proposals from the AI
        before validation.
      * ``candidates_rejected`` — int, proposals that failed
        ``RuleDefinition.model_validate``.
      * ``budget_exceeded`` — bool, True when the integration's
        ``daily_call_budget`` was already used up. In that case
        no HTTP call was made.
      * ``provider_kind`` / ``provider_integration_id`` — which
        provider was used.
      * ``error`` — string when the provider call failed.

    Configuration errors (no provider configured, integration
    missing ``provider_kind``) raise 422 so the UI gets a clear
    "fix your setup" signal rather than a 200 with an empty
    counts dict.

    Provider-runtime errors still surface as 200 with ``error``
    set: the request reached our service correctly; only the
    downstream AI hand-off failed.

    Rate-limited (admin-only, but a compromised admin token or a
    runaway script would otherwise burn the AI provider budget in
    seconds — the limit is the same per-IP counter used by the
    auth endpoints).
    """
    from app.security.rate_limit import get_rate_limiter
    from app.services.ai.suggestions import AISuggestionService

    await get_rate_limiter().check(request, "ai_generate")

    service = AISuggestionService(session=session)
    result = await service.generate(
        provider_integration_id=(
            body.provider_integration_id if body else None
        ),
    )
    # Distinguish "config not ready" from "AI provider misbehaved".
    # When ``provider_kind`` never got resolved AND counts are zero,
    # we never reached the provider — it's a config error the
    # operator must fix, not a transient AI hiccup.
    if (
        result.error
        and result.provider_kind is None
        and result.candidates_received == 0
        and result.suggestions_created == 0
    ):
        raise ValidationError(
            result.error,
            details={
                "provider_integration_id": result.provider_integration_id,
            },
        )
    return {
        "suggestions_created": result.suggestions_created,
        "candidates_received": result.candidates_received,
        "candidates_rejected": result.candidates_rejected,
        "budget_exceeded": result.budget_exceeded,
        "provider_kind": result.provider_kind,
        "provider_integration_id": result.provider_integration_id,
        "error": result.error,
    }


# NOTE: the v1.10 operator-context + proactive-run routes used
# to live here but were moved ABOVE the ``/{rule_id}`` path-param
# routes (around line 628) so the literal ``/operator-context``
# path isn't shadowed.
