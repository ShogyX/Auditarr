"""v1.11 — per-extension category override on media_extension_rules.

Today the static classifier (``app.services.media.classifier``)
pins every file to one of six categories — media, subtitle, image,
metadata, junk, or unknown — based on a hard-coded extension list.
Operators run into edge cases the list doesn't cover:

* A custom subtitle format (``.ttml``, ``.lrc``) that should sit
  under "Subtitles" so the Files page surfaces it correctly.
* A poster art file with an unusual extension (``.svg``) that
  should land under "Images".
* A vendor-specific metadata sidecar (``.cuesheet``, ``.toc``)
  that belongs under "Metadata".
* Backup turds (``.bak``, ``.swp``) that the operator wants
  classified as "Junk" so the rule engine ignores them.

This migration adds a nullable ``category_override`` column that
the scanner consults BEFORE the static heuristic: a matching
override pins the row's category regardless of extension. ``NULL``
keeps the historical behaviour (static classifier wins).

Allowed values are enforced at the API layer rather than via a
DB enum so adding a seventh category later is a code change in
one place, not a schema migration. The Pydantic schema in
``app/api/v1/extension_rules.py`` restricts writes to
``{"subtitle", "image", "metadata", "junk"}`` — adding ``media``
would require a probe field-by-field path the scanner doesn't
have today; ``unknown`` is the absence-of-override and writing it
explicitly would be confusing.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0043_extension_category_override"
down_revision: str | None = "0042_extension_probe_override"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "media_extension_rules",
        sa.Column("category_override", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("media_extension_rules", "category_override")
