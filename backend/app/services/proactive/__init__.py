"""Proactive rule-suggestion engine (v1.10).

Produces detailed multi-condition / multi-action rule suggestions
by combining three signals:

  * The shape of the media library (codec / container / bitrate
    / resolution / audio / subtitle distributions).
  * The shape of playback (which devices play what, and which
    sessions transcoded vs. direct-played).
  * The operator's context (server transcoder hardware, upload
    bandwidth, concurrent-user load, AI prompt customization).

Heuristics live in :mod:`app.services.proactive.engine`; the
device capability matrix lives in
:mod:`app.services.proactive.device_specs`. Everything is
heuristic-only by default — the engine works without an AI
provider configured. When an AI provider IS configured, the
existing :class:`app.services.ai.suggestions.AISuggestionService`
reads the same context to extend the suggestions list.
"""

from app.services.proactive.auto_approval import (
    AUTO_APPROVE_PER_RUN_CAP,
    AutoApprovalResult,
    ProactiveAutoApprovalService,
)
from app.services.proactive.device_specs import (
    DEVICE_SPECS,
    DeviceCapability,
    match_device_spec,
)
from app.services.proactive.engine import (
    ProactiveContext,
    ProactiveSuggestion,
    ProactiveSuggestionEngine,
)

__all__ = [
    "AUTO_APPROVE_PER_RUN_CAP",
    "AutoApprovalResult",
    "DEVICE_SPECS",
    "DeviceCapability",
    "ProactiveAutoApprovalService",
    "ProactiveContext",
    "ProactiveSuggestion",
    "ProactiveSuggestionEngine",
    "match_device_spec",
]
