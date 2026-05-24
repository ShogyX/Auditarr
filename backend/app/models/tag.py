"""Media tag model.

Many-to-many between :class:`MediaFile` and free-form tag strings. Tags can
come from rule actions or from integration syncs (Sonarr/Radarr tag mirror).
The source string lets us distinguish without separate tables.
"""

from __future__ import annotations

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.storage.base import Base, TimestampMixin


class MediaTag(Base, TimestampMixin):
    __tablename__ = "media_tags"
    __table_args__ = (
        UniqueConstraint(
            "media_file_id", "name", "source", name="uq_media_tags_file_name_source"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    media_file_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("media_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual", index=True
    )


# v1.10 sweep — tag registry (migration 0036). Holds known tag
# names independently of whether any file currently carries them.
# ``GET /tags`` unions distinct names from this table with
# ``media_tags.name``, so an operator can register a tag from the
# Settings page or the rule builder and have it appear in the
# autocomplete catalog before any rule has applied it.
class TagDefinition(Base, TimestampMixin):
    __tablename__ = "tag_definitions"
    __table_args__ = (
        UniqueConstraint("name", name="uq_tag_definitions_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual"
    )
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
