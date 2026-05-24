"""Top-level tag catalog (Stage 18 audit follow-up).

Exposes the union of distinct tag names across every file, used by:

* the visual rule builder's tag-condition autocomplete, and
* the automation scope-by-tag chip-input.

Plus an admin-only management surface (v1.10): bulk-delete tags
imported from integrations once an operator decides they no longer
want them mirrored locally.

This is intentionally NOT under ``/media`` — it's a catalog, not a
per-file resource, and the path-greedy ``/media/{media_id}`` route
would shadow ``/media/tags`` otherwise.

The list endpoint is non-admin-visible because tag catalog data is
needed by the same audiences that can author rules. Delete is
admin-gated because dropping a synced tag affects every file
carrying it and every rule that matches against it.
"""
from __future__ import annotations

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.api.auth_deps import AdminUser, CurrentUser
from app.api.dependencies import SessionDep
from app.models.tag import MediaTag, TagDefinition

router = APIRouter(prefix="/tags", tags=["tags"])


class TagSummaryRow(BaseModel):
    """One row in the tag management table."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    source: str
    file_count: int


class TagDeleteRequest(BaseModel):
    """Bulk-delete filter. At least one of ``name`` / ``source`` is
    required so an operator can't accidentally wipe every tag with
    a misclick on an empty form."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    source: str | None = Field(default=None, min_length=1, max_length=32)


class TagDeleteResponse(BaseModel):
    deleted: int


# v1.10 sweep — registry endpoints.
class TagCreateRequest(BaseModel):
    """Body for ``POST /tags``. Registers a new tag name in the
    ``tag_definitions`` registry so it appears in the autocomplete
    catalog before any rule has applied it to a file.

    Review follow-up — ``source`` is no longer accepted on the
    wire. Operator-driven registrations always land with
    ``source="manual"``; allowing arbitrary sources let a caller
    forge a "synced from sonarr" row in the management table.
    Integration-owned tags are written directly by their
    integration's sync writer."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        """Trim incidental whitespace so ``"  4k  "`` and ``"4k"``
        don't end up as two distinct registry entries — the frontend
        already trims but a direct curl client would otherwise sneak
        them through."""
        stripped = v.strip()
        if not stripped:
            raise ValueError("name must not be blank")
        return stripped


class TagDefinitionRead(BaseModel):
    """Response shape for ``POST /tags`` and the registry slice
    of ``GET /tags/summary``."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    source: str
    description: str | None


@router.get(
    "",
    response_model=list[str],
    summary="Distinct tag names across every file + the registry",
)
async def list_tag_names(
    _user: CurrentUser, session: SessionDep
) -> list[str]:
    """Return the sorted, distinct set of every known tag name.

    v1.10 sweep — unions the live ``media_tags.name`` set with the
    ``tag_definitions`` registry so a tag registered from the
    Settings page or the rule builder shows up in the autocomplete
    catalog even before any rule has applied it to a file.

    Includes manual tags, rule-applied tags, registry entries, and
    tags synced from integrations — the consumer (rule editor /
    automation form / optimization page) doesn't care about the
    source, only the names available for matching. Tag casing is
    preserved as stored; "4K" and "4k" surface as distinct entries
    (see Stage 13 guard rail).
    """
    applied = (
        await session.execute(select(MediaTag.name).distinct())
    ).scalars().all()
    registered = (
        await session.execute(select(TagDefinition.name).distinct())
    ).scalars().all()
    return sorted(set(applied) | set(registered))


@router.post(
    "",
    response_model=TagDefinitionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a tag in the catalog (admin)",
)
async def create_tag(
    body: TagCreateRequest,
    _admin: AdminUser,
    session: SessionDep,
) -> TagDefinitionRead:
    """Register a new tag name in the ``tag_definitions`` registry.

    Idempotent on ``name``: a duplicate request returns the existing
    row rather than 409, so the rule builder's "create tag" button
    is safe to call from a stale tab. Source defaults to ``manual``
    because operator-driven registrations are the only path that
    hits this endpoint; integration-synced tags land in
    ``media_tags`` via the integration's own writer.

    Admin-gated to match the existing delete endpoint — both touch
    the catalog and a non-admin operator should suggest tag names
    through a rule rather than mutate the registry directly.
    """
    existing = (
        await session.execute(
            select(TagDefinition).where(TagDefinition.name == body.name)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return TagDefinitionRead.model_validate(existing)

    row = TagDefinition(
        name=body.name,
        source="manual",
        description=body.description,
    )
    session.add(row)
    # Review follow-up — race-safe idempotency. The bare
    # SELECT-then-INSERT above was racy under concurrent
    # requests for the same name: both saw ``None``, both
    # inserted, the second tripped the ``uq_tag_definitions_name``
    # constraint and 500'd. Catch the IntegrityError, roll back,
    # re-select, and return what's now in the registry — the
    # contract the docstring promises.
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = (
            await session.execute(
                select(TagDefinition).where(TagDefinition.name == body.name)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return TagDefinitionRead.model_validate(existing)
        # Truly unexpected — surface a real error rather than a
        # confusing "exists / doesn't exist" loop.
        raise
    await session.refresh(row)
    return TagDefinitionRead.model_validate(row)


@router.get(
    "/summary",
    response_model=list[TagSummaryRow],
    summary="Distinct (name, source) pairs with the count of files carrying each",
)
async def tag_summary(
    _user: CurrentUser, session: SessionDep
) -> list[TagSummaryRow]:
    """One row per ``(name, source)`` pair with the number of files it
    currently appears on. Drives the Settings → Tags management
    table.

    Empty result is normal on a fresh install; the table renders an
    empty state and waits for the first integration sync / rule run.
    """
    result = await session.execute(
        select(
            MediaTag.name,
            MediaTag.source,
            func.count(MediaTag.id).label("file_count"),
        )
        .group_by(MediaTag.name, MediaTag.source)
        .order_by(MediaTag.source, MediaTag.name)
    )
    rows = [
        TagSummaryRow(name=row.name, source=row.source, file_count=row.file_count)
        for row in result.all()
    ]
    # v1.10 sweep — append registry entries that have no
    # corresponding media_tags row yet (file_count=0). Operators
    # who registered a tag for an upcoming rule should still see
    # it in the management table; the file_count signals "not
    # applied anywhere yet".
    #
    # Review follow-up — dedup by NAME, not by (name, source).
    # If "4k" is already applied via source=rule, registering it
    # again with source=manual must not produce a confusing
    # second row in the management table — the registry entry
    # is informational, the applied row is canonical.
    applied_names = {r.name for r in rows}
    registry = (
        await session.execute(
            select(TagDefinition).order_by(TagDefinition.source, TagDefinition.name)
        )
    ).scalars().all()
    for entry in registry:
        if entry.name in applied_names:
            continue
        rows.append(
            TagSummaryRow(name=entry.name, source=entry.source, file_count=0)
        )
    rows.sort(key=lambda r: (r.source, r.name))
    return rows


@router.post(
    "/delete",
    response_model=TagDeleteResponse,
    status_code=status.HTTP_200_OK,
    summary="Bulk-delete tags matching the given filter (admin)",
)
async def bulk_delete_tags(
    body: TagDeleteRequest,
    _admin: AdminUser,
    session: SessionDep,
) -> TagDeleteResponse:
    """Remove every ``MediaTag`` matching the supplied filter.

    Both ``name`` and ``source`` are optional but at least one must
    be set — passing an empty filter would drop every tag in the
    catalog, which is almost never what the operator means and which
    they can do by hand if they really need to.

    Examples:

    * ``{"source": "sonarr"}`` — drop every tag synced from Sonarr.
    * ``{"name": "missing-subs:fr"}`` — drop a specific tag from
      every file regardless of source.
    * ``{"name": "4k", "source": "manual"}`` — drop a specific
      manually-applied tag from every file.

    The next integration sync will re-import any tags the upstream
    still owns. To suppress that, use the integration's
    ``tag_denylist`` setting alongside the delete.
    """
    if body.name is None and body.source is None:
        from app.core.exceptions import ValidationError

        raise ValidationError(
            "Provide at least one of ``name`` or ``source``. An empty "
            "filter would drop every tag in the catalog; if that's "
            "really what you want, do it manually.",
        )

    stmt = delete(MediaTag)
    if body.name is not None:
        stmt = stmt.where(MediaTag.name == body.name)
    if body.source is not None:
        stmt = stmt.where(MediaTag.source == body.source)
    result = await session.execute(stmt)
    media_deleted = int(result.rowcount or 0)

    # Review follow-up — registry rows (``tag_definitions``) were
    # stranded by the original delete because the statement above
    # only touched ``media_tags``. An operator who registered
    # ``"4kk"`` by typo then clicked the trash icon saw the row
    # disappear from the autocomplete catalog briefly, then
    # bounce back on the next refetch because the registry was
    # untouched. Drop matching registry rows alongside the
    # applied tags so the management table is truly source-of-
    # truth for the catalog.
    reg_stmt = delete(TagDefinition)
    if body.name is not None:
        reg_stmt = reg_stmt.where(TagDefinition.name == body.name)
    if body.source is not None:
        # Registry rows always carry ``source="manual"`` (POST
        # /tags forces that). When the caller filters by a
        # non-manual source, the registry never matches — keep
        # the where so the SQL is honest about that.
        reg_stmt = reg_stmt.where(TagDefinition.source == body.source)
    reg_result = await session.execute(reg_stmt)
    registry_deleted = int(reg_result.rowcount or 0)

    await session.commit()
    return TagDeleteResponse(deleted=media_deleted + registry_deleted)
