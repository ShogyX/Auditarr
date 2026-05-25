"""Rule templates router (``/api/v1/rule-templates``) — v1.9 Stage 4.4.

Templates are reference-quality rule bodies shipped by the
codebase. Operators see them in a new Rules-page tab and click
"Use template" to create a normal operator-owned ``Rule`` row
seeded from the template's definition.

Endpoints:
  * ``GET /api/v1/rule-templates``                  list all
  * ``POST /api/v1/rule-templates/{id}/use``        create Rule
  * ``POST /api/v1/rule-templates/reseed``          admin re-seed

Both list and use endpoints require an authenticated user. The list
endpoint is read-only and harmless; the use-endpoint creates a Rule
and is therefore admin-gated to mirror the existing
``POST /api/v1/rules`` authorization (rules.py).

v1.10 — the list response carries per-template usage status so the
Templates tab can render an Enabled / Disabled / Customized badge
without a second round-trip per row. See ``_usage_for_template``
below for the divergence-detection contract.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.auth_deps import AdminUser, CurrentUser
from app.api.dependencies import SessionDep
from app.core.exceptions import NotFoundError
from app.models.rule import Rule
from app.schemas.rules import RuleRead
from app.services.repositories import RuleTemplateRepository

router = APIRouter(prefix="/rule-templates", tags=["rules"])


# ── Divergence detection ─────────────────────────────────────
#
# A Rule created from a template is treated as "still matching" the
# template when the operator's edits are limited to the allow-list:
#
#   * ``rule.name``                  — renames are always allowed
#   * ``set_severity.severity``      — change the severity an action
#                                      applies (e.g. "warn" → "high")
#   * ``add_tag.tag``                — change the tag string an action
#                                      applies (e.g. "transcode" → "review")
#
# Anything else — added/removed conditions, added/removed actions,
# different action types, changed match operands — counts as
# structural divergence. The badge then shows "Customized" instead of
# "Enabled" / "Disabled" so the operator can tell at a glance that
# their copy has drifted from the shipped template.
#
# The implementation: normalise both definitions by stripping the
# allow-listed fields, then compare. Operating on copies — never
# mutate the source dicts because they're sourced straight from the
# ORM.

# Action types that allow the operator to customise the noted field.
_SEVERITY_ALLOWED_KEYS: tuple[str, ...] = ("severity",)
_TAG_ALLOWED_KEYS: tuple[str, ...] = ("tag",)


def _normalise_actions(actions: list[Any]) -> list[Any]:
    """Strip allow-listed fields from each action so the comparison
    treats severity / tag changes as equivalent.

    Non-action entries (anything that isn't a dict, or actions
    without a ``type`` key) pass through unchanged — the comparison
    then naturally returns "diverged" if either side has malformed
    actions that the other doesn't.
    """
    out: list[Any] = []
    for a in actions:
        if not isinstance(a, dict):
            out.append(a)
            continue
        act_type = a.get("type")
        if act_type == "set_severity":
            out.append(
                {k: v for k, v in a.items() if k not in _SEVERITY_ALLOWED_KEYS}
            )
        elif act_type == "add_tag":
            out.append(
                {k: v for k, v in a.items() if k not in _TAG_ALLOWED_KEYS}
            )
        else:
            out.append(a)
    return out


def _normalise_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``definition`` with the customisation
    allow-list zeroed out so structural comparison treats name /
    severity / tag edits as no-ops."""
    norm = dict(definition)
    actions = norm.get("actions")
    if isinstance(actions, list):
        norm["actions"] = _normalise_actions(actions)
    return norm


def _is_diverged(
    template_definition: dict[str, Any],
    rule_definition: dict[str, Any],
) -> bool:
    """True iff the rule's body has drifted from the template's
    body beyond the allow-list (name + severity + tag edits)."""
    return _normalise_definition(template_definition) != _normalise_definition(
        rule_definition
    )


# ── Schemas ──────────────────────────────────────────────────


class TemplateUsageRead(BaseModel):
    """Per-template "in active use?" status.

    ``None`` everywhere means "no rule was created from this
    template" — the badge surface stays blank. When ``rule_id`` is
    set, ``enabled`` and ``diverged`` tell the UI which badge to
    render (Enabled / Disabled / Customized)."""

    rule_id: str | None = None
    rule_name: str | None = None
    enabled: bool | None = None
    diverged: bool | None = None


class RuleTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    priority: int
    definition: dict[str, Any]
    seeded_at: _dt.datetime
    created_at: _dt.datetime
    updated_at: _dt.datetime
    # v1.10 — usage status for the Templates tab badge. Defaults to
    # an empty record so a frontend that ignores the field still
    # parses the response. ``default_factory`` (not ``default=``)
    # because the value is a mutable Pydantic model — sharing one
    # instance across rows would leak state on any code path that
    # mutates it after model_validate.
    usage: TemplateUsageRead = Field(default_factory=TemplateUsageRead)


async def _usage_for_templates(
    session: Any, template_ids: list[str]
) -> dict[str, TemplateUsageRead]:
    """Bulk-load the Rule rows linked to the given templates.

    Returns a map keyed by template_id. If multiple rules link to
    the same template (operator clicked "Use template" twice), the
    enabled one wins; tied on enabled, the most-recently-updated
    wins. The Templates tab cares about "is this template
    contributing to evaluation right now", so an enabled copy is
    the more useful answer."""
    if not template_ids:
        return {}
    rows = (
        await session.execute(
            select(Rule).where(Rule.template_id.in_(template_ids))
        )
    ).scalars().all()
    by_template: dict[str, list[Rule]] = {}
    for rule in rows:
        if rule.template_id is None:
            continue
        by_template.setdefault(rule.template_id, []).append(rule)
    out: dict[str, TemplateUsageRead] = {}
    for tid, rules in by_template.items():
        rules.sort(
            key=lambda r: (
                not r.enabled,
                -(r.updated_at.timestamp() if r.updated_at else 0),
            )
        )
        primary = rules[0]
        out[tid] = TemplateUsageRead(
            rule_id=primary.id,
            rule_name=primary.name,
            enabled=primary.enabled,
            diverged=False,  # set below once we have the template body
        )
    return out


@router.get(
    "",
    response_model=list[RuleTemplateRead],
    summary="List all rule templates",
)
async def list_templates(
    _user: CurrentUser,
    session: SessionDep,
) -> list[RuleTemplateRead]:
    """Return every shipped template, ordered by priority asc.

    Read-only — operators don't author templates; the codebase is
    the source of truth. The Templates tab on the Rules page calls
    this endpoint to render the list of "starting points" the
    operator can clone."""
    repo = RuleTemplateRepository(session)
    rows = await repo.list_all()

    # Bulk-load usage links once. The divergence check is per-row
    # and runs in Python over the already-loaded definitions, so
    # no extra round-trips.
    usage = await _usage_for_templates(session, [row.id for row in rows])
    # Resolve divergence by reading back the Rule body for any
    # template that has a usage link. The repo lookup loaded the
    # Rule rows once already, so re-issue a small targeted SELECT
    # keyed on the primary rule ids we just resolved.
    rule_ids = [
        u.rule_id for u in usage.values() if u.rule_id is not None
    ]
    rules_by_id: dict[str, Rule] = {}
    if rule_ids:
        for rule in (
            await session.execute(
                select(Rule).where(Rule.id.in_(rule_ids))
            )
        ).scalars():
            rules_by_id[rule.id] = rule

    out: list[RuleTemplateRead] = []
    for row in rows:
        u = usage.get(row.id, TemplateUsageRead())
        if u.rule_id is not None:
            linked_rule = rules_by_id.get(u.rule_id)
            if linked_rule is not None:
                u = TemplateUsageRead(
                    rule_id=u.rule_id,
                    rule_name=u.rule_name,
                    enabled=u.enabled,
                    diverged=_is_diverged(
                        row.definition, linked_rule.definition
                    ),
                )
        out.append(
            RuleTemplateRead(
                id=row.id,
                name=row.name,
                description=row.description,
                priority=row.priority,
                definition=row.definition,
                seeded_at=row.seeded_at,
                created_at=row.created_at,
                updated_at=row.updated_at,
                usage=u,
            )
        )
    return out


@router.post(
    "/{template_id}/use",
    response_model=RuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Rule from a template",
)
async def use_template(
    template_id: str,
    _admin: AdminUser,
    session: SessionDep,
) -> RuleRead:
    """Create a normal operator-owned ``Rule`` row from the
    template's body.

    Naming: the new Rule starts with the template's name verbatim.
    If a Rule with that name already exists, we append " (copy)" /
    " (copy 2)" / etc. until unique — so an operator who clicks
    "Use template" twice ends up with two distinct rows rather
    than a 409 conflict that loses the gesture.

    Other fields: ``description`` and ``definition`` copy
    verbatim; ``priority`` copies the template's suggested value;
    ``enabled`` defaults to True (operator just expressed intent
    by clicking Use); ``is_builtin`` is False (operator owns the
    copy and can edit it freely); ``template_id`` is stamped to
    the source template so the Templates tab can render the
    "Enabled / Disabled / Customized" badge without guessing the
    relationship by name.
    """
    repo = RuleTemplateRepository(session)
    template = await repo.get_by_id(template_id)
    if template is None:
        raise NotFoundError(f"Rule template {template_id!r} not found")

    # Find a unique name. The base case (no collision) doesn't
    # touch the database beyond the one already-done get; the
    # collision case re-queries with appended suffixes.
    base_name = template.name
    candidate = base_name
    suffix = 1
    while True:
        existing = (
            await session.execute(
                select(Rule.id).where(Rule.name == candidate).limit(1)
            )
        ).scalar_one_or_none()
        if existing is None:
            break
        suffix += 1
        candidate = (
            f"{base_name} (copy)"
            if suffix == 2
            else f"{base_name} (copy {suffix - 1})"
        )

    rule = Rule(
        name=candidate,
        description=template.description,
        enabled=True,
        priority=template.priority,
        definition=template.definition,
        is_builtin=False,
        template_id=template.id,
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return RuleRead.model_validate(rule)


# ── v1.9 audit fix (OP-6) — operator-triggered re-seed ──────────


@router.post(
    "/reseed",
    summary="Re-seed built-in templates (admin)",
)
async def reseed_templates(
    _admin: AdminUser,
    session: SessionDep,
) -> dict[str, object]:
    """v1.9 audit fix (OP-6) — operators can manually trigger the
    built-in template seed.

    Templates are seeded on every app startup, but operators
    upgrading from a pre-v1.9 install whose migration didn't
    run, or who manually emptied the rule_templates table, can
    use this endpoint to force a re-seed without restarting the
    service.

    Returns the standard seed stats:
      * ``inserted``  — newly added rows
      * ``refreshed`` — existing rows whose body was updated
      * ``unchanged`` — existing rows already matching
      * ``removed``   — v1.10 sweep result — stale templates whose
        names no longer appear in BUILTIN_RULES were dropped on
        this call. Surfaces the 284-vs-137 cleanup explicitly so
        operators see what the re-seed pruned.
      * ``total_after`` — total templates after the operation,
        for the UI's confirmation banner.
    """
    from app.rules.builtin import register_builtin_templates

    stats = await register_builtin_templates(session)
    repo = RuleTemplateRepository(session)
    rows = await repo.list_all()
    return {
        **stats,
        "total_after": len(rows),
    }
