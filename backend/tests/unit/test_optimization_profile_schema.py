"""Optimization profile schema tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.optimization.profile_schema import ProfileDefinition


def _ok(doc: dict) -> ProfileDefinition:
    return ProfileDefinition.model_validate(doc)


def _bad(doc: dict) -> ValidationError:
    with pytest.raises(ValidationError) as exc:
        ProfileDefinition.model_validate(doc)
    return exc.value


def test_defaults_validate() -> None:
    profile = _ok({})
    assert profile.video.codec == "libx265"
    assert profile.audio.codec == "copy"
    assert profile.subtitles.handling == "copy"
    assert profile.output.container == "mkv"
    assert profile.output.replace_input is True
    assert profile.output.keep_backup is True


def test_full_profile_validates() -> None:
    profile = _ok(
        {
            "video": {
                "codec": "libx265",
                "crf": 23,
                "preset": "slow",
                "max_bitrate_kbps": 8000,
                "scale_height": 1080,
            },
            "audio": {
                "codec": "libopus",
                "bitrate_kbps": 192,
                "channels": 2,
            },
            "subtitles": {"handling": "drop"},
            "output": {
                "container": "mp4",
                "replace_input": False,
                "keep_backup": False,
            },
            "extra_args": ["-tag:v", "hvc1"],
            "skip_if_bitrate_below_kbps": 5000,
        }
    )
    assert profile.video.scale_height == 1080
    assert profile.subtitles.handling == "drop"
    assert profile.extra_args == ["-tag:v", "hvc1"]


def test_unsupported_video_codec_rejected() -> None:
    err = _bad({"video": {"codec": "rot13"}})
    assert "Unsupported video codec" in str(err)


def test_unsupported_audio_codec_rejected() -> None:
    err = _bad({"audio": {"codec": "8track"}})
    assert "Unsupported audio codec" in str(err)


def test_unsupported_container_rejected() -> None:
    err = _bad({"output": {"container": "tar"}})
    assert "Unsupported container" in str(err)


def test_crf_out_of_range_rejected() -> None:
    err = _bad({"video": {"crf": 100}})
    assert "crf" in str(err).lower()


def test_scale_height_too_small_rejected() -> None:
    err = _bad({"video": {"scale_height": 100}})
    assert "scale_height" in str(err).lower()


def test_extra_keys_rejected_on_video() -> None:
    err = _bad({"video": {"frobnicate": True}})
    assert "frobnicate" in str(err).lower()


def test_subtitle_handling_validates() -> None:
    _ok({"subtitles": {"handling": "drop"}})
    err = _bad({"subtitles": {"handling": "translate"}})
    assert "subtitles" in str(err).lower() or "handling" in str(err).lower()


def test_extra_args_must_be_list() -> None:
    err = _bad({"extra_args": "-y"})
    assert "list" in str(err).lower() or "iterable" in str(err).lower()


# ── v1.10 — alternative-version output ─────────────────────────


def test_alternative_version_defaults_to_radarr_edition() -> None:
    """When ``replace_input=False`` and ``alternative_version`` is
    configured but ``layout`` is omitted, default to
    ``radarr_edition`` — that's the layout that's discoverable by
    BOTH Plex (multi-version grouping by basename) and Radarr
    (the ``{edition-...}`` filename tag). Plex-Versions-only
    (subdirectory) and bare-sibling are opt-in alternatives."""
    p = _ok({
        "output": {
            "replace_input": False,
            "alternative_version": {"name": "Mobile"},
        }
    })
    assert p.output.replace_input is False
    assert p.output.alternative_version is not None
    assert p.output.alternative_version.layout == "radarr_edition"
    assert p.output.alternative_version.name == "Mobile"


def test_alternative_version_layouts_validated() -> None:
    """Every layout the worker dispatches on must be a known
    Literal. An unknown layout is rejected at profile-load time
    rather than at transcode time."""
    for layout in ("radarr_edition", "plex_versions", "sibling_suffix"):
        p = _ok({
            "output": {
                "replace_input": False,
                "alternative_version": {"layout": layout, "name": "x"},
            }
        })
        assert p.output.alternative_version is not None
        assert p.output.alternative_version.layout == layout

    err = _bad({
        "output": {
            "replace_input": False,
            "alternative_version": {"layout": "exotic", "name": "x"},
        }
    })
    assert "layout" in str(err).lower()


def test_alternative_version_name_required() -> None:
    """The name field is required — it's what appears in the
    output filename (and in Plex's multi-version label / Radarr's
    edition tag). Empty name == no qualifier == filename collision
    risk, so reject."""
    err = _bad({
        "output": {
            "replace_input": False,
            "alternative_version": {"name": ""},
        }
    })
    assert "name" in str(err).lower() or "min_length" in str(err).lower()


def test_alternative_version_path_radarr_edition() -> None:
    """``radarr_edition`` writes a sibling file with the
    ``{edition-<name>}`` filename tag — Radarr's parser groups it
    with the source on the same Movie row; Plex's library
    scanner groups by basename so it picks up the new file as a
    multi-version entry. The cross-system default."""
    from pathlib import Path
    from app.optimization.profile_schema import AlternativeVersion
    from app.optimization.worker import _alternative_version_path

    cfg = AlternativeVersion(layout="radarr_edition", name="Mobile")
    out = _alternative_version_path(
        source=Path("/media/Movies/Avatar (2009)/Avatar (2009).mkv"),
        container="mp4",
        cfg=cfg,
    )
    assert str(out) == (
        "/media/Movies/Avatar (2009)/Avatar (2009) {edition-Mobile}.mp4"
    )


def test_alternative_version_path_plex_versions() -> None:
    """``plex_versions`` writes the file under Plex's documented
    ``Plex Versions/<name>/`` subdirectory — Plex picks it up as
    a native Optimized Versions entry; Radarr / Sonarr ignore the
    subdir."""
    from pathlib import Path
    from app.optimization.profile_schema import AlternativeVersion
    from app.optimization.worker import _alternative_version_path

    cfg = AlternativeVersion(layout="plex_versions", name="Mobile")
    out = _alternative_version_path(
        source=Path("/media/Movies/Avatar (2009)/Avatar (2009).mkv"),
        container="mp4",
        cfg=cfg,
    )
    assert str(out) == (
        "/media/Movies/Avatar (2009)/Plex Versions/Mobile/Avatar (2009).mp4"
    )


def test_alternative_version_path_sibling_suffix() -> None:
    """``sibling_suffix`` is the lowest-common-denominator layout:
    same directory, ``<base> - <name>.<ext>``. Plex still groups
    by basename; the *arrs may or may not depending on their
    parser settings."""
    from pathlib import Path
    from app.optimization.profile_schema import AlternativeVersion
    from app.optimization.worker import _alternative_version_path

    cfg = AlternativeVersion(layout="sibling_suffix", name="HEVC")
    out = _alternative_version_path(
        source=Path("/media/Movies/Avatar (2009)/Avatar (2009).mkv"),
        container="mkv",
        cfg=cfg,
    )
    assert str(out) == (
        "/media/Movies/Avatar (2009)/Avatar (2009) - HEVC.mkv"
    )


def test_alternative_version_path_strips_leading_dot_from_container() -> None:
    """Operators sometimes supply the container with a leading
    dot (``.mp4``). Strip it so the filename has exactly one dot
    before the extension, never two."""
    from pathlib import Path
    from app.optimization.profile_schema import AlternativeVersion
    from app.optimization.worker import _alternative_version_path

    cfg = AlternativeVersion(layout="sibling_suffix", name="Mobile")
    out = _alternative_version_path(
        source=Path("/media/Movies/Avatar (2009)/Avatar (2009).mkv"),
        container=".mp4",
        cfg=cfg,
    )
    assert str(out).endswith(".mp4")
    assert ".." not in str(out)
