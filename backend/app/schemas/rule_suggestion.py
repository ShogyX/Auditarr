"""Rule suggestion schemas (Stage 16 Turn 2)."""

from __future__ import annotations

import datetime as _dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field


class RuleSuggestionRead(BaseModel):
    """One pending or historical suggestion returned to the frontend.

    The ``heuristic`` column encodes provenance — built-in engine
    heuristics are named ``proactive_*`` while the AI suggestion
    service stamps ``ai_<provider>``. Rather than make the frontend
    string-match that prefix, we expose first-class ``source`` /
    ``source_label`` / ``ai_*`` / ``rationale`` fields below so the UI
    can label every suggestion's origin consistently.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    definition: dict[str, Any]
    heuristic: str
    evidence: dict[str, Any]
    files_affected: int
    est_runtime_s: int | None
    confidence: float
    dedup_key: str
    status: str
    deployed_rule_id: str | None
    deployed_at: _dt.datetime | None
    dismissed_at: _dt.datetime | None
    dismissed_reason: str | None
    created_at: _dt.datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def source(self) -> Literal["ai", "builtin"]:
        """Where the suggestion came from. AI suggestions stamp
        ``ai_<provider>``; everything else is the deterministic
        built-in engine."""
        return "ai" if self.heuristic.startswith("ai_") else "builtin"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ai_provider(self) -> str | None:
        """The provider kind (``ollama``, ``openai``, …) for AI
        suggestions; ``None`` for built-in ones."""
        if self.source != "ai":
            return None
        provider = self.evidence.get("provider_kind")
        if provider:
            return str(provider)
        # Fall back to the heuristic suffix: ``ai_ollama`` → ``ollama``.
        suffix = self.heuristic[len("ai_") :]
        return suffix or None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ai_model(self) -> str | None:
        """The concrete model name the AI proposal was generated
        with (e.g. ``qwen2.5-coder:14b``), when recorded."""
        if self.source != "ai":
            return None
        model = self.evidence.get("model")
        return str(model) if model else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def source_label(self) -> str:
        """Short human label for the source chip, e.g. ``AI · ollama``
        or ``Built-in engine``."""
        if self.source == "ai":
            provider = self.ai_provider
            return f"AI · {provider}" if provider else "AI"
        return "Built-in engine"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def rationale(self) -> str | None:
        """The one-line "why" behind the suggestion. AI proposals
        carry the model's own ``rationale``; built-in heuristics that
        populate an ``evidence['rationale']`` surface it here too."""
        rationale = self.evidence.get("rationale")
        text = str(rationale).strip() if rationale else ""
        return text or None


class SuggestionDeployRequest(BaseModel):
    """Optional patch applied to the definition before it's saved as
    a rule. The frontend opens the visual builder pre-populated with
    the suggestion's definition; if the operator edits it, they post
    the modified version here. ``name`` lets the operator rename the
    rule away from the analyzer's default phrasing."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=256)
    description: str | None = Field(default=None, max_length=1024)
    priority: int | None = Field(default=None, ge=0, le=10_000)
    enabled: bool | None = None
    definition: dict[str, Any] | None = None


class SuggestionDismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=1024)


class AnalyzePlaybackRunResponse(BaseModel):
    examined_events: int
    candidates_generated: int
    suggestions_created: int
    skipped_deduped: int
    skipped_dismissed: int
    skipped_deployed: int
    # Candidates suppressed because an equivalent rule already exists.
    skipped_redundant: int = 0
    skipped_too_few_events: bool
    # ── Stage 09 (v1.7) — playback-count fix per plan §482 ──
    # The recommendation card's "N playbacks in 30 days" empty-
    # state copy reads ``examined_events_total`` (NOT
    # ``examined_events``, which is resolved-only). When
    # ``examined_events_unresolved > 0`` the card surfaces an
    # inline hint pointing operators at path mappings per
    # addendum A.7.
    examined_events_total: int = 0
    examined_events_resolved: int = 0
    examined_events_unresolved: int = 0
