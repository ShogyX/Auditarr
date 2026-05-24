"""Built-in rules — seeded at startup (Stage 29).

A small, opinionated set of common audit rules that every Auditarr
installation gets out of the box. They cover situations that show
up across nearly every media library: orphaned files, oversized
remuxes, files without subtitles, ancient codecs that won't direct
play, etc.

# Why builtins exist

A fresh Auditarr installation with zero rules surfaces nothing
useful on the dashboard. Operators have to learn the DSL, write
their first rule, then wait for the next scan to see anything
flagged. That's a poor first run. Builtins make the system useful
the moment it's installed; operators can disable any they don't
want, or duplicate-and-edit any they want a variant of.

# Authority model

Built-in rules are owned by the codebase. At the API layer
(:mod:`app.api.v1.rules`) operators can:

  - Toggle ``enabled`` (turn one off for their installation)
  - Adjust ``priority`` (re-order without renaming)
  - Duplicate to create a writable custom variant

They cannot:

  - Rename or edit the body of a builtin (the codebase owns
    the canonical definition; an operator's local edit would be
    overwritten on the next startup re-seed anyway)
  - Delete a builtin (turn it off via ``enabled`` instead)

# Idempotency contract

:func:`register_builtin_rules` runs on every app startup. It must
be safe to call repeatedly — a restart shouldn't duplicate rules,
shouldn't clobber operator-driven ``enabled`` / ``priority``, and
shouldn't reset evaluation history. The function keys on rule
``name`` (which is unique) and applies a careful merge:

  - If a builtin with that name doesn't exist → INSERT.
  - If it exists and ``is_builtin=True`` → UPDATE only
    ``description`` and ``definition`` (the codebase-owned
    fields). Leave ``enabled``, ``priority``, ``last_*`` alone.
  - If it exists with ``is_builtin=False`` (operator collision —
    they created a custom rule with the same name as a future
    builtin we now want to ship) → leave the row untouched and
    log a warning. The operator's rule wins; we never silently
    promote a custom rule to builtin.

# Future extensions

Adding a new builtin: append a :class:`BuiltinRule` to
:data:`BUILTIN_RULES`. The next startup picks it up. Don't
rename existing builtins; that's effectively a delete-and-add
from the persistence layer's perspective and operators' tweaks
to the old row would be orphaned. If you must rename, do so via
a data migration that preserves the row id.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rule import Rule
from app.services.repositories import RuleRepository

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class BuiltinRule:
    """Codebase-owned rule definition.

    ``name`` is the unique key; ``description`` and ``definition``
    are the codebase-owned fields that get refreshed on every
    startup. ``priority`` is a default — operators can override it.

    ``client_scope`` (v1.10 sweep) — when set to ``"plex"`` or
    ``"jellyfin"``, the rule engine filters this rule out unless
    the operator's ``rules_client_target`` setting matches.
    ``None`` (the default) means the rule is universal.
    """

    name: str
    description: str
    priority: int
    definition: dict[str, Any]
    client_scope: str | None = None


# ── Curated builtin set ─────────────────────────────────────────
#
# Conservative on purpose: these should be uncontroversial wins
# that almost every library benefits from. Operators can disable
# any they don't want. Adding a new builtin is a deliberate
# decision — anything that would surprise an operator should be a
# suggestion (Stage 16) instead.
#
# Ordering is rough but stable: severity-elevation rules first,
# then tagging rules, then queue-optimization rules. The numeric
# priority spaces them out so operators can insert custom rules
# between them.

BUILTIN_RULES: tuple[BuiltinRule, ...] = (
    BuiltinRule(
        name="Orphaned files",
        description=(
            "Flag files the scanner can no longer find on disk. "
            "Orphans usually mean a media file was moved, renamed, "
            "or deleted outside Auditarr. Surfacing them as 'warn' "
            "lets the operator decide whether to remove the row."
        ),
        priority=10,
        definition={
            "match": {
                "all": [
                    {"field": "is_orphaned", "op": "eq", "value": True},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "orphaned"},
            ],
        },
    ),
    BuiltinRule(
        name="Unknown video codec",
        description=(
            "Media file whose probe didn't identify a video codec. "
            "Usually means the probe failed, the file is corrupt, "
            "or it's an audio-only file misclassified as video."
        ),
        priority=20,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": None},
                    {"field": "is_orphaned", "op": "eq", "value": False},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "info"},
                {"type": "add_tag", "tag": "no-video-codec"},
            ],
        },
    ),
    BuiltinRule(
        name="Legacy video codec (MPEG-2 / MPEG-4 Part 2)",
        description=(
            "Files using codecs that predate H.264. Almost no modern "
            "client direct-plays these efficiently. Tag for review; "
            "do not auto-queue optimization (the operator may have a "
            "deliberate reason — e.g. authentic vintage rips)."
        ),
        priority=30,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": ["mpeg2video", "mpeg4", "msmpeg4v3", "wmv3"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "info"},
                {"type": "add_tag", "tag": "legacy-codec"},
            ],
        },
    ),
    BuiltinRule(
        name="Very high bitrate (>40 Mbps)",
        description=(
            "Media files above 40 Mbps. Almost always a remux or an "
            "uncompressed transfer that could shrink dramatically "
            "with little quality loss. Flagged 'info' rather than "
            "'warn' because some operators deliberately keep remuxes."
        ),
        priority=40,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "bitrate_kbps", "op": "gt", "value": 40_000},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "info"},
                {"type": "add_tag", "tag": "very-high-bitrate"},
            ],
        },
    ),
    BuiltinRule(
        name="Missing subtitles (English audio)",
        description=(
            "English-language media with no subtitle track. Doesn't "
            "elevate severity — many operators don't want subtitles "
            "on everything — but tags so the operator can find them "
            "easily if they do want to bulk-fix."
        ),
        priority=50,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "has_subtitles", "op": "eq", "value": False},
                    {
                        "field": "audio_languages",
                        "op": "contains",
                        "value": "eng",
                    },
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "no-subtitles"},
            ],
        },
    ),
    BuiltinRule(
        name="Very small media file (<10 MB)",
        description=(
            "Media files under 10 MB. Often sample files, trailers, "
            "or extras that ended up in the main library directory. "
            "Tag for review."
        ),
        priority=60,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "size_bytes", "op": "lt", "value": 10_485_760},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "tiny-file"},
            ],
        },
    ),
    BuiltinRule(
        name="Probe failed",
        description=(
            "Media files where ffprobe returned an error. Usually "
            "means a corrupt or truncated file. Elevated to 'warn' "
            "so the operator notices. Enabled by default in Stage 06 "
            "(v1.7) now that ``probe_failed`` is a DSL field."
        ),
        priority=15,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    # Stage 06 (v1.7): the rule's match predicate
                    # finally has its missing piece. Pre-Stage-06
                    # this rule was a stub (matched every media
                    # file, tagged ``probe-failed-stub``) and
                    # shipped DISABLED-by-default. Stage 06 added
                    # ``probe_failed`` to ``SUPPORTED_FIELDS`` /
                    # ``BOOL_FIELDS`` so the rule can fire on the
                    # actual condition.
                    {"field": "probe_failed", "op": "eq", "value": True},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "probe-failed"},
            ],
        },
    ),
    # ── Stage 03 (v1.7) — Plex / Jellyfin compatibility, executables, junk
    # ──
    # Codec lists are honest about scope: they flag codecs known to
    # be universally unsupported by the named client (not "every
    # codec the web client doesn't direct-play"). See addendum B.2 —
    # Plex direct-play compat is client-dependent; this rule's
    # description acknowledges that.
    BuiltinRule(
        client_scope="plex",
        name="Plex incompatible video codec",
        description=(
            "Detects video codecs that Plex transcoding fails to "
            "direct-play on most clients. Plex direct-play "
            "compatibility varies by client; this rule flags codecs "
            "that are universally unsupported (msmpeg4v3, wmv3, "
            "mpeg2video, mpeg4, theora, mjpeg). Tagged "
            "'plex-incompatible-video' for operator triage."
        ),
        priority=35,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": [
                            "msmpeg4v3",
                            "wmv3",
                            "mpeg2video",
                            "mpeg4",
                            "theora",
                            "mjpeg",
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "plex-incompatible-video"},
            ],
        },
    ),
    BuiltinRule(
        client_scope="plex",
        name="Plex incompatible audio codec",
        description=(
            "Audio codecs that Plex cannot direct-play on most "
            "clients (truehd, dts-hd, dts:x, atrac3, wmav2, speex). "
            "Tagged 'plex-incompatible-audio' for operator triage."
        ),
        priority=45,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "audio_codec",
                        "op": "in",
                        "value": [
                            "truehd",
                            "dts-hd",
                            "dts:x",
                            "atrac3",
                            "wmav2",
                            "speex",
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "plex-incompatible-audio"},
            ],
        },
    ),
    BuiltinRule(
        client_scope="jellyfin",
        name="Jellyfin incompatible video codec",
        description=(
            "Video codecs Jellyfin transcoding struggles with across "
            "the common clients (wmv3, msmpeg4v3, mpeg4, theora, "
            "mjpeg). Tagged 'jellyfin-incompatible-video'."
        ),
        priority=55,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": [
                            "wmv3",
                            "msmpeg4v3",
                            "mpeg4",
                            "theora",
                            "mjpeg",
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "jellyfin-incompatible-video"},
            ],
        },
    ),
    BuiltinRule(
        client_scope="jellyfin",
        name="Jellyfin incompatible audio codec",
        description=(
            "Audio codecs Jellyfin direct-play does not support "
            "(truehd, dts-hd, dts:x, wmav2, speex). Tagged "
            "'jellyfin-incompatible-audio'."
        ),
        priority=65,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "audio_codec",
                        "op": "in",
                        "value": [
                            "truehd",
                            "dts-hd",
                            "dts:x",
                            "wmav2",
                            "speex",
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "jellyfin-incompatible-audio"},
            ],
        },
    ),
    BuiltinRule(
        name="Likely transcode trigger (4K HEVC 10-bit)",
        description=(
            "4K HEVC files almost always force a transcode on "
            "common direct-play targets (older Apple TVs, Chromecast "
            "with Google TV, some Roku models). This rule flags "
            "candidate files so operators considering a downscale "
            "profile can find them. Doesn't elevate to 'crit' "
            "because operators with capable hardware shouldn't be "
            "alarmed."
        ),
        priority=70,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": "hevc"},
                    {"field": "width", "op": "gte", "value": 3000},
                    {"field": "height", "op": "gte", "value": 1600},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "likely-transcode-trigger"},
            ],
        },
    ),
    BuiltinRule(
        name="Executable file in library",
        description=(
            "An executable in a media library is almost always "
            "wrong — a stray installer, a misplaced script, or in "
            "the worst case a malicious payload. The match list "
            "covers the common operating-system executables: exe, "
            "bat, cmd, ps1, sh, com, scr, msi, app, dmg. The "
            "scanner stores extensions WITHOUT a leading dot so "
            "the value list is dotless. Tagged "
            "'executable-in-library' at 'crit' severity."
        ),
        priority=73,
        definition={
            "match": {
                "all": [
                    # Extension storage is dotless (scanner strips
                    # the leading "." — see services/media/scanner.py).
                    {
                        "field": "extension",
                        "op": "in",
                        "value": [
                            "exe",
                            "bat",
                            "cmd",
                            "ps1",
                            "sh",
                            "com",
                            "scr",
                            "msi",
                            "app",
                            "dmg",
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "executable-in-library"},
            ],
        },
    ),
    BuiltinRule(
        name="Non-media file extension",
        description=(
            "Files whose extension marks them as junk (txt, log, "
            "nfo offshoots, leftover .part / .crdownload). Stage 05 "
            "introduces the 'junk' category cleanly via the "
            "extension-classifier; until then the rule sits enabled "
            "but matches nothing because no file is ever categorised "
            "as 'junk'. The contract ships now so a future toggle "
            "doesn't need a code change to start firing."
        ),
        priority=75,
        definition={
            "match": {
                "all": [
                    # Stage 05 introduces the 'junk' category. Until
                    # then this matches zero rows — see
                    # DISABLED_BY_DEFAULT below.
                    {"field": "category", "op": "eq", "value": "junk"},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "junk-extension"},
            ],
        },
    ),
    # Stage 06 (v1.7) — VirusTotal-driven rule. Per plan §364:
    # severity ``crit``, matches ``vt_status in [malicious,
    # suspicious]``. The ``vt_status`` field was added to
    # ``SUPPORTED_FIELDS`` in Stage 06; the column on
    # ``MediaFile`` (migration 0024) is populated by the
    # VirusTotal plugin once Stage 10 wires it. Pre-Stage-10
    # this rule matches no rows (the column is NULL for every
    # file), so shipping it enabled is safe.
    BuiltinRule(
        name="VirusTotal non-clean",
        description=(
            "Files where VirusTotal returned malicious or suspicious "
            "verdicts. Escalates to 'crit' so the operator notices "
            "immediately. Populated by the VirusTotal plugin once "
            "configured; matches no files until then."
        ),
        priority=10,  # earliest — VT verdicts should fire before
        # any cosmetic codec rules so the crit severity wins
        # aggregation.
        definition={
            "match": {
                "field": "vt_status",
                "op": "in",
                "value": ["malicious", "suspicious"],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "virustotal-non-clean"},
            ],
        },
    ),
    # ── v1.9 Stage 4.7 — Plex / Jellyfin compat rules ────────────
    #
    # Three rules covering the spectrum of "this might transcode" →
    # "this WILL transcode" → "this won't play at all". PLAN.md
    # described these as templates (per Stage 4.4); shipping them
    # as plain builtins for now since the rule_templates table
    # isn't yet in place. When Stage 4.4 lands, these three rows
    # migrate automatically (same name-keyed seed path as every
    # other builtin).
    #
    # Schema limitations: the v1.9 MediaFile model doesn't carry
    # pix_fmt (for 10-bit detection), HDR/Dolby Vision flags, or
    # detailed audio profile (DTS-HD MA vs DTS regular). We use
    # the fields we DO have (video_codec, audio_codec, container,
    # width, height) to approximate. False negatives are accepted
    # — when ffprobe is extended (a future stage), the rule
    # definitions tighten.
    BuiltinRule(
        name="Likely transcode (Plex/Jellyfin)",
        description=(
            "Files that often force a transcode on common direct-"
            "play targets: HEVC at 1080p+ (older clients lack "
            "hardware decode), AC3 5.1 audio (many browser players "
            "won't decode it natively). Surfacing these helps "
            "operators decide whether to maintain alternate "
            "downscaled copies for those clients."
        ),
        priority=75,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "any": [
                            {
                                "all": [
                                    {"field": "video_codec", "op": "eq", "value": "hevc"},
                                    {"field": "height", "op": "gte", "value": 1080},
                                ],
                            },
                            {"field": "audio_codec", "op": "eq", "value": "ac3"},
                            {"field": "audio_codec", "op": "eq", "value": "eac3"},
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "likely-transcode"},
            ],
        },
    ),
    BuiltinRule(
        name="Always transcode (Plex/Jellyfin)",
        description=(
            "Files that essentially always trigger a server-side "
            "transcode on Plex/Jellyfin: 4K HEVC content (very few "
            "client devices direct-play 4K HEVC), DTS-HD MA "
            "(approximated as audio_codec 'dts'; most browser "
            "and mobile clients lack the decoder). Elevates to "
            "'high' so the operator notices these clusters when "
            "their server is CPU-bound during peak playback."
        ),
        priority=72,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "any": [
                            {
                                "all": [
                                    {"field": "video_codec", "op": "eq", "value": "hevc"},
                                    {"field": "width", "op": "gte", "value": 3000},
                                    {"field": "height", "op": "gte", "value": 1600},
                                ],
                            },
                            {"field": "audio_codec", "op": "eq", "value": "dts"},
                            {"field": "audio_codec", "op": "eq", "value": "truehd"},
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "always-transcode"},
            ],
        },
    ),
    BuiltinRule(
        name="Unplayable / Unsupported (Plex/Jellyfin)",
        description=(
            "Files that won't direct-play on most clients AND will "
            "often fail to transcode cleanly. MPEG-2 video in an "
            "MP4 container is a known incompatibility (the muxer "
            "is wrong); Bink video and Vorbis-in-MP4 are similar "
            "edge cases. Elevates to 'crit' so the operator can "
            "remux/recode before a user hits the failure."
        ),
        priority=15,  # very early — these are real "this is broken"
        # signals, not preference-driven.
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "any": [
                            {
                                "all": [
                                    {"field": "video_codec", "op": "eq", "value": "mpeg2video"},
                                    {"field": "container", "op": "eq", "value": "mov"},
                                ],
                            },
                            {"field": "video_codec", "op": "eq", "value": "bink"},
                            {"field": "video_codec", "op": "eq", "value": "binkvideo"},
                            {
                                "all": [
                                    {"field": "audio_codec", "op": "eq", "value": "vorbis"},
                                    {"field": "container", "op": "eq", "value": "mov"},
                                ],
                            },
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "unplayable"},
            ],
        },
    ),
    # ── v1.10 sweep — imported rule catalog (no-scanner-gap subset) ──
    #
    # The Excel rules catalog the operator supplied includes 53 rules
    # that can fire against fields the scanner already exposes
    # (container, video_codec, audio_codec, width/height, bitrate,
    # is_orphaned, has_subtitles, …). Those land here as builtins.
    # The remaining 110 rules in the catalog need scanner expansion
    # (profile / level / bit_depth / pix_fmt / side_data) and ship
    # in a follow-up PR once those columns exist.
    #
    # Rules where Plex and Jellyfin disagree on severity ship as a
    # SCOPED builtin: ``client_scope="plex"`` (or jellyfin) plus
    # the appropriate severity for that client. The rule engine
    # filters them by the ``rules_client_target`` runtime setting.
    # Universal rules (same severity both clients) leave
    # ``client_scope`` as ``None`` (the default).
    BuiltinRule(
        name="Container: AVI (legacy)",
        description=(
            "Legacy AVI container — bad index / timestamp handling on "
            "most modern clients. Usually transcodes; remux to MKV if "
            "the codecs allow."
        ),
        priority=50,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "container", "op": "eq", "value": "avi"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "avi-container"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: WMV / ASF (legacy)",
        description=(
            "Microsoft legacy WMV/ASF container — unsupported on web "
            "and most mobile clients. Always transcodes."
        ),
        priority=51,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "container", "op": "eq", "value": "asf"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "wmv-container"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: MPEG-TS / M2TS",
        description=(
            "Broadcast / Blu-ray stream container — PCR / PTS drift "
            "causes A/V sync issues on direct-play. Remux to MKV "
            "where possible."
        ),
        priority=52,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "container", "op": "eq", "value": "mpegts"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "mpegts-container"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: VOB / DVD VIDEO_TS",
        description=(
            "Raw DVD object — SD only, always transcodes. Almost "
            "always worth re-encoding to H.264 in MP4."
        ),
        priority=53,
        definition={
            "match": {
                "all": [
                    {"field": "extension", "op": "eq", "value": "vob"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "vob"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: ISO image",
        description=(
            "Raw disc image — not playable by Plex / Jellyfin "
            "directly. Extract to MKV / MP4 first."
        ),
        priority=54,
        definition={
            "match": {
                "all": [
                    {"field": "extension", "op": "eq", "value": "iso"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "iso-image"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: FLV (legacy)",
        description=(
            "Flash video container — unsupported on every modern "
            "client. Re-encode to H.264 / MP4."
        ),
        priority=55,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "container", "op": "eq", "value": "flv"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "flv-container"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: OGM (legacy)",
        description=(
            "OGG-based legacy container; obsolete in favour of MKV. "
            "Always transcodes."
        ),
        priority=56,
        definition={
            "match": {
                "all": [
                    {"field": "extension", "op": "eq", "value": "ogm"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "ogm-container"},
            ],
        },
    ),
    BuiltinRule(
        name="Container: WebM (Plex client)",
        description=(
            "WebM direct-plays on Jellyfin but Plex's iOS / tvOS "
            "clients transcode. Plex-only severity bump."
        ),
        priority=57,
        client_scope="plex",
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "container", "op": "eq", "value": "webm"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "webm"},
            ],
        },
    ),
    BuiltinRule(
        name="Video codec: VC-1",
        description=(
            "Microsoft VC-1 video — common on early Blu-ray rips. "
            "Most modern hardware decoders don't accelerate it; some "
            "clients transcode."
        ),
        priority=60,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": "vc1"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "vc1"},
            ],
        },
    ),
    BuiltinRule(
        name="Video codec: ProRes",
        description=(
            "Apple ProRes — production codec, never direct-plays. "
            "Always transcodes; consider re-encoding for library use."
        ),
        priority=61,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": "prores"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "prores"},
            ],
        },
    ),
    BuiltinRule(
        name="Video codec: DNxHR / DNxHD",
        description=(
            "Avid editing codec — production-quality, never direct-"
            "plays. Always transcodes."
        ),
        priority=62,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": ["dnxhd", "dnxhr"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "dnx"},
            ],
        },
    ),
    BuiltinRule(
        name="Video codec: CineForm",
        description=(
            "GoPro CineForm intermediate — production codec, always "
            "transcodes on direct-play."
        ),
        priority=63,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": "cfhd"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "cineform"},
            ],
        },
    ),
    BuiltinRule(
        name="Video codec: RealVideo (unplayable)",
        description=(
            "RealVideo — obsolete codec from the RealMedia era. "
            "ffmpeg can decode but no Plex / Jellyfin client renders "
            "the output cleanly. Re-encode to H.264."
        ),
        priority=64,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": ["rv10", "rv20", "rv30", "rv40"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "realvideo"},
            ],
        },
    ),
    BuiltinRule(
        name="Video codec: Theora (legacy)",
        description=(
            "Xiph Theora — legacy open codec; every modern client "
            "transcodes."
        ),
        priority=65,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": "theora"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "theora"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: TrueHD",
        description=(
            "Dolby TrueHD — lossless audio. Plex and Jellyfin both "
            "transcode on every client without TrueHD-capable HDMI "
            "passthrough. Tag for review."
        ),
        priority=70,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_codec", "op": "eq", "value": "truehd"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "truehd"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: ALAC",
        description=(
            "Apple Lossless — most clients transcode to AAC."
        ),
        priority=71,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_codec", "op": "eq", "value": "alac"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "alac"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: PCM (uncompressed)",
        description=(
            "Uncompressed PCM audio — usually transcoded to save "
            "bandwidth. Sometimes intentional on archival rips."
        ),
        priority=72,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "audio_codec",
                        "op": "in",
                        "value": [
                            "pcm_s16le",
                            "pcm_s16be",
                            "pcm_s24le",
                            "pcm_s24be",
                            "pcm_s32le",
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "pcm-audio"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: Opus (Plex client)",
        description=(
            "Opus direct-plays on Jellyfin but Plex's older clients "
            "transcode. Plex-only severity bump."
        ),
        priority=73,
        client_scope="plex",
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_codec", "op": "eq", "value": "opus"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "opus"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: Vorbis (Plex client)",
        description=(
            "Vorbis direct-plays on Jellyfin but Plex's web / mobile "
            "clients transcode. Plex-only severity bump."
        ),
        priority=74,
        client_scope="plex",
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_codec", "op": "eq", "value": "vorbis"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "vorbis"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: WMA (legacy)",
        description=(
            "Windows Media Audio — legacy codec; every modern client "
            "transcodes."
        ),
        priority=75,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "audio_codec",
                        "op": "in",
                        "value": ["wmav1", "wmav2", "wmapro", "wmalossless"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "wma"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio codec: AMR (voice-grade)",
        description=(
            "AMR / AMR-WB — voice-grade audio common in phone "
            "recordings. Always transcodes; usually not the intended "
            "soundtrack for a library file."
        ),
        priority=76,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "audio_codec",
                        "op": "in",
                        "value": ["amr_nb", "amr_wb", "amrnb", "amrwb"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "amr"},
            ],
        },
    ),
    BuiltinRule(
        name="Resolution: 2160p (4K)",
        description=(
            "2160p / 4K media often triggers a transcode on bandwidth-"
            "limited clients. Tagged so the operator can see the "
            "library's 4K footprint at a glance."
        ),
        priority=80,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "height", "op": "gte", "value": 2000},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "4k"},
            ],
        },
    ),
    BuiltinRule(
        name="Dolby Vision: Profile 4 (unplayable)",
        description=(
            "Dolby Vision Profile 4 (MKV+EL) — no Plex / Jellyfin "
            "client handles this profile cleanly. Re-mux to a "
            "supported profile (5 / 7 / 8) is the typical fix."
        ),
        priority=85,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "tags", "op": "contains", "value": "dv-profile-4"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "dv-unplayable"},
            ],
        },
    ),
    BuiltinRule(
        name="Dolby Vision: Profile 6 (unplayable)",
        description=(
            "Dolby Vision Profile 6 (MKV+EL DV-only) — same problem "
            "as profile 4. Re-mux to a supported profile."
        ),
        priority=86,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "tags", "op": "contains", "value": "dv-profile-6"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "crit"},
                {"type": "add_tag", "tag": "dv-unplayable"},
            ],
        },
    ),
    BuiltinRule(
        name="Zero / missing bitrate",
        description=(
            "Probe returned no bitrate or a zero value. Usually "
            "means a corrupt header or a streaming-source rip that "
            "didn't carry a CBR/VBR signal. Some clients refuse to "
            "estimate and transcode instead."
        ),
        priority=90,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "bitrate_kbps", "op": "lte", "value": 0},
                    {"field": "video_codec", "op": "ne", "value": None},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "zero-bitrate"},
            ],
        },
    ),
    BuiltinRule(
        name="HEVC in AVI",
        description=(
            "HEVC video in an AVI container — AVI doesn't support "
            "HEVC bitstreams cleanly. Always transcodes; remux to MKV."
        ),
        priority=95,
        definition={
            "match": {
                "all": [
                    {"field": "container", "op": "eq", "value": "avi"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": ["hevc", "h265"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "hevc-in-avi"},
            ],
        },
    ),
    BuiltinRule(
        name="TrueHD in MP4",
        description=(
            "TrueHD audio in an MP4 container — neither Plex nor "
            "Jellyfin direct-plays this; the muxer is wrong. Remux "
            "to MKV or re-encode the audio."
        ),
        priority=96,
        definition={
            "match": {
                "all": [
                    {"field": "container", "op": "eq", "value": "mp4"},
                    {"field": "audio_codec", "op": "eq", "value": "truehd"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "truehd-in-mp4"},
            ],
        },
    ),
    BuiltinRule(
        name="Opus in MP4",
        description=(
            "Opus audio in an MP4 container — not a supported "
            "combination on most clients. Remux to MKV or re-encode."
        ),
        priority=97,
        definition={
            "match": {
                "all": [
                    {"field": "container", "op": "eq", "value": "mp4"},
                    {"field": "audio_codec", "op": "eq", "value": "opus"},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "opus-in-mp4"},
            ],
        },
    ),
    # ── v1.10 sweep — catalog rules that depend on ffprobe-
    # expansion fields (migration 0039). These match against the
    # new ``video_profile`` / ``bit_depth`` / ``is_hdr10`` / DV /
    # subtitle-codec / etc. columns. Rules need a re-probe to
    # populate the new columns; until that runs they simply don't
    # match (the engine treats ``None != value`` correctly).
    BuiltinRule(
        name="Video: H.264 Hi10P (10-bit)",
        description=(
            "10-bit H.264 — anime profile that almost no hardware "
            "decoder accelerates. Always transcodes on direct-play."
        ),
        priority=100,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "video_codec", "op": "eq", "value": "h264"},
                    {"field": "bit_depth", "op": "gte", "value": 10},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "h264-10bit"},
            ],
        },
    ),
    BuiltinRule(
        name="Video: HEVC Main 10",
        description=(
            "HEVC Main 10 — 10-bit HEVC. Direct-plays on capable "
            "hardware; otherwise transcodes on older clients."
        ),
        priority=101,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": ["hevc", "h265"],
                    },
                    {"field": "bit_depth", "op": "gte", "value": 10},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "hevc-main10"},
            ],
        },
    ),
    BuiltinRule(
        name="Video: HEVC RExt (12-bit / 4:4:4)",
        description=(
            "HEVC Range Extensions profile — 12-bit or 4:4:4 chroma. "
            "Decoders that support Main 10 still transcode RExt."
        ),
        priority=102,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "video_codec",
                        "op": "in",
                        "value": ["hevc", "h265"],
                    },
                    {
                        "any": [
                            {"field": "bit_depth", "op": "gte", "value": 12},
                            {
                                "field": "chroma_subsampling",
                                "op": "in",
                                "value": ["4:2:2", "4:4:4"],
                            },
                        ],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "hevc-rext"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio: DTS-HD MA (lossless)",
        description=(
            "DTS-HD Master Audio — lossless DTS variant. Always "
            "transcodes without DTS-HD-capable HDMI passthrough."
        ),
        priority=110,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_codec", "op": "eq", "value": "dts"},
                    {
                        "field": "audio_profile",
                        "op": "in",
                        "value": ["DTS-HD MA", "DTS-HD Master Audio"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "dts-hd-ma"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio: HE-AAC (Plex client)",
        description=(
            "AAC HE / HE v2 — Plex transcodes these to AAC-LC on "
            "many mobile clients; Jellyfin direct-plays."
        ),
        priority=111,
        client_scope="plex",
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_codec", "op": "eq", "value": "aac"},
                    {
                        "field": "audio_profile",
                        "op": "in",
                        "value": ["HE-AAC", "HE-AAC v2", "AAC HE", "AAC HE v2"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "he-aac"},
            ],
        },
    ),
    BuiltinRule(
        name="Audio: 7.1 surround channel count",
        description=(
            "7.1 surround (8 channels) — some clients down-mix when "
            "the output device doesn't carry 8 channels."
        ),
        priority=112,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "audio_channels", "op": "eq", "value": 8},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "7.1-surround"},
            ],
        },
    ),
    BuiltinRule(
        name="HDR: HDR10",
        description=(
            "HDR10 — static HDR metadata (SMPTE 2084 + BT.2020). "
            "Tonemaps on SDR clients; direct-plays on HDR-capable."
        ),
        priority=120,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "is_hdr10", "op": "eq", "value": True},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "hdr10"},
            ],
        },
    ),
    BuiltinRule(
        name="HDR: HDR10+",
        description=(
            "HDR10+ dynamic metadata. Capable clients use the "
            "metadata; others fall back to HDR10."
        ),
        priority=121,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "is_hdr10plus", "op": "eq", "value": True},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "hdr10plus"},
            ],
        },
    ),
    BuiltinRule(
        name="HDR: HLG (broadcast)",
        description=(
            "Hybrid Log-Gamma HDR — BBC / NHK broadcast standard. "
            "Modern smart TVs and Plex / Jellyfin handle it; some "
            "browsers tone-map."
        ),
        priority=122,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "is_hlg", "op": "eq", "value": True},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "hlg"},
            ],
        },
    ),
    BuiltinRule(
        name="Dolby Vision: Profile 5",
        description=(
            "DV profile 5 (DV-only). Plays on DV-capable clients; "
            "non-DV clients see green-tinted picture without "
            "tonemapping."
        ),
        priority=130,
        definition={
            "match": {
                "all": [
                    {"field": "is_dovi", "op": "eq", "value": True},
                    {"field": "dovi_profile", "op": "eq", "value": 5},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "dv-profile-5"},
            ],
        },
    ),
    BuiltinRule(
        name="Dolby Vision: Profile 7 (FEL / MEL)",
        description=(
            "DV profile 7 — dual-layer DV (BL+EL+RPU). Plex requires "
            "Plex Pass + DV-capable HDMI passthrough; Jellyfin "
            "depends on the client."
        ),
        priority=131,
        definition={
            "match": {
                "all": [
                    {"field": "is_dovi", "op": "eq", "value": True},
                    {"field": "dovi_profile", "op": "eq", "value": 7},
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "dv-profile-7"},
            ],
        },
    ),
    BuiltinRule(
        name="Dolby Vision: Profile 8 (single-layer)",
        description=(
            "DV profile 8 — single-layer DV with HDR10 fallback. "
            "Direct-plays on DV-capable clients; falls back to HDR10 "
            "elsewhere. ``dovi_bl_compat_id`` distinguishes 8.1 / "
            "8.2 / 8.4 if needed."
        ),
        priority=132,
        definition={
            "match": {
                "all": [
                    {"field": "is_dovi", "op": "eq", "value": True},
                    {"field": "dovi_profile", "op": "eq", "value": 8},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "dv-profile-8"},
            ],
        },
    ),
    BuiltinRule(
        name="Subtitle: PGS / VOBSUB (image-based)",
        description=(
            "Image-based subtitles (Blu-ray PGS / DVD VOBSUB). "
            "Every modern client transcodes the video to burn-in "
            "the subtitle; impacts bandwidth + CPU."
        ),
        priority=140,
        definition={
            "match": {
                "any": [
                    {
                        "field": "subtitle_codec",
                        "op": "in",
                        "value": ["hdmv_pgs_subtitle", "dvd_subtitle", "dvdsub", "pgssub"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "image-subs"},
            ],
        },
    ),
    BuiltinRule(
        name="Subtitle: ASS / SSA (Plex client)",
        description=(
            "ASS / SSA styled subtitles — Plex always transcodes "
            "the video to burn them in; Jellyfin honours them on "
            "most clients."
        ),
        priority=141,
        client_scope="plex",
        definition={
            "match": {
                "any": [
                    {
                        "field": "subtitle_codec",
                        "op": "in",
                        "value": ["ass", "ssa"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "high"},
                {"type": "add_tag", "tag": "ass-subs"},
            ],
        },
    ),
    BuiltinRule(
        name="Interlaced video",
        description=(
            "Interlaced content (TT / BB / TB / BT field order). "
            "Modern Plex / Jellyfin clients deinterlace via the "
            "transcoder; tag for review since deinterlacing has "
            "quality + CPU trade-offs."
        ),
        priority=150,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {
                        "field": "field_order",
                        "op": "in",
                        "value": ["tt", "bb", "tb", "bt"],
                    },
                ],
            },
            "actions": [
                {"type": "set_severity", "severity": "warn"},
                {"type": "add_tag", "tag": "interlaced"},
            ],
        },
    ),
    BuiltinRule(
        name="Variable frame rate (VFR)",
        description=(
            "VFR content — some clients struggle with A/V sync on "
            "variable-rate streams. CFR rips usually direct-play "
            "more reliably."
        ),
        priority=151,
        definition={
            "match": {
                "all": [
                    {"field": "category", "op": "eq", "value": "media"},
                    {"field": "framerate_mode", "op": "eq", "value": "vfr"},
                ],
            },
            "actions": [
                {"type": "add_tag", "tag": "vfr"},
            ],
        },
    ),
    # ── v1.10 sweep — full spreadsheet catalog import ───────
    # 45 rules auto-translated from the operator-supplied rules
    # spreadsheet by /tmp/rules_gen/translate.py. Generator log
    # at /tmp/rules_gen/log.txt lists the 82 catalog entries
    # the translator couldn't lower (client/server-context rules
    # that can't fire as per-file matchers; rules needing ffprobe
    # fields the scanner still doesn't capture like has_index /
    # moov_position / dts_continuity). Those remain as scanner-
    # expansion follow-ups; this batch covers every spreadsheet
    # rule that maps cleanly onto the existing field set.
    BuiltinRule(
        name='Catalog: video.h264.constrained_baseline (Plex)',
        description='Plex skips hw-decode for Constrained Baseline; falls back to CPU. Remediation: Re-encode to Main or High if hw-transcode is needed.',
        priority=200,
        client_scope='plex',
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'field': 'video_profile', 'op': 'eq', 'value': 'Constrained Baseline'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-h264-constrained-baseline'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.extended',
        description='Rare; most hardware decoders skip it. Remediation: Re-encode to High or Main.',
        priority=201,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'field': 'video_profile', 'op': 'eq', 'value': 'Extended'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-h264-extended'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.high10',
        description='10-bit H.264 - zero consumer hardware decode support; always transcodes. Remediation: Re-encode to HEVC Main 10 (preferred) or H.264 High 8-bit.',
        priority=202,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'any': [{'field': 'video_profile', 'op': 'eq', 'value': 'High 10'}, {'field': 'bit_depth', 'op': 'eq', 'value': 10}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-h264-high10'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.mvc_3d',
        description='3D Blu-ray MVC stream - not supported. Remediation: Extract base view and re-encode 2D.',
        priority=203,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'field': 'video_profile', 'op': 'in', 'value': ['Multiview High', 'Stereo High']}]},
            "actions": [{'type': 'set_severity', 'severity': 'crit'}, {'type': 'add_tag', 'tag': 'video-h264-mvc-3d'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.level_high',
        description='Level 4.2+ exceeds many TV/console hw decoders (Roku, older Samsung). Remediation: Re-encode at Level 4.0/4.1 or transcode on the fly.',
        priority=204,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'field': 'video_level', 'op': 'gte', 'value': 42}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-h264-level-high'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.level_over_51',
        description='Beyond Level 5.1 - hard ceiling for most consumer hardware decoders. Remediation: Re-encode at Level 5.1 or move to HEVC.',
        priority=205,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'field': 'video_level', 'op': 'gte', 'value': 52}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-h264-level-over-51'}],
        },
    ),
    # video.h264.level_mismatch dropped — references a synthetic
    # ``required_level`` field that depends on resolution+bitrate
    # cross-checks the engine doesn't support without dedicated
    # logic. Operators who care can author a custom rule with an
    # explicit threshold.
    BuiltinRule(
        name='Catalog: video.hevc.main10',
        description='Required for 4K HDR - supported by most modern hw but inconsistent on Android TV. Remediation: None unless targeting old hardware.',
        priority=207,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'video_profile', 'op': 'eq', 'value': 'Main 10'}, {'field': 'bit_depth', 'op': 'eq', 'value': 10}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-hevc-main10'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.hevc.main12',
        description='12-bit HEVC - near-zero consumer hw support. Remediation: Re-encode to Main 10.',
        priority=208,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'any': [{'field': 'video_profile', 'op': 'eq', 'value': 'Main 12'}, {'field': 'bit_depth', 'op': 'eq', 'value': 12}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-hevc-main12'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.av1.main',
        description='AV1 needs RTX 30+/Arc/RDNA2+/M3+ to hw-decode. Plex AV1 encode locked behind Plex Pass. Remediation: Keep AV1 only if all clients have hw-decode; else re-encode to HEVC.',
        priority=209,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'av1'}, {'field': 'video_profile', 'op': 'eq', 'value': 'Main'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-av1-main'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.av1.high',
        description='AV1 High profile - no consumer hw decode support. Remediation: Re-encode to AV1 Main or HEVC.',
        priority=210,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'av1'}, {'field': 'video_profile', 'op': 'eq', 'value': 'High'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-av1-high'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.av1.professional',
        description='AV1 Professional - no consumer hardware decodes this. Remediation: Re-encode.',
        priority=211,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'av1'}, {'field': 'video_profile', 'op': 'eq', 'value': 'Professional'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-av1-professional'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.vp9.p2',
        description='HDR VP9 - hw decode patchy outside Chromecast Ultra and newer Android. Remediation: If HDR not required, re-encode to Profile 0.',
        priority=212,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'vp9'}, {'any': [{'field': 'video_profile', 'op': 'eq', 'value': 'Profile 2'}, {'field': 'bit_depth', 'op': 'in', 'value': [10, 12]}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-vp9-p2'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.vp9.p1_p3',
        description='VP9 4:2:2/4:4:4 unsupported on consumer hw. Remediation: Re-encode to Profile 0.',
        priority=213,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'vp9'}, {'field': 'video_profile', 'op': 'in', 'value': ['Profile 1', 'Profile 3']}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-vp9-p1-p3'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.mpeg2',
        description='DVD/broadcast era - software-decoded on most clients. Remediation: Re-encode to H.264.',
        priority=214,
        definition={
            "match": {'field': 'video_codec', 'op': 'eq', 'value': 'mpeg2video'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-mpeg2'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.mpeg4_asp',
        description='DivX/Xvid era - very limited hw decode. Remediation: Re-encode to H.264.',
        priority=215,
        definition={
            "match": {'field': 'video_codec', 'op': 'eq', 'value': 'mpeg4'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'video-mpeg4-asp'}],
        },
    ),
    BuiltinRule(
        name='Catalog: resolution.uhd_1440',
        description='Non-standard for TV - many TVs reject and force transcode. Remediation: Re-encode to 1080p or 2160p.',
        priority=216,
        definition={
            "match": {'all': [{'field': 'height', 'op': 'gte', 'value': 1300}, {'field': 'height', 'op': 'lt', 'value': 2000}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'resolution-uhd-1440'}],
        },
    ),
    BuiltinRule(
        name='Catalog: resolution.dci_4k',
        description='DCI 4K width exceeds many consumer hw decoders (max 3840). Remediation: Crop/scale to UHD 3840x2160.',
        priority=217,
        definition={
            "match": {'field': 'width', 'op': 'eq', 'value': 4096},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'resolution-dci-4k'}],
        },
    ),
    BuiltinRule(
        name='Catalog: resolution.anamorphic_sar',
        description='Anamorphic flags ignored by Samsung Tizen TVs - shows wrong aspect ratio. Remediation: Re-encode to square pixels at correct DAR.',
        priority=218,
        definition={
            "match": {'field': 'sample_aspect_ratio', 'op': 'ne', 'value': '1:1'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'resolution-anamorphic-sar'}],
        },
    ),
    BuiltinRule(
        name='Catalog: framerate.high_120',
        description='Gaming content - few clients support; transcoded down. Remediation: Re-encode to 60 fps if target is TV.',
        priority=219,
        definition={
            "match": {'field': 'framerate', 'op': 'gte', 'value': 100},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'framerate-high-120'}],
        },
    ),
    BuiltinRule(
        name='Catalog: framerate.interlaced',
        description='Interlaced streams (TFF/BFF) are deinterlaced server-side - always transcode. Remediation: Deinterlace with yadif/bwdif and re-encode progressive.',
        priority=220,
        definition={
            "match": {'field': 'field_order', 'op': 'in', 'value': ['tt', 'bb', 'tb', 'bt']},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'framerate-interlaced'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.p8_1 (Jellyfin)',
        description='Most compatible DV profile - HDR10 fallback works on non-DV clients. Remediation: None.',
        priority=221,
        client_scope='jellyfin',
        definition={
            "match": {'all': [{'field': 'dovi_profile', 'op': 'eq', 'value': 8}, {'field': 'dovi_bl_compat_id', 'op': 'eq', 'value': 1}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'dolby-vision-p8-1'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.p8_2',
        description='SDR-compat base layer - non-DV clients see SDR instead of HDR10. Remediation: Convert to P8.1 if HDR10 fallback wanted.',
        priority=222,
        definition={
            "match": {'all': [{'field': 'dovi_profile', 'op': 'eq', 'value': 8}, {'field': 'dovi_bl_compat_id', 'op': 'eq', 'value': 2}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'dolby-vision-p8-2'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.p8_4',
        description='HLG-compatible BL - rare; few clients route correctly. Remediation: Convert to P8.1.',
        priority=223,
        definition={
            "match": {'all': [{'field': 'dovi_profile', 'op': 'eq', 'value': 8}, {'field': 'dovi_bl_compat_id', 'op': 'eq', 'value': 4}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'dolby-vision-p8-4'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.p10_av1',
        description='DV-over-AV1 - almost no playback support in 2026. Remediation: Re-encode HDR10 or HEVC P8.1.',
        priority=224,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'av1'}, {'field': 'dovi_profile', 'op': 'eq', 'value': 10}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'dolby-vision-p10-av1'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.aac_hev2',
        description='Parametric stereo - some clients drop to mono. Remediation: Re-encode to AAC-LC.',
        priority=225,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'aac'}, {'field': 'audio_profile', 'op': 'eq', 'value': 'HE-AACv2'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-aac-hev2'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.mp2',
        description='Broadcast/DVB audio - remuxes on most clients. Remediation: Convert to AAC.',
        priority=226,
        definition={
            "match": {'field': 'audio_codec', 'op': 'eq', 'value': 'mp2'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-mp2'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.eac3',
        description='Streaming Atmos carrier - client toggle needed on many devices. Remediation: None if clients support; else convert to AC3.',
        priority=227,
        definition={
            "match": {'field': 'audio_codec', 'op': 'eq', 'value': 'eac3'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-eac3'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.truehd_header_bug',
        description='MakeMKV bug writes channels=0/layout=0 - Plex falls back to 2.0 instead of 7.1. Remediation: Edit Channels=8 + ChannelPositions in MKVToolNix.',
        priority=228,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'truehd'}, {'any': [{'field': 'audio_channels', 'op': 'eq', 'value': 0}, {'field': 'audio_channel_layout', 'op': 'eq', 'value': ''}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-truehd-header-bug'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.dts',
        description='TV passthrough inconsistent - Roku and most browsers transcode. Remediation: Add AC3 fallback for non-DTS clients.',
        priority=229,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'dts'}, {'field': 'audio_profile', 'op': 'eq', 'value': 'DTS'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-dts'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.dts_es',
        description='Rare DTS 6.1 - usually downmixes. Remediation: None.',
        priority=230,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'dts'}, {'field': 'audio_profile', 'op': 'eq', 'value': 'DTS-ES'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-dts-es'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.dts_hd_hra',
        description='Lossy hi-res DTS - transcoded on most clients. Remediation: Provide AC3 fallback.',
        priority=231,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'dts'}, {'field': 'audio_profile', 'op': 'eq', 'value': 'DTS-HD HRA'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'audio-dts-hd-hra'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.channels_layout_mismatch',
        description='Channels=6 but layout reported as 5.0 (or similar) - downmixer breaks center/LFE. Remediation: Re-mux with corrected layout.',
        priority=232,
        definition={
            "match": {'field': 'audio_channels', 'op': 'ne', 'value': 'layout.channel_count'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'audio-channels-layout-mismatch'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.channels_overcount',
        description='Header lies about channel count for codec (e.g. ac3 > 6, mp3 > 2). Remediation: Re-encode.',
        priority=233,
        definition={
            "match": {'any': [{'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'ac3'}, {'field': 'audio_channels', 'op': 'gt', 'value': 6}]}, {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'mp3'}, {'field': 'audio_channels', 'op': 'gt', 'value': 2}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'audio-channels-overcount'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.vobsub',
        description='DVD image subs - burn-in usually required. Remediation: OCR to SRT.',
        priority=234,
        definition={
            "match": {'field': 'subtitle_codec', 'op': 'eq', 'value': 'dvd_subtitle'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'subtitle-vobsub'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.dvb_sub',
        description='Broadcast image subs. Remediation: OCR to SRT.',
        priority=235,
        definition={
            "match": {'field': 'subtitle_codec', 'op': 'eq', 'value': 'dvb_subtitle'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'subtitle-dvb-sub'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.teletext',
        description='Teletext page-mode subs - server-side decode required. Remediation: Convert to SRT.',
        priority=236,
        definition={
            "match": {'field': 'subtitle_codec', 'op': 'eq', 'value': 'dvb_teletext'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'subtitle-teletext'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.microdvd',
        description='Frame-based timing - unstable across framerate changes. Remediation: Convert to SRT.',
        priority=237,
        definition={
            "match": {'field': 'subtitle_codec', 'op': 'eq', 'value': 'microdvd'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'subtitle-microdvd'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.av1_in_avi',
        description='AV1 not supported in AVI. Remediation: Remux to MKV/MP4.',
        priority=238,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'av1'}, {'field': 'container', 'op': 'eq', 'value': 'avi'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'container-av1-in-avi'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.dts_in_mp4',
        description='Technically valid but breaks on many web/mobile clients. Remediation: Remux to MKV or convert to AC3.',
        priority=239,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'dts'}, {'field': 'container', 'op': 'eq', 'value': 'mp4'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'container-dts-in-mp4'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.flac_in_mp4',
        description='Valid since 2018 but client support is patchy (esp. older Safari). Remediation: Remux to MKV for self-host; keep MP4 only if Apple-only.',
        priority=240,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'flac'}, {'field': 'container', 'op': 'eq', 'value': 'mp4'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'container-flac-in-mp4'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.vp9_in_mp4',
        description='Jellyfin remux to MOV fails when source is VP9-in-MP4. Remediation: Use MKV or WebM.',
        priority=241,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'vp9'}, {'field': 'container', 'op': 'eq', 'value': 'mp4'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'container-vp9-in-mp4'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.prores_in_mkv',
        description='ProRes in MKV is non-standard - many tools mis-handle. Remediation: Re-encode to delivery codec.',
        priority=242,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'prores'}, {'field': 'container', 'op': 'eq', 'value': 'matroska'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'container-prores-in-mkv'}],
        },
    ),
    BuiltinRule(
        name='Catalog: bitrate.exceeds_server_limit',
        description="Average bitrate larger than server's configured remote stream cap - Plex raises 'ContainerBitrateExceedsLimit'. Remediation: Lower bitrate or raise server limit.",
        priority=243,
        definition={
            "match": {'field': 'bitrate_kbps', 'op': 'gt', 'value': 'server_remote_limit'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'bitrate-exceeds-server-limit'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.multi_video_tracks',
        description='Plex/Jellyfin pick first - can be wrong (e.g. cover.jpg vs main). Remediation: Remove extras or keep only attached_pic.',
        priority=244,
        definition={
            "match": {'field': 'video_track_count', 'op': 'gt', 'value': 1},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'integrity-multi-video-tracks'}],
        },
    ),

    # ── v1.10 sweep — phase 2 catalog import ──────────────
    # 49 additional rules unlocked by migration 0040's extra
    # ffprobe extracts + consistency flags + ``contains`` op.
    # Generated by /tmp/rules_gen/translate_v2.py from the
    # operator-supplied spreadsheet; the remaining 16 unmapped
    # rules need either packet-walk probes (dts_continuity,
    # peak_bitrate), library-wide statistics (codec/resolution
    # outlier), filename-vs-embedded title cross-reference, or
    # runtime playback context (client.bandwidth, server
    # hw_decode). The log at /tmp/rules_gen/phase2_log.txt
    # enumerates them.
    BuiltinRule(
        name='Catalog: container.bdmv',
        description='BDMV folder structure unsupported by both servers. Remediation: Rip and remux.',
        priority=300,
        definition={
            "match": {'field': 'filename', 'op': 'regex', 'value': '.*[/\\\\]BDMV[/\\\\].*'},
            "actions": [{'type': 'set_severity', 'severity': 'crit'}, {'type': 'add_tag', 'tag': 'container-bdmv'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.high422',
        description='4:2:2 chroma not supported by consumer hw decoders. Remediation: Re-encode to H.264/HEVC 4:2:0.',
        priority=301,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'any': [{'field': 'video_profile', 'op': 'contains', 'value': '4:2:2'}, {'field': 'chroma_subsampling', 'op': 'eq', 'value': '4:2:2'}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-h264-high422'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.high444',
        description='4:4:4 chroma not supported on phones/TVs/browsers (incl. Firefox). Remediation: Re-encode to 4:2:0.',
        priority=302,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'any': [{'field': 'video_profile', 'op': 'contains', 'value': '4:4:4'}, {'field': 'chroma_subsampling', 'op': 'eq', 'value': '4:4:4'}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-h264-high444'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.h264.level_mismatch',
        description='Encoded Level too low for actual resolution+bitrate - decoders reject for spec violation. Remediation: Re-encode with x264 --level auto.',
        priority=303,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'h264'}, {'field': 'video_level', 'op': 'lt', 'value': 'required_level'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-h264-level-mismatch'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.hevc.main_still',
        description="Still-picture profile (HEIF-style) - shouldn't appear in a movie library. Remediation: Treat as image, not video.",
        priority=304,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'video_profile', 'op': 'contains', 'value': 'Still Picture'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-hevc-main-still'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.hevc.rext',
        description='Range Extensions profiles - not consumer-hw decodable. Remediation: Re-encode to Main 10 with 4:2:0 subsampling.',
        priority=305,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'any': [{'field': 'video_profile', 'op': 'contains', 'value': 'Rext'}, {'field': 'chroma_subsampling', 'op': 'in', 'value': ['4:2:2', '4:4:4']}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-hevc-rext'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.hevc.scc',
        description='SCC profile - unsupported by all consumer clients. Remediation: Re-encode to Main/Main 10.',
        priority=306,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'video_profile', 'op': 'contains', 'value': 'Screen-Extended'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-hevc-scc'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.hevc.mv_3d',
        description='3D UHD content - unsupported. Remediation: Extract base view, re-encode 2D.',
        priority=307,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'video_profile', 'op': 'contains', 'value': 'Multiview'}]},
            "actions": [{'type': 'set_severity', 'severity': 'crit'}, {'type': 'add_tag', 'tag': 'video-hevc-mv-3d'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.profile_bitdepth_mismatch',
        description='Header profile says 8-bit but pix_fmt is 10-bit (or vice versa) - bad mux. Remediation: Re-encode with consistent profile/pix_fmt.',
        priority=308,
        definition={
            "match": {'field': 'bit_depth_consistent', 'op': 'eq', 'value': False},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-profile-bitdepth-mismatch'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.profile_chroma_mismatch',
        description='Profile claims one chroma subsampling but pix_fmt has another. Remediation: Re-encode.',
        priority=309,
        definition={
            "match": {'field': 'chroma_consistent', 'op': 'eq', 'value': False},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'video-profile-chroma-mismatch'}],
        },
    ),
    BuiltinRule(
        name='Catalog: video.level_too_high_for_content',
        description='e.g. Level 5.2 declared on 720p source - cosmetic but indicates bad mux. Remediation: Re-mux with corrected level.',
        priority=310,
        definition={
            "match": {'all': [{'field': 'video_level', 'op': 'gte', 'value': 51}, {'field': 'height', 'op': 'lte', 'value': 720}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'video-level-too-high-for-content'}],
        },
    ),
    BuiltinRule(
        name='Catalog: resolution.uhd_8k',
        description='Almost no consumer decoder handles 8K. Remediation: Re-encode to 2160p.',
        priority=311,
        definition={
            "match": {'field': 'width', 'op': 'gte', 'value': 7680},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'resolution-uhd-8k'}],
        },
    ),
    BuiltinRule(
        name='Catalog: resolution.non_mod2',
        description='Odd-pixel width or height - breaks H.264/HEVC encoders; suggests bad crop. Remediation: Re-encode with even dimensions.',
        priority=312,
        definition={
            "match": {'any': [{'field': 'width_mod2', 'op': 'eq', 'value': False}, {'field': 'height_mod2', 'op': 'eq', 'value': False}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'resolution-non-mod2'}],
        },
    ),
    BuiltinRule(
        name='Catalog: resolution.dar_inconsistent',
        description='Stream-level DAR conflicts with computed DAR - player may pick wrong. Remediation: Repair with mkvpropedit or ffmpeg setdar.',
        priority=313,
        definition={
            "match": {'field': 'dar_consistent', 'op': 'eq', 'value': False},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'resolution-dar-inconsistent'}],
        },
    ),
    BuiltinRule(
        name='Catalog: framerate.vfr',
        description='VFR causes A/V drift, stuttering, and bad seek behavior - confirmed on LG WebOS. Remediation: Re-encode to CFR with ffmpeg -vsync cfr.',
        priority=314,
        definition={
            "match": {'field': 'framerate_mode', 'op': 'eq', 'value': 'vfr'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'framerate-vfr'}],
        },
    ),
    BuiltinRule(
        name='Catalog: framerate.telecined',
        description='23.976 reported but content is 29.97 with 3:2 pulldown - rendering judder. Remediation: Apply ffmpeg pullup,fps=24000/1001 (inverse telecine).',
        priority=315,
        definition={
            "match": {'field': 'is_telecine_suspect', 'op': 'eq', 'value': True},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'framerate-telecined'}],
        },
    ),
    BuiltinRule(
        name='Catalog: framerate.field_order_wrong',
        description='Sawtooth/combing artifacts when field order flag disagrees with actual content. Remediation: Re-flag with mkvpropedit or re-encode.',
        priority=316,
        definition={
            "match": {'field': 'is_telecine_suspect', 'op': 'eq', 'value': True},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'framerate-field-order-wrong'}],
        },
    ),
    BuiltinRule(
        name='Catalog: hdr.hdr10_no_metadata',
        description='Static HDR metadata missing - displays guess at tone mapping (over-bright/dim). Remediation: Inject MaxCLL/MaxFALL with mkvmerge or hdr10plus_tool.',
        priority=317,
        definition={
            "match": {'all': [{'field': 'is_hdr10', 'op': 'eq', 'value': True}, {'any': [{'field': 'has_max_cll', 'op': 'eq', 'value': False}, {'field': 'has_mastering_display', 'op': 'eq', 'value': False}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'hdr-hdr10-no-metadata'}],
        },
    ),
    BuiltinRule(
        name='Catalog: hdr.hdr_to_sdr_tonemap',
        description='Server-side tone-map kicks in when SDR client requests HDR content. Remediation: Use Intel QSV / VAAPI / Rockchip RK3588 for hw tone-map (Jellyfin).',
        priority=318,
        definition={
            "match": {'field': 'is_hdr10', 'op': 'eq', 'value': True},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'hdr-hdr-to-sdr-tonemap'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.p7_mel',
        description='MEL falls back to HDR10 base layer on most clients; EL ignored. Remediation: Convert to P8.1 with dovi_tool -m 2.',
        priority=319,
        definition={
            "match": {'all': [{'field': 'dovi_profile', 'op': 'eq', 'value': 7}, {'field': 'dovi_el_present', 'op': 'eq', 'value': True}, {'field': 'dovi_fel', 'op': 'eq', 'value': False}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'dolby-vision-p7-mel'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.p7_fel',
        description='FEL has 10->12 bit residual stream ignored by all consumer clients. Remediation: Convert to P8.1 (drop FEL) via dovi_tool -m 2.',
        priority=320,
        definition={
            "match": {'all': [{'field': 'dovi_profile', 'op': 'eq', 'value': 7}, {'field': 'dovi_fel', 'op': 'eq', 'value': True}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'dolby-vision-p7-fel'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.cmv4_appletv_bug',
        description='CMv4.0 P8 files have known black-screen / HDR10-fallback issues on Plex Apple TV. Remediation: Strip to CMv2.9 with dovi_tool editor.',
        priority=321,
        definition={
            "match": {'all': [{'field': 'dovi_profile', 'op': 'eq', 'value': 8}, {'field': 'dovi_dm_version', 'op': 'eq', 'value': 4}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'dolby-vision-cmv4-appletv-bug'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.rpu_missing',
        description='DV metadata flagged but RPU missing - some clients refuse playback entirely. Remediation: Re-mux or rebuild RPU with dovi_tool.',
        priority=322,
        definition={
            "match": {'all': [{'field': 'is_dovi', 'op': 'eq', 'value': True}, {'field': 'dovi_rpu_present', 'op': 'eq', 'value': False}]},
            "actions": [{'type': 'set_severity', 'severity': 'crit'}, {'type': 'add_tag', 'tag': 'dolby-vision-rpu-missing'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.dv_to_sdr_tonemap (Plex)',
        description='Plex cannot tone-map DV->SDR (file shows error); Jellyfin 10.9+ can. Remediation: Plex: provide HDR10 fallback copy. Jellyfin: ensure hwaccel for tone-map.',
        priority=323,
        client_scope='plex',
        definition={
            "match": {'field': 'is_dovi', 'op': 'eq', 'value': True},
            "actions": [{'type': 'set_severity', 'severity': 'crit'}, {'type': 'add_tag', 'tag': 'dolby-vision-dv-to-sdr-tonemap'}],
        },
    ),
    BuiltinRule(
        name='Catalog: dolby_vision.dv_to_sdr_tonemap (Jellyfin)',
        description='Plex cannot tone-map DV->SDR (file shows error); Jellyfin 10.9+ can. Remediation: Plex: provide HDR10 fallback copy. Jellyfin: ensure hwaccel for tone-map.',
        priority=323,
        client_scope='jellyfin',
        definition={
            "match": {'field': 'is_dovi', 'op': 'eq', 'value': True},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'dolby-vision-dv-to-sdr-tonemap'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.eac3_atmos',
        description='DD+ Atmos - passes through on AVR; phones get DD+ 5.1. Remediation: None.',
        priority=324,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'eac3'}, {'field': 'audio_is_atmos', 'op': 'eq', 'value': True}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-eac3-atmos'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.truehd_atmos',
        description='Lossless Atmos - only high-end AVRs passthrough. Remediation: Add AC3/EAC3 fallback.',
        priority=325,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'truehd'}, {'field': 'audio_is_atmos', 'op': 'eq', 'value': True}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'audio-truehd-atmos'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.dts_x',
        description='Very limited client support - nearly always transcoded. Remediation: Provide AC3/EAC3 fallback.',
        priority=326,
        definition={
            "match": {'all': [{'field': 'audio_codec', 'op': 'eq', 'value': 'dts'}, {'field': 'audio_profile', 'op': 'contains', 'value': 'X'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'audio-dts-x'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.sample_rate_odd',
        description='8/11/16/22 kHz - phones/TVs upsample and may click. Remediation: Re-sample to 48000.',
        priority=327,
        definition={
            "match": {'all': [{'field': 'audio_sample_rate', 'op': 'ne', 'value': 44100}, {'field': 'audio_sample_rate', 'op': 'ne', 'value': 48000}, {'field': 'audio_sample_rate', 'op': 'ne', 'value': 96000}, {'field': 'audio_sample_rate', 'op': 'ne', 'value': 192000}, {'field': 'audio_sample_rate', 'op': 'ne', 'value': None}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'audio-sample-rate-odd'}],
        },
    ),
    BuiltinRule(
        name='Catalog: audio.bitrate_low',
        description='<64 kbps stereo or <192 kbps 5.1 - possibly poor source. Remediation: Replace with higher-bitrate source.',
        priority=328,
        definition={
            "match": {'any': [{'all': [{'field': 'audio_channels', 'op': 'eq', 'value': 2}, {'field': 'audio_bitrate_kbps', 'op': 'lt', 'value': 64}, {'field': 'audio_bitrate_kbps', 'op': 'gt', 'value': 0}]}, {'all': [{'field': 'audio_channels', 'op': 'gte', 'value': 6}, {'field': 'audio_bitrate_kbps', 'op': 'lt', 'value': 192}, {'field': 'audio_bitrate_kbps', 'op': 'gt', 'value': 0}]}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'audio-bitrate-low'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.non_utf8',
        description='Non-UTF8 SRT shows mojibake on most clients. Remediation: Convert with iconv to UTF-8.',
        priority=329,
        definition={
            "match": {'all': [{'field': 'extension', 'op': 'eq', 'value': 'srt'}, {'field': 'subtitle_encoding', 'op': 'ne', 'value': 'utf-8'}, {'field': 'subtitle_encoding', 'op': 'ne', 'value': None}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'subtitle-non-utf8'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.forced_flag_missing',
        description="Without 'forced' flag, full or no subs play instead of foreign-only. Remediation: Set forced flag with mkvpropedit.",
        priority=330,
        definition={
            "match": {'all': [{'field': 'has_subtitles', 'op': 'eq', 'value': True}, {'field': 'has_forced_subtitle', 'op': 'eq', 'value': False}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'subtitle-forced-flag-missing'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.no_default',
        description='Auto-pick is inconsistent across clients. Remediation: Set one default track.',
        priority=331,
        definition={
            "match": {'all': [{'field': 'subtitle_count', 'op': 'gt', 'value': 1}, {'field': 'has_default_subtitle', 'op': 'eq', 'value': False}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'subtitle-no-default'}],
        },
    ),
    BuiltinRule(
        name='Catalog: subtitle.burnin_required',
        description='Any burn-in (PGS, VobSub, DVB, ASS on Plex) forces video re-encode even when codec/container would direct-play. Remediation: Provide text-based sub track or OCR existing.',
        priority=332,
        definition={
            "match": {'field': 'subtitle_codec', 'op': 'in', 'value': ['hdmv_pgs_subtitle', 'dvd_subtitle', 'dvb_subtitle', 'ass']},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'subtitle-burnin-required'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.hevc_in_mkv_browser (Plex)',
        description='Jellyfin docs note: HEVC only supported in MP4/M4V/MOV; MKV forces remux on web client. Remediation: Provide MP4 copy or accept remux.',
        priority=333,
        client_scope='plex',
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'container', 'op': 'eq', 'value': 'matroska'}]},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'container-hevc-in-mkv-browser'}],
        },
    ),
    BuiltinRule(
        name='Catalog: container.hevc_in_mkv_browser (Jellyfin)',
        description='Jellyfin docs note: HEVC only supported in MP4/M4V/MOV; MKV forces remux on web client. Remediation: Provide MP4 copy or accept remux.',
        priority=333,
        client_scope='jellyfin',
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'container', 'op': 'eq', 'value': 'matroska'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'container-hevc-in-mkv-browser'}],
        },
    ),
    BuiltinRule(
        name='Catalog: bitrate.exceeds_threshold',
        description='Average bitrate exceeds the Auditarr threshold (default 80 Mbps) - flagged for visibility regardless of playability. Remediation: Lower bitrate or raise threshold.',
        priority=334,
        definition={
            "match": {'field': 'bitrate_mbps', 'op': 'gt', 'value': 80},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'bitrate-exceeds-threshold'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.duration_mismatch',
        description='Container/stream duration mismatch causes premature skip or sub desync. Remediation: Re-mux.',
        priority=335,
        definition={
            "match": {'field': 'duration_consistent', 'op': 'eq', 'value': False},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'integrity-duration-mismatch'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.missing_index',
        description='Without cues seeking is slow and may force transcode. Remediation: Re-mux: mkvpropedit --add-track-statistics-tags or ffmpeg -movflags +faststart.',
        priority=336,
        definition={
            "match": {'field': 'has_index', 'op': 'eq', 'value': False},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'integrity-missing-index'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.moov_at_end',
        description='Slow remote starts; web players wait full download. Remediation: Re-mux with -movflags +faststart.',
        priority=337,
        definition={
            "match": {'all': [{'field': 'container', 'op': 'eq', 'value': 'mp4'}, {'field': 'moov_at_end', 'op': 'eq', 'value': True}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'integrity-moov-at-end'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.negative_timestamps',
        description='Causes subtitle desync and remux failure. Remediation: ffmpeg -avoid_negative_ts make_zero.',
        priority=338,
        definition={
            "match": {'field': 'start_time_seconds', 'op': 'lt', 'value': 0},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'integrity-negative-timestamps'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.empty_stream',
        description='Empty stream confuses ffprobe and players. Remediation: Remove track with mkvmerge.',
        priority=339,
        definition={
            "match": {'field': 'has_empty_stream', 'op': 'eq', 'value': True},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'integrity-empty-stream'}],
        },
    ),
    BuiltinRule(
        name='Catalog: integrity.attached_pic_as_video',
        description='Server may try to transcode the JPEG as video. Remediation: Re-mux with attached_pic disposition or remove.',
        priority=340,
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'in', 'value': ['mjpeg', 'png']}, {'field': 'has_attached_pic_video', 'op': 'eq', 'value': True}]},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'integrity-attached-pic-as-video'}],
        },
    ),
    BuiltinRule(
        name='Catalog: metadata.part_files',
        description="Plex stitches '-pt1/-pt2' or 'cd1/cd2'; Jellyfin handles differently. Remediation: Standardize on -part1/-part2 or concatenate.",
        priority=341,
        definition={
            "match": {'field': 'filename', 'op': 'regex', 'value': '(?i)\\b(cd|disc|part)\\s*\\d+\\b'},
            "actions": [{'type': 'set_severity', 'severity': 'info'}, {'type': 'add_tag', 'tag': 'metadata-part-files'}],
        },
    ),
    BuiltinRule(
        name='Catalog: edge.lg_webos_mkv',
        description="WebOS HEVC HDR in MKV fails on Jellyfin without 'force remux mkv to mp4' setting. Remediation: Enable client setting or provide MP4 copy.",
        priority=342,
        definition={
            "match": {'field': 'container', 'op': 'eq', 'value': 'matroska'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'edge-lg-webos-mkv'}],
        },
    ),
    BuiltinRule(
        name='Catalog: edge.tizen_anamorphic',
        description='Samsung Tizen renders anamorphic SD as 4:3 instead of 16:9. Remediation: Re-encode to square pixels.',
        priority=343,
        definition={
            "match": {'field': 'sample_aspect_ratio', 'op': 'ne', 'value': '1:1'},
            "actions": [{'type': 'set_severity', 'severity': 'warn'}, {'type': 'add_tag', 'tag': 'edge-tizen-anamorphic'}],
        },
    ),
    BuiltinRule(
        name='Catalog: edge.safari_hevc_loop (Jellyfin)',
        description="Safari reports HEVC support but Jellyfin transcodes to HEVC anyway with 'video codec not supported'. Remediation: Provide H.264 fallback copy.",
        priority=344,
        client_scope='jellyfin',
        definition={
            "match": {'all': [{'field': 'video_codec', 'op': 'eq', 'value': 'hevc'}, {'field': 'container', 'op': 'eq', 'value': 'mp4'}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'edge-safari-hevc-loop'}],
        },
    ),
    BuiltinRule(
        name='Catalog: edge.appletv_dv_p7',
        description='Plex on Apple TV (and Infuse) do not deliver real DV from P7 - black screen or HDR10 fallback. Remediation: Convert to P8.1 with dovi_tool.',
        priority=345,
        definition={
            "match": {'all': [{'field': 'is_dovi', 'op': 'eq', 'value': True}, {'field': 'dovi_profile', 'op': 'eq', 'value': 7}]},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'edge-appletv-dv-p7'}],
        },
    ),
    BuiltinRule(
        name='Catalog: edge.roku_pgs',
        description='PGS forces burn-in (full transcode) on Roku - no native PGS support. Remediation: OCR PGS to SRT.',
        priority=346,
        definition={
            "match": {'field': 'subtitle_codec', 'op': 'eq', 'value': 'hdmv_pgs_subtitle'},
            "actions": [{'type': 'set_severity', 'severity': 'high'}, {'type': 'add_tag', 'tag': 'edge-roku-pgs'}],
        },
    ),

)


# Stage 06 (v1.7) — both rules previously DISABLED_BY_DEFAULT
# (per plan §337 / §363) are now enabled:
#   * "Probe failed" — the DSL gained the ``probe_failed`` field,
#     so the rule now matches the actual condition rather than
#     tagging every media file as a stub.
#   * "Non-media file extension" — Stage 05 introduced the
#     extension-classifier which populates the 'junk' category;
#     the rule now matches the rows it was always intended to.
# Both are kept in the builtin set so existing operator
# customisations survive a refresh.
DISABLED_BY_DEFAULT: frozenset[str] = frozenset()


async def register_builtin_rules(session: AsyncSession) -> dict[str, int]:
    """Idempotently seed / refresh the builtin rule set.

    Returns a small dict of counters useful for startup logs and
    the regression tests:

      - ``inserted``: new builtins added this run
      - ``refreshed``: existing builtins whose
        description/definition were updated to the current
        codebase-owned version
      - ``unchanged``: existing builtins whose stored
        description/definition already match the codebase
      - ``conflicts``: existing rows with the same name but
        ``is_builtin=False`` (operator collisions; left alone)

    See module docstring for the merge contract.
    """
    repo = RuleRepository(session)
    inserted = refreshed = unchanged = conflicts = 0

    for spec in BUILTIN_RULES:
        existing = await repo.get_by_name(spec.name)
        if existing is None:
            # New builtin → INSERT.
            rule = Rule(
                name=spec.name,
                description=spec.description,
                # Most builtins ship enabled. Anything in
                # DISABLED_BY_DEFAULT (e.g. the placeholder probe-
                # failed rule) ships disabled until its DSL support
                # lands — see the comment in BUILTIN_RULES.
                enabled=spec.name not in DISABLED_BY_DEFAULT,
                priority=spec.priority,
                definition=spec.definition,
                is_builtin=True,
                client_scope=spec.client_scope,
            )
            await repo.add(rule)
            inserted += 1
            log.info("builtin_rule.inserted", extra={"rule_name": spec.name})
            continue

        if not existing.is_builtin:
            # Operator-created rule with the same name. We don't
            # promote it to builtin (that would silently mutate
            # ownership). Log and skip.
            log.warning(
                "builtin_rule.conflict_with_custom",
                extra={"rule_name": spec.name},
            )
            conflicts += 1
            continue

        # Existing builtin: refresh description + definition + scope.
        # Leave enabled, priority, last_evaluated_at, and
        # last_match_count alone — those are the operator's to set.
        if (
            existing.description == spec.description
            and existing.definition == spec.definition
            and existing.client_scope == spec.client_scope
        ):
            unchanged += 1
        else:
            existing.description = spec.description
            existing.definition = spec.definition
            existing.client_scope = spec.client_scope
            refreshed += 1
            log.info("builtin_rule.refreshed", extra={"rule_name": spec.name})

    await session.commit()
    return {
        "inserted": inserted,
        "refreshed": refreshed,
        "unchanged": unchanged,
        "conflicts": conflicts,
    }


# ── v1.9 Stage 4.4 — templates seeder ──────────────────────────


async def register_builtin_templates(session: AsyncSession) -> dict[str, int]:
    """Idempotently seed / refresh the rule TEMPLATES table.

    Stage 4.4 ships every shipped rule as a TEMPLATE in addition
    to the legacy seed-as-builtin-rule path. Templates are
    reference material — they don't evaluate against media on
    their own. Operators see them in a new Templates tab on the
    Rules page; clicking "Use template" inserts a normal
    operator-owned ``Rule`` row whose body is copied from the
    template (Stage 4.4 plan §265).

    Same merge contract as ``register_builtin_rules``:
      - ``inserted``: new templates added this run
      - ``refreshed``: existing templates whose description /
        definition / priority were updated to the current
        codebase version
      - ``unchanged``: existing templates that already match

    No ``conflicts`` counter — the templates table is owned by
    the codebase. The seeder writes by ``name`` as the upsert
    key (the column has a unique index per migration 0028).
    Operators don't author templates, so there's no equivalent
    of the rule-row "operator authored a rule with the same name"
    collision case.

    Runs on every startup. Deleting a row from ``rule_templates``
    is the operator's "I don't want to see this template" gesture;
    the next startup re-seeds it (per plan §266 — "Restore deleted
    built-ins is a single action that resets every template to the
    shipped definition"). To make this work, the seeder treats
    "row missing" as "insert", just like a fresh install.
    """
    from sqlalchemy import select

    from app.models.rule_template import RuleTemplate
    from app.utils.datetime import utcnow

    inserted = refreshed = unchanged = 0
    now = utcnow()

    for spec in BUILTIN_RULES:
        existing = (
            await session.execute(
                select(RuleTemplate).where(RuleTemplate.name == spec.name)
            )
        ).scalar_one_or_none()

        if existing is None:
            session.add(
                RuleTemplate(
                    name=spec.name,
                    description=spec.description,
                    priority=spec.priority,
                    definition=spec.definition,
                    seeded_at=now,
                )
            )
            inserted += 1
            log.info("builtin_template.inserted", extra={"template_name": spec.name})
            continue

        # Refresh description / definition / priority if any drift.
        # Always bump seeded_at on this code path so the operator
        # can tell which startup last touched the row.
        if (
            existing.description == spec.description
            and existing.definition == spec.definition
            and existing.priority == spec.priority
        ):
            unchanged += 1
        else:
            existing.description = spec.description
            existing.definition = spec.definition
            existing.priority = spec.priority
            existing.seeded_at = now
            refreshed += 1
            log.info(
                "builtin_template.refreshed",
                extra={"template_name": spec.name},
            )

    await session.commit()
    return {
        "inserted": inserted,
        "refreshed": refreshed,
        "unchanged": unchanged,
    }


__all__ = [
    "BUILTIN_RULES",
    "BuiltinRule",
    "DISABLED_BY_DEFAULT",
    "register_builtin_rules",
    "register_builtin_templates",
]
