"""v1.11 — pins the auto-hash extension policy.

The background hash worker hashes a file only when:
  * the file is not orphaned, AND
  * the file is classified ``unknown`` OR its extension is in the
    operator-configured ``hash_auto_extensions`` list.

Pre-1.11 the scanner hashed every media file inline; on a real
library that meant 4K Bluray remuxes (50+ GB each) being read
end-to-end inside the scan loop. The unit tests below pin the
narrower v1.11 policy so a future regression that re-broadens
the gate can't slip past CI.
"""

from __future__ import annotations

from app.services.file_hash import parse_hash_extension_csv, should_auto_hash


def test_parse_handles_dots_case_blanks_and_trailing_commas() -> None:
    parsed = parse_hash_extension_csv(" .EXE, dll ,, ,SCR,zip,")
    assert parsed == frozenset({"exe", "dll", "scr", "zip"})


def test_parse_returns_empty_for_none_or_empty_string() -> None:
    assert parse_hash_extension_csv(None) == frozenset()
    assert parse_hash_extension_csv("") == frozenset()
    assert parse_hash_extension_csv("   ,, ") == frozenset()


def test_unknown_category_always_eligible() -> None:
    """Files the static classifier didn't recognise are always
    hashed — they're the most-likely vector for hidden payloads."""
    assert should_auto_hash(
        extension="rkt",
        category="unknown",
        is_orphaned=False,
        configured_extensions=frozenset(),
    ) is True


def test_media_extensions_skipped_when_not_in_config() -> None:
    """A 50 GB mkv must NOT be auto-hashed under the default
    config — that's the whole point of moving the hash out-of-line."""
    assert should_auto_hash(
        extension="mkv",
        category="media",
        is_orphaned=False,
        configured_extensions=frozenset({"exe", "dll"}),
    ) is False


def test_configured_extension_overrides_category() -> None:
    """An operator who adds ``exe`` to the list expects every exe
    to be hashed, even when the static classifier somehow tagged it
    as media (impossible today but defensive against future drift)."""
    assert should_auto_hash(
        extension="exe",
        category="media",
        is_orphaned=False,
        configured_extensions=frozenset({"exe"}),
    ) is True


def test_orphaned_files_never_hashed() -> None:
    """Orphans aren't on disk; trying to hash them just generates
    log noise."""
    assert should_auto_hash(
        extension="exe",
        category="unknown",
        is_orphaned=True,
        configured_extensions=frozenset({"exe"}),
    ) is False


def test_extension_match_is_case_insensitive_and_dot_tolerant() -> None:
    """Normalisation happens in ``parse_hash_extension_csv``, but
    ``should_auto_hash`` also strips a leading dot + lower-cases its
    incoming ``extension`` arg so per-row data with mixed casing
    still matches."""
    config = parse_hash_extension_csv("exe,dll")
    assert should_auto_hash(
        extension=".EXE",
        category="media",
        is_orphaned=False,
        configured_extensions=config,
    ) is True
    assert should_auto_hash(
        extension="Dll",
        category="metadata",
        is_orphaned=False,
        configured_extensions=config,
    ) is True


def test_extension_none_or_empty_with_known_category_skipped() -> None:
    """A file with no extension but a media classification stays
    out of the hash queue (consistent with the broader "media-by-
    default-not-hashed" rule)."""
    assert should_auto_hash(
        extension=None,
        category="media",
        is_orphaned=False,
        configured_extensions=frozenset({"exe"}),
    ) is False
    assert should_auto_hash(
        extension="",
        category="image",
        is_orphaned=False,
        configured_extensions=frozenset({"exe"}),
    ) is False
