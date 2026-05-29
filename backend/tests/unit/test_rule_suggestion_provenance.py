"""Provenance fields on RuleSuggestionRead + AI confidence/impact coercion.

Pins that the API surfaces a first-class ``source`` (and AI provider /
model / rationale) derived from the ``heuristic`` column, so the frontend
labels built-in-engine vs AI suggestions consistently instead of
string-matching the heuristic prefix.
"""

from __future__ import annotations

import datetime as _dt

from app.schemas.rule_suggestion import RuleSuggestionRead
from app.services.ai.suggestions import (
    DEFAULT_AI_CONFIDENCE,
    _coerce_confidence,
    _coerce_files_affected,
)


def _make(heuristic: str, evidence: dict) -> RuleSuggestionRead:
    return RuleSuggestionRead(
        id="s1",
        name="n",
        definition={},
        heuristic=heuristic,
        evidence=evidence,
        files_affected=3,
        est_runtime_s=None,
        confidence=0.7,
        dedup_key="k",
        status="pending",
        deployed_rule_id=None,
        deployed_at=None,
        dismissed_at=None,
        dismissed_reason=None,
        created_at=_dt.datetime.now(_dt.UTC),
    )


def test_ai_suggestion_exposes_ai_provenance() -> None:
    s = _make(
        "ai_ollama",
        {
            "rationale": "Apple TV transcoded HEVC 18x in 30 days",
            "model": "qwen2.5-coder:14b",
            "provider_kind": "ollama",
        },
    )
    assert s.source == "ai"
    assert s.source_label == "AI · ollama"
    assert s.ai_provider == "ollama"
    assert s.ai_model == "qwen2.5-coder:14b"
    assert s.rationale == "Apple TV transcoded HEVC 18x in 30 days"


def test_ai_provider_falls_back_to_heuristic_suffix() -> None:
    s = _make("ai_openai", {})  # no provider_kind recorded
    assert s.source == "ai"
    assert s.ai_provider == "openai"
    assert s.ai_model is None
    assert s.rationale is None


def test_builtin_suggestion_has_builtin_source_and_no_ai_fields() -> None:
    s = _make("proactive_bitrate_ceiling", {"client": "Apple TV"})
    assert s.source == "builtin"
    assert s.source_label == "Built-in engine"
    assert s.ai_provider is None
    assert s.ai_model is None
    assert s.rationale is None


def test_coerce_confidence_clamps_and_defaults() -> None:
    assert _coerce_confidence(0.9) == 0.9
    assert _coerce_confidence(2.0) == 1.0
    assert _coerce_confidence(-1) == 0.0
    assert _coerce_confidence("0.4") == 0.4
    assert _coerce_confidence(None) == DEFAULT_AI_CONFIDENCE
    assert _coerce_confidence("nonsense") == DEFAULT_AI_CONFIDENCE


def test_coerce_files_affected_floors_at_zero() -> None:
    assert _coerce_files_affected(12) == 12
    assert _coerce_files_affected("5") == 5
    assert _coerce_files_affected(-3) == 0
    assert _coerce_files_affected(None) == 0
    assert _coerce_files_affected("x") == 0
