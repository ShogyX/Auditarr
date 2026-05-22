"""Integration API schemas."""

from __future__ import annotations

import datetime as _dt
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class IntegrationKind(BaseModel):
    """An integration kind advertised by a loaded provider plugin."""

    kind: str
    label: str
    config_schema: dict[str, Any]
    secret_fields: list[str]


class IntegrationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(min_length=1, max_length=32)
    enabled: bool = True
    poll_interval_seconds: int = Field(default=300, ge=0, le=24 * 60 * 60)
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, Any] = Field(default_factory=dict)


class IntegrationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    enabled: bool | None = None
    poll_interval_seconds: int | None = Field(
        default=None, ge=0, le=24 * 60 * 60
    )
    config: dict[str, Any] | None = None
    # ``secrets`` is only included if the operator wants to rotate. Empty
    # dict (or omitted) leaves existing secrets untouched.
    secrets: dict[str, Any] | None = None


_SENSITIVE_CONFIG_KEY_HINTS: tuple[str, ...] = (
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "auth",
    "bearer",
)


def _redact_sensitive_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Replace any config value whose key looks credential-like
    with a sentinel ``"<redacted>"`` before serializing to API
    consumers. v1.10 audit: operators occasionally stash secrets
    inside ``config`` instead of the encrypted ``secrets`` envelope;
    we mask those defensively so a non-admin authenticated reader
    of ``GET /integrations`` can't see them."""
    if not config:
        return {}
    out: dict[str, Any] = {}
    for key, value in config.items():
        lc = str(key).lower()
        if any(h in lc for h in _SENSITIVE_CONFIG_KEY_HINTS):
            out[key] = "<redacted>"
        else:
            out[key] = value
    return out


class IntegrationRead(BaseModel):
    """Public representation — never includes secrets. Config
    values with credential-like keys are redacted, since some
    operators (mistakenly) stash tokens inside ``config``."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: str
    enabled: bool
    poll_interval_seconds: int
    config: dict[str, Any]
    health_status: str
    health_detail: str | None
    health_checked_at: _dt.datetime | None
    created_at: _dt.datetime
    updated_at: _dt.datetime
    has_secrets: bool

    @field_validator("config", mode="before")
    @classmethod
    def _redact_config(cls, v: object) -> dict[str, Any]:
        if isinstance(v, dict):
            return _redact_sensitive_config(v)
        return {}


class IntegrationHealthRead(BaseModel):
    integration_id: str
    status: str
    detail: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DiscoveredLibraryRead(BaseModel):
    upstream_id: str
    name: str
    kind: str
    root_path: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TranscodeProfileSummaryRead(BaseModel):
    """Stage 08 (v1.7) — provider-side transcode profile, as
    returned by ``list_transcode_profiles``. Surfaces to the
    optimization profile editor so operators pick a target by
    name."""

    id: str
    name: str
    description: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
