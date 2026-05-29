"""Proactive auto-approval pipeline (v1.10).

Glues :class:`~app.services.proactive.engine.ProactiveSuggestionEngine`
to the persisted ``rule_suggestions`` table, and — when the operator
has opted in via :class:`~app.models.operator_context.OperatorContext.
auto_approve_suggestions` — promotes eligible suggestions straight to
:class:`~app.models.rule.Rule` rows.

Two stages:

1. **Persist.** Every heuristic suggestion that doesn't collide with
   an existing ``rule_suggestions`` row (by ``dedup_key``) is inserted
   as ``status="pending"``. Recent dismissals are respected via
   :meth:`RuleSuggestionRepository.has_recent_dismissal`.

2. **Auto-approve (opt-in).** When the operator has flipped the
   switch, persisted suggestions with
   ``ProactiveSuggestion.eligible_for_auto_approve = True`` and a
   ``status="pending"`` row are promoted to real Rules — capped by
   ``OperatorContext.auto_approve_max_concurrent_items`` so the
   operator's review queue is never flooded by a runaway look-ahead
   binge.

The ``eligible_for_auto_approve`` flag is encoded into the persisted
suggestion's ``evidence`` JSON (``evidence["auto_approve_eligible"] =
True``). Adding a dedicated column would require another Alembic
migration; encoding in the evidence dict keeps the schema stable and
the gating query a single JSON lookup.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.operator_context import (
    DEFAULT_OPERATOR_CONTEXT_ID,
    OperatorContext,
)
from app.models.rule import Rule
from app.models.rule_suggestion import RuleSuggestion
from app.rules.redundancy import (
    load_existing_rule_signatures,
    rule_signature,
)
from app.services.proactive.engine import (
    ProactiveSuggestion,
    ProactiveSuggestionEngine,
)
from app.services.repositories.rule_suggestion import (
    RuleSuggestionRepository,
)
from app.utils.datetime import utcnow

log = get_logger("auditarr.proactive.auto_approval", category="rules")


# Cap on auto-approved rules promoted in a single ``run_once`` call.
# Independent of ``auto_approve_max_concurrent_items`` (which gates
# *outstanding* auto-approved rules across runs) — this exists so a
# single run can't promote 20 suggestions in one tick even if the
# operator's queue is empty.
AUTO_APPROVE_PER_RUN_CAP = 3


@dataclass(slots=True)
class AutoApprovalResult:
    """Surface returned to the API / scheduler so the operator's
    activity log shows what the proactive tick actually did."""

    suggestions_generated: int = 0
    suggestions_persisted: int = 0
    suggestions_skipped_existing: int = 0
    suggestions_skipped_dismissal: int = 0
    # Skipped because the operator already has an equivalent rule.
    suggestions_skipped_redundant: int = 0
    rules_auto_deployed: int = 0
    # Two distinct reasons a promotable suggestion didn't get a Rule:
    # ``concurrency_cap`` counts those blocked because the per-operator
    # ceiling ``auto_approve_max_concurrent_items`` is already reached;
    # ``per_run_cap`` counts those blocked because this single tick
    # hit ``AUTO_APPROVE_PER_RUN_CAP``. Separating them prevents the
    # operator-facing metric from conflating two different signals.
    rules_blocked_by_concurrency_cap: int = 0
    rules_blocked_by_per_run_cap: int = 0
    auto_approve_active: bool = False
    deployed_rule_names: list[str] = field(default_factory=list)


class ProactiveAutoApprovalService:
    """Runs one tick of the proactive pipeline.

    A caller is the API endpoint POST ``/api/proactive/run`` for an
    on-demand trigger; the scheduled arq tick wraps the same entry
    point so manual + scheduled runs share behaviour.
    """

    def __init__(self, *, session: AsyncSession) -> None:
        self._session = session
        self._repo = RuleSuggestionRepository(session)

    async def run_once(self) -> AutoApprovalResult:
        """Run the engine, persist suggestions, optionally auto-approve.

        Idempotent: re-running inside the dismissal sticky window
        won't resurface a dismissed suggestion, and already-persisted
        dedup_keys are skipped (no UNIQUE-constraint races).

        Wraps the body in a try/except that rolls back on any
        exception so a runtime error in mid-tick can't leave the
        session in a half-committed state for the next caller (the
        API-side `POST /suggestions/proactive-run` shares the
        request-scoped session — without an explicit rollback an
        unhandled exception would poison the rest of the request).
        """
        try:
            return await self._run_once_inner()
        except Exception:
            await self._session.rollback()
            raise

    async def _run_once_inner(self) -> AutoApprovalResult:
        result = AutoApprovalResult()

        operator_ctx = await self._load_operator_context_locked()
        result.auto_approve_active = bool(
            operator_ctx.auto_approve_suggestions
        )

        engine = ProactiveSuggestionEngine(
            session=self._session, operator_context=operator_ctx
        )
        suggestions, ctx = await engine.generate()
        result.suggestions_generated = len(suggestions)

        # Persist the known_clients snapshot so the dashboard renders
        # without re-querying. The row is locked above via
        # ``_load_operator_context_locked`` so the AI service can't
        # race against us on the same singleton.
        operator_ctx.known_clients = [
            c.to_known_clients_entry() for c in ctx.clients
        ]
        operator_ctx.last_analyzed_at = utcnow()
        await self._session.flush()

        # Stage 1: persist. Don't recommend a rule the operator already
        # has — skip any suggestion whose match + actions equal an
        # existing rule's (loaded once per tick).
        existing_rule_sigs = await load_existing_rule_signatures(self._session)
        persisted: list[tuple[RuleSuggestion, ProactiveSuggestion]] = []
        for proactive in suggestions:
            sig = rule_signature(proactive.definition)
            if sig is not None and sig in existing_rule_sigs:
                result.suggestions_skipped_redundant += 1
                continue
            existing = await self._repo.get_by_dedup_key(proactive.dedup_key)
            if existing is not None:
                result.suggestions_skipped_existing += 1
                continue
            if await self._repo.has_recent_dismissal(proactive.dedup_key):
                result.suggestions_skipped_dismissal += 1
                continue
            evidence = dict(proactive.evidence)
            evidence["auto_approve_eligible"] = (
                proactive.eligible_for_auto_approve
            )
            row = RuleSuggestion(
                name=proactive.name,
                definition=proactive.definition,
                heuristic=proactive.heuristic,
                evidence=evidence,
                files_affected=int(proactive.files_affected or 0),
                est_runtime_s=None,
                confidence=float(proactive.confidence),
                dedup_key=proactive.dedup_key,
                status="pending",
            )
            await self._repo.add(row)
            result.suggestions_persisted += 1
            persisted.append((row, proactive))

        # Stage 2: auto-approve (opt-in only).
        if operator_ctx.auto_approve_suggestions:
            await self._auto_deploy(
                operator_ctx=operator_ctx,
                persisted=persisted,
                result=result,
            )

        await self._session.commit()
        log.info(
            "proactive.auto_approval.tick",
            generated=result.suggestions_generated,
            persisted=result.suggestions_persisted,
            skipped_existing=result.suggestions_skipped_existing,
            skipped_dismissal=result.suggestions_skipped_dismissal,
            skipped_redundant=result.suggestions_skipped_redundant,
            auto_deployed=result.rules_auto_deployed,
            blocked_by_concurrency_cap=result.rules_blocked_by_concurrency_cap,
            blocked_by_per_run_cap=result.rules_blocked_by_per_run_cap,
            auto_approve_active=result.auto_approve_active,
        )
        return result

    async def _auto_deploy(
        self,
        *,
        operator_ctx: OperatorContext,
        persisted: list[tuple[RuleSuggestion, ProactiveSuggestion]],
        result: AutoApprovalResult,
    ) -> None:
        """Promote eligible newly-persisted suggestions to Rule rows.

        Capped two ways:
          * ``OperatorContext.auto_approve_max_concurrent_items``
            counts already-deployed auto-approval rules currently
            enabled. We refuse to add more while the cap is reached.
          * ``AUTO_APPROVE_PER_RUN_CAP`` further caps how many we
            promote in a single tick so a burst of new clients
            doesn't translate into a wall of new rules.

        Each auto-deployed rule is named with a stable ``Proactive:``
        prefix so the operator can grep the rules list and dismiss /
        disable the auto-deployed ones in bulk if they regret
        opting in.
        """
        cap_value = operator_ctx.auto_approve_max_concurrent_items
        cap = cap_value if cap_value is not None and cap_value > 0 else 2
        existing_count = await self._count_auto_deployed_rules()
        promotable = [
            (row, proactive)
            for (row, proactive) in persisted
            if proactive.eligible_for_auto_approve
        ]
        if not promotable:
            return

        room = max(0, cap - existing_count)
        if room <= 0:
            result.rules_blocked_by_concurrency_cap += len(promotable)
            log.info(
                "proactive.auto_approval.cap_reached",
                cap=cap,
                existing=existing_count,
                pending=len(promotable),
            )
            return

        # The two caps are different signals; attribute each
        # blocked suggestion to the cap that's binding for it.
        concurrency_limit = room
        per_run_limit = AUTO_APPROVE_PER_RUN_CAP
        limit = min(concurrency_limit, per_run_limit)
        for row, proactive in promotable[:limit]:
            rule = await self._deploy_rule(row, proactive)
            row.status = "deployed"
            row.deployed_rule_id = rule.id
            row.deployed_at = utcnow()
            result.rules_auto_deployed += 1
            result.deployed_rule_names.append(rule.name)

        leftover = len(promotable) - limit
        if leftover > 0:
            # If the per-run cap is tighter than the concurrency cap,
            # the binding limit is per-run; otherwise concurrency.
            if per_run_limit < concurrency_limit:
                result.rules_blocked_by_per_run_cap += leftover
            else:
                result.rules_blocked_by_concurrency_cap += leftover

    async def _deploy_rule(
        self,
        suggestion: RuleSuggestion,
        proactive: ProactiveSuggestion,
    ) -> Rule:
        """Materialize a suggestion as a Rule row. Naming: prefixed
        ``Proactive:`` so the rules list groups them and the
        operator can find them at a glance.

        Collision handling: if a rule with the proposed name already
        exists, append a short timestamp suffix. Suggestion dedup
        already protects against re-promoting the same heuristic;
        the name collision path mainly catches manual edits / the
        operator having pre-named one of their own.
        """
        base_name = f"Proactive: {proactive.name}"[:120]
        name = base_name
        suffix = 0
        while await self._rule_name_exists(name):
            suffix += 1
            stamp = utcnow().strftime("%H%M%S")
            name = f"{base_name[:110]}-{stamp}{suffix}"[:120]

        rule = Rule(
            name=name,
            description=(
                "Auto-deployed by Auditarr's proactive engine via the "
                f"{proactive.heuristic} heuristic. The operator opted "
                "in to auto-approval; disable this rule to stop it from "
                "running."
            ),
            enabled=True,
            priority=200,
            definition=proactive.definition,
            is_builtin=False,
            origin="proactive_auto",
        )
        self._session.add(rule)
        await self._session.flush()
        return rule

    async def _rule_name_exists(self, name: str) -> bool:
        existing = await self._session.scalar(
            select(Rule.id).where(Rule.name == name).limit(1)
        )
        return existing is not None

    async def _count_auto_deployed_rules(self) -> int:
        """How many enabled auto-deployed proactive rules are
        currently live? Counts the dedicated ``origin`` column
        rather than guessing from the rule name — manual deploys
        of proactive suggestions don't add the ``Proactive:``
        prefix, so a name-based count would let them bypass the cap.
        """
        count = await self._session.scalar(
            select(func.count())
            .select_from(Rule)
            .where(
                Rule.enabled.is_(True),
                Rule.origin == "proactive_auto",
            )
        )
        return int(count or 0)

    async def _load_operator_context_locked(self) -> OperatorContext:
        """Load + ``SELECT ... FOR UPDATE`` the singleton row.

        Both this service and ``AISuggestionService`` overwrite
        ``OperatorContext.known_clients``. Without a lock, two
        concurrent invocations (cron tick + on-demand AI generate)
        would race on the singleton. ``with_for_update`` on Postgres
        serializes them; on SQLite (used only by tests) the call is
        a no-op so tests continue to pass.
        """
        from sqlalchemy import select as _select

        opctx = await self._session.scalar(
            _select(OperatorContext)
            .where(OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID)
            .with_for_update()
        )
        if opctx is None:
            # Singleton missing — race-safely insert. Migration 0033
            # seeds it; this branch covers the empty-test-schema case.
            opctx = OperatorContext(id=DEFAULT_OPERATOR_CONTEXT_ID)
            self._session.add(opctx)
            await self._session.flush()
        return opctx


__all__ = [
    "AutoApprovalResult",
    "ProactiveAutoApprovalService",
    "AUTO_APPROVE_PER_RUN_CAP",
]
