"""Media extension rules CRUD (Stage 9 audit follow-up).

Per-extension scanner + rule-engine overrides. See
:mod:`app.models.extension_rule` for the four dispositions.

Endpoints:

* ``GET    /api/v1/system/extension-rules``         — list (non-admin)
* ``POST   /api/v1/system/extension-rules``         — create (admin)
* ``PATCH  /api/v1/system/extension-rules/{id}``    — update (admin)
* ``DELETE /api/v1/system/extension-rules/{id}``    — remove (admin)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.api.auth_deps import AdminUser, CurrentUser
from app.api.dependencies import RedisDep, SessionDep
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.extension_rule import MediaExtensionRule
from app.services.media.classifier import (
    AUDIO_EXTS,
    IMAGE_EXTS,
    JUNK_EXTS,
    METADATA_EXTS,
    SUBTITLE_EXTS,
    VIDEO_EXTS,
)
from app.services.repositories import MediaExtensionRuleRepository

router = APIRouter(prefix="/system", tags=["system"])


# ── Valid dispositions ─────────────────────────────────────────
Disposition = Literal["ignore", "stats_only", "malicious", "accepted"]
VALID_DISPOSITIONS = {"ignore", "stats_only", "malicious", "accepted"}
ProbeOverride = Literal["force", "skip"]
VALID_PROBE_OVERRIDES = {"force", "skip"}
# Categories an operator can pin via the API. ``media`` is excluded —
# promoting to media would skip the probe pipeline and surprise the
# rule engine. ``unknown`` is the absence-of-override and writing it
# explicitly would be confusing, so the API rejects it.
CategoryOverride = Literal["subtitle", "image", "metadata", "junk"]
VALID_CATEGORY_OVERRIDES = {"subtitle", "image", "metadata", "junk"}


def _normalize_extension(ext: str) -> str:
    """Lower-case, strip leading dot. Operators commonly type
    ".mp4" — accept that and normalize to "mp4" so the stored shape
    is canonical."""
    if not isinstance(ext, str):
        raise ValueError("extension must be a string")
    return ext.strip().lstrip(".").lower()


# ── Schemas ────────────────────────────────────────────────────
class ExtensionRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    extension: str
    disposition: str
    enabled: bool
    probe_override: str | None = None
    category_override: str | None = None


class ExtensionRuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extension: str = Field(min_length=1, max_length=32)
    disposition: Disposition
    enabled: bool = True
    probe_override: ProbeOverride | None = None
    category_override: CategoryOverride | None = None

    @field_validator("extension", mode="before")
    @classmethod
    def _ext(cls, v: object) -> str:
        if not isinstance(v, str):
            raise ValueError("extension must be a string")
        return _normalize_extension(v)


class ExtensionRuleUpdate(BaseModel):
    """Patch shape. Every field optional."""

    model_config = ConfigDict(extra="forbid")

    extension: str | None = Field(default=None, min_length=1, max_length=32)
    disposition: Disposition | None = None
    enabled: bool | None = None
    # ``None`` in the patch is ambiguous: "don't change" or "clear
    # the override". Use a sentinel string ``"clear"`` to unset.
    probe_override: ProbeOverride | Literal["clear"] | None = None
    category_override: CategoryOverride | Literal["clear"] | None = None

    @field_validator("extension", mode="before")
    @classmethod
    def _ext(cls, v: object) -> object:
        if v is None:
            return None
        if not isinstance(v, str):
            raise ValueError("extension must be a string")
        return _normalize_extension(v)


class ClassifierExtensionRow(BaseModel):
    """One row in the classifier-introspection response."""

    extension: str
    default_category: str  # media / subtitle / image / metadata / junk / unknown
    default_probed: bool  # what should_probe() returns for the static classifier
    rule_id: str | None = None
    user_disposition: str | None = None
    user_probe_override: str | None = None
    user_category_override: str | None = None
    effective_category: str  # the bucket the scanner would land this in
    effective_probed: bool  # the actual probe decision the scanner would make


class ClassifierCategoryGroup(BaseModel):
    """A category bucket — used for the Libraries-page extension filter."""

    category: str
    extensions: list[ClassifierExtensionRow]


class ClassifierExtensionList(BaseModel):
    """Aggregated extension list grouped by default category."""

    groups: list[ClassifierCategoryGroup]


# ── Endpoints ──────────────────────────────────────────────────
@router.get(
    "/extension-rules",
    response_model=list[ExtensionRuleRead],
    summary="List media extension rules (Stage 9)",
)
async def list_extension_rules(
    _user: CurrentUser, session: SessionDep
) -> list[ExtensionRuleRead]:
    rows = await MediaExtensionRuleRepository(session).list_all()
    return [ExtensionRuleRead.model_validate(r) for r in rows]


@router.post(
    "/extension-rules",
    response_model=ExtensionRuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a media extension rule (Stage 9)",
)
async def create_extension_rule(
    body: ExtensionRuleCreate,
    _admin: AdminUser,
    session: SessionDep,
) -> ExtensionRuleRead:
    repo = MediaExtensionRuleRepository(session)
    if not body.extension:
        raise ValidationError("extension is required")
    # Conflict check: extension is unique.
    existing = await repo.get_by_extension(body.extension)
    if existing is not None:
        raise ConflictError(
            f"A rule for extension {body.extension!r} already exists",
            details={"existing_rule_id": existing.id},
        )
    rule = MediaExtensionRule(
        extension=body.extension,
        disposition=body.disposition,
        enabled=body.enabled,
        probe_override=body.probe_override,
        category_override=body.category_override,
    )
    await repo.add(rule)
    await session.commit()
    return ExtensionRuleRead.model_validate(rule)


@router.patch(
    "/extension-rules/{rule_id}",
    response_model=ExtensionRuleRead,
    summary="Update a media extension rule (Stage 9)",
)
async def update_extension_rule(
    rule_id: str,
    body: ExtensionRuleUpdate,
    _admin: AdminUser,
    session: SessionDep,
) -> ExtensionRuleRead:
    repo = MediaExtensionRuleRepository(session)
    rule = await repo.get(rule_id)
    if rule is None:
        raise NotFoundError(f"Extension rule {rule_id!r} not found")
    patch = body.model_dump(exclude_none=True)
    # If extension is being changed, enforce uniqueness against other rows.
    if "extension" in patch and patch["extension"] != rule.extension:
        conflict = await repo.get_by_extension(patch["extension"])
        if conflict is not None and conflict.id != rule.id:
            raise ConflictError(
                f"Another rule for extension {patch['extension']!r} already exists",
                details={"existing_rule_id": conflict.id},
            )
    for field, value in patch.items():
        # ``probe_override="clear"`` is the explicit unset signal; map
        # it to NULL so the scanner falls back to the static
        # classifier. Anything else (None never reaches here thanks
        # to ``exclude_none=True``, ``"force"``, ``"skip"``) goes
        # through unchanged. Same pattern for ``category_override``.
        if field in ("probe_override", "category_override") and value == "clear":
            value = None
        setattr(rule, field, value)
    await session.flush([rule])
    await session.commit()
    return ExtensionRuleRead.model_validate(rule)


@router.get(
    "/extension-rules/classifier",
    response_model=ClassifierExtensionList,
    summary="List every classifier extension + the effective probe decision (v1.11)",
)
async def list_classifier_extensions(
    _user: CurrentUser,
    session: SessionDep,
) -> ClassifierExtensionList:
    """v1.11 — the introspection endpoint behind the Libraries-page
    extension filter.

    Returns every extension the static classifier knows about,
    grouped by category, with the operator's override layered in so
    the UI can show the *effective* probe decision the scanner would
    make right now. ``unknown`` is included as an empty bucket —
    files of unknown extensions still get a row in MediaFile (with
    category=unknown) but are not probed by default.
    """
    # Static classifier sets, mapped to the categories ``classify()``
    # actually emits.
    static_groups: list[tuple[str, frozenset[str]]] = [
        ("media", VIDEO_EXTS | AUDIO_EXTS),
        ("subtitle", SUBTITLE_EXTS),
        ("image", IMAGE_EXTS),
        ("metadata", METADATA_EXTS),
        ("junk", JUNK_EXTS),
    ]

    # Pull user overrides once.
    rules_repo = MediaExtensionRuleRepository(session)
    user_rules = await rules_repo.list_all()
    by_ext: dict[str, MediaExtensionRule] = {r.extension: r for r in user_rules}

    groups_by_category: dict[str, list[ClassifierExtensionRow]] = {
        cat: [] for cat in ("media", "subtitle", "image", "metadata", "junk", "unknown")
    }
    seen_in_static: set[str] = set()
    for category, ext_set in static_groups:
        for ext in sorted(ext_set):
            seen_in_static.add(ext)
            user = by_ext.get(ext)
            default_probed = category == "media"
            effective_probed = default_probed
            effective_category = category
            if user is not None and user.enabled:
                if user.probe_override == "force":
                    effective_probed = True
                elif user.probe_override == "skip":
                    effective_probed = False
                if user.disposition == "ignore":
                    effective_probed = False
                if user.category_override:
                    effective_category = user.category_override
            row = ClassifierExtensionRow(
                extension=ext,
                default_category=category,
                default_probed=default_probed,
                rule_id=user.id if user is not None else None,
                user_disposition=user.disposition if user is not None else None,
                user_probe_override=(
                    user.probe_override if user is not None else None
                ),
                user_category_override=(
                    user.category_override if user is not None else None
                ),
                effective_category=effective_category,
                effective_probed=effective_probed,
            )
            # Group by the *effective* category so an operator who
            # pinned ``.svg`` to "image" sees it under Images, not
            # under whatever default bucket the static classifier
            # would have placed it in.
            groups_by_category.setdefault(effective_category, []).append(row)

    # Operator-defined rules on extensions the static classifier
    # doesn't know. They land under the effective category — if no
    # ``category_override`` is set, that's ``unknown``.
    for ext, rule in sorted(by_ext.items()):
        if ext in seen_in_static:
            continue
        effective_probed = False
        if rule.enabled and rule.probe_override == "force":
            effective_probed = True
        effective_category = "unknown"
        if rule.enabled and rule.category_override:
            effective_category = rule.category_override
        row = ClassifierExtensionRow(
            extension=ext,
            default_category="unknown",
            default_probed=False,
            rule_id=rule.id,
            user_disposition=rule.disposition,
            user_probe_override=rule.probe_override,
            user_category_override=rule.category_override,
            effective_category=effective_category,
            effective_probed=effective_probed,
        )
        groups_by_category.setdefault(effective_category, []).append(row)

    groups = [
        ClassifierCategoryGroup(
            category=cat,
            extensions=sorted(groups_by_category[cat], key=lambda r: r.extension),
        )
        for cat in ("media", "subtitle", "image", "metadata", "junk", "unknown")
    ]
    return ClassifierExtensionList(groups=groups)


@router.delete(
    "/extension-rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a media extension rule (Stage 9)",
)
async def delete_extension_rule(
    rule_id: str,
    _admin: AdminUser,
    session: SessionDep,
) -> None:
    repo = MediaExtensionRuleRepository(session)
    rule = await repo.get(rule_id)
    if rule is None:
        raise NotFoundError(f"Extension rule {rule_id!r} not found")
    await repo.delete(rule)
    await session.commit()


# ── v1.11 — hash-worker status ──────────────────────────────────


class HashStatus(BaseModel):
    """Surface for the Libraries-page "Hash status" card.

    All counters are computed off ``media_files`` with the policy
    applied (so ``pending`` reflects "files the worker would
    actually hash" rather than "files without a hash, period").

    * ``hashed``     — rows whose ``hash_sha256`` is populated.
    * ``pending``    — unhashed + not orphaned + policy says eligible.
                       This is how many files the worker still needs
                       to walk.
    * ``omitted``    — unhashed + not orphaned + policy says NOT
                       eligible (media-default, no operator override).
                       Surfaced separately so operators can see how
                       many files are intentionally skipped without
                       interpreting "no hash" as a bug.
    * ``orphaned``   — unhashed + flagged orphan. Background worker
                       skips these because the file isn't on disk.
    * ``total``      — convenience: count of media_files.
    * ``configured_extensions`` — current effective auto-hash list.
    """

    hashed: int
    pending: int
    omitted: int
    orphaned: int
    total: int
    configured_extensions: list[str]
    # v1.11 — surface the worker pause state so the UI can render
    # the correct pause/resume affordance without a second roundtrip.
    paused: bool = False


@router.get(
    "/hash-status",
    response_model=HashStatus,
    summary="Hash worker progress + omission counters (v1.11)",
)
async def hash_status(
    _user: CurrentUser,
    session: SessionDep,
) -> HashStatus:
    """v1.11 — drives the Libraries page's "Hash status" card.

    Issues four COUNT queries (cheap thanks to the ``hash_sha256``
    index) and applies the operator's configured policy in Python
    so the "omitted" bucket is computed identically to what the
    worker would skip on the next tick.
    """
    from sqlalchemy import func

    from app.core.settings import get_settings as _get_settings
    from app.models.media import MediaFile
    from app.services.file_hash import (
        parse_hash_extension_csv,
        should_auto_hash,
    )

    settings = _get_settings()
    configured = parse_hash_extension_csv(
        getattr(settings, "hash_auto_extensions", "") or ""
    )

    total = await session.scalar(
        select(func.count()).select_from(MediaFile)
    ) or 0
    hashed = await session.scalar(
        select(func.count())
        .select_from(MediaFile)
        .where(MediaFile.hash_sha256.is_not(None))
    ) or 0
    orphaned_unhashed = await session.scalar(
        select(func.count())
        .select_from(MediaFile)
        .where(
            MediaFile.hash_sha256.is_(None),
            MediaFile.is_orphaned.is_(True),
        )
    ) or 0

    # For pending vs omitted we pull (extension, category) tuples
    # for unhashed-non-orphan rows and apply the policy in Python.
    # The query stays cheap because ``hash_sha256 IS NULL`` is
    # selective and we only fetch two columns per row.
    rows = await session.execute(
        select(MediaFile.extension, MediaFile.category)
        .where(
            MediaFile.hash_sha256.is_(None),
            MediaFile.is_orphaned.is_(False),
        )
    )
    pending = 0
    omitted = 0
    for ext, cat in rows.all():
        if should_auto_hash(
            extension=ext,
            category=cat,
            is_orphaned=False,
            configured_extensions=configured,
        ):
            pending += 1
        else:
            omitted += 1

    return HashStatus(
        hashed=int(hashed),
        pending=pending,
        omitted=omitted,
        orphaned=int(orphaned_unhashed),
        total=int(total),
        configured_extensions=sorted(configured),
        paused=bool(getattr(settings, "hash_worker_paused", False)),
    )


# ── v1.11 follow-up: pause / resume / run-now ─────────────────


class HashWorkerToggle(BaseModel):
    """Outcome of a hash-worker pause / resume transition."""

    paused: bool


async def _set_hash_pause(
    *, session: SessionDep, paused: bool, user_id: str | None
) -> bool:
    from app.core.settings import get_settings as _get_settings
    from app.services.runtime_settings import RuntimeSettingsService

    service = RuntimeSettingsService(session=session, settings=_get_settings())
    coerced = await service.set_override(
        "hash_worker_paused", paused, set_by_user_id=user_id
    )
    return bool(coerced)


@router.post(
    "/hash-status/pause",
    response_model=HashWorkerToggle,
    summary="Pause the background hash worker (admin)",
)
async def pause_hash_worker(
    admin: AdminUser, session: SessionDep
) -> HashWorkerToggle:
    """v1.11 follow-up — flip ``hash_worker_paused = True`` in the
    runtime-settings overlay so the next tick exits immediately.

    Backed by the same runtime settings the operator can also flip
    from the Settings UI; the dedicated endpoint exists so the
    Libraries page can wire a one-click toggle without a second
    request through the runtime-settings PATCH plumbing.
    """
    paused = await _set_hash_pause(
        session=session, paused=True, user_id=getattr(admin, "id", None)
    )
    return HashWorkerToggle(paused=paused)


@router.post(
    "/hash-status/resume",
    response_model=HashWorkerToggle,
    summary="Resume the background hash worker (admin)",
)
async def resume_hash_worker(
    admin: AdminUser, session: SessionDep
) -> HashWorkerToggle:
    """v1.11 follow-up — clear the pause flag so the next per-minute
    tick resumes draining the backlog."""
    paused = await _set_hash_pause(
        session=session, paused=False, user_id=getattr(admin, "id", None)
    )
    return HashWorkerToggle(paused=paused)


class HashRunNowResult(BaseModel):
    """Outcome of an operator-triggered immediate hash tick."""

    enqueued: bool
    job_id: str | None = None


@router.post(
    "/hash-status/run-now",
    response_model=HashRunNowResult,
    summary="Enqueue an immediate hash worker tick (admin)",
)
async def run_hash_worker_now(
    _admin: AdminUser, redis: RedisDep
) -> HashRunNowResult:
    """v1.11 follow-up — enqueue a one-off ``hash_pending_files_tick``
    that bypasses the pause flag (``ctx['force'] = True``) so an
    operator can drain a backlog on demand without re-enabling the
    scheduled tick. The tick still respects per-tick batch caps;
    operators wanting a faster catch-up should also raise the
    extension list / category coverage rather than calling this in
    a loop.
    """
    # v1.11 follow-up — coarse arq dedupe so a confused admin
    # holding the button can't queue 20 forced ticks; the
    # 60-second bucket means two clicks inside the same minute
    # collapse to one enqueue.
    import time as _time

    dedupe_id = f"hash-tick-run-now:{int(_time.time() // 60)}"
    job_id = await redis.enqueue(
        "hash_pending_files_tick", force=True, _job_id=dedupe_id
    )
    return HashRunNowResult(enqueued=job_id is not None, job_id=job_id)
