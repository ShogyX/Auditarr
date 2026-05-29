"""Rule-redundancy detection.

Both the built-in suggestion engines (the playback analyzer + the
proactive engine) and the AI suggestion service should avoid
recommending a rule the operator already has. We can't compare raw
JSON — two rules are "the same" even if their conditions are listed in a
different order, their ``in`` value lists are permuted, or their actions
are reordered. So we reduce a :class:`~app.rules.schema.RuleDefinition`
to a canonical *signature* (a stable string) and treat two rules with
the same signature as redundant.

The signature intentionally ignores cosmetic, non-behavioural fields
(rule name / description / priority / enabled / the
``acknowledged_destructive`` flag): those don't change *what* the rule
does, so a suggestion that only differs in name is still redundant.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def _canon_value(value: Any) -> Any:
    """Order-independent canonical form of a condition value, so
    ``in: [hevc, x265]`` and ``in: [x265, hevc]`` compare equal."""
    if isinstance(value, list):
        canon = [_canon_value(v) for v in value]
        canon.sort(key=lambda v: json.dumps(v, sort_keys=True, default=str))
        return canon
    return value


def _canon_match(node: Any) -> Any:
    """Recursively canonicalize a match block. ``all`` / ``any`` child
    lists are sorted so condition order doesn't affect the signature."""
    if not isinstance(node, dict):
        return None
    if "all" in node:
        kids = [_canon_match(m) for m in (node.get("all") or [])]
        kids = [k for k in kids if k is not None]
        kids.sort(key=lambda k: json.dumps(k, sort_keys=True, default=str))
        return {"all": kids}
    if "any" in node:
        kids = [_canon_match(m) for m in (node.get("any") or [])]
        kids = [k for k in kids if k is not None]
        kids.sort(key=lambda k: json.dumps(k, sort_keys=True, default=str))
        return {"any": kids}
    # Leaf condition.
    return {
        "field": node.get("field"),
        "op": node.get("op"),
        "value": _canon_value(node.get("value")),
    }


def _canon_action(action: Any) -> str | None:
    """Canonical JSON for a single action (sorted keys)."""
    if not isinstance(action, dict):
        return None
    return json.dumps(action, sort_keys=True, default=str)


def rule_signature(definition: Any) -> str | None:
    """Canonical behavioural signature of a rule definition, or ``None``
    when the definition is malformed (no match / no actions).

    Two definitions share a signature iff they match the same condition
    (ignoring condition/value ordering) and apply the same set of
    actions (ignoring action ordering)."""
    if not isinstance(definition, dict):
        return None
    match = definition.get("match")
    actions = definition.get("actions")
    if match is None or not isinstance(actions, list) or not actions:
        return None
    canon_actions = [a for a in (_canon_action(a) for a in actions) if a]
    canon_actions.sort()
    payload = {"match": _canon_match(match), "actions": canon_actions}
    return json.dumps(payload, sort_keys=True, default=str)


async def load_existing_rule_signatures(session: AsyncSession) -> set[str]:
    """Signatures of every rule already in the rules table (enabled or
    not — an operator who has a rule, even disabled, shouldn't be
    re-pitched the same rule as a brand-new suggestion)."""
    from app.models.rule import Rule

    rows = (await session.execute(select(Rule))).scalars().all()
    sigs: set[str] = set()
    for row in rows:
        sig = rule_signature(row.definition)
        if sig is not None:
            sigs.add(sig)
    return sigs


__all__ = ["rule_signature", "load_existing_rule_signatures"]
