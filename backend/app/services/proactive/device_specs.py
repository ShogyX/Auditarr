"""Known Plex / Jellyfin client device capability matrix.

The proactive suggestion engine needs to know what each playback
device can actually direct-play before it can suggest "transcode
this codec on this device" — otherwise it just churns out
suggestions that match every device, which is noise.

This module is a hand-curated catalog of the common clients
the operator's :class:`~app.models.playback_device.PlaybackDevice`
rows will be reported as, with their codec / container / audio
support. Sources are Plex / Jellyfin / Apple / Roku / NVIDIA
public docs (links in each entry's docstring); the catalog is
deliberately conservative — we only assert support for codec
combinations that are documented as working, and we treat
"works in some versions" the same as "doesn't work".

This is a pure data module. No I/O, no DB access — the engine
imports the dict and runs lookups by ``platform`` + ``product``
substring matching.

We don't try to be exhaustive. Every device that isn't in the
catalog falls into the "unknown — assume worst case (only H.264
1080p 8-bit, AAC stereo, MP4)" bucket. Suggestions on unknown
clients get a lower confidence score to reflect the data gap.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class DeviceCapability:
    """What a given client device can direct-play.

    "Direct-play" here means the device renders the file without
    asking the Plex/Jellyfin server to transcode video. Audio
    direct-play is tracked separately because passthrough is
    inconsistent across clients even when video direct-plays.

    Every field is a ``frozenset`` of strings so spec-comparisons
    are O(1) and the dataclass is hashable for memoization.
    Strings are the codec / container short-names as ffprobe
    reports them on the source files (``h264``, ``hevc``,
    ``mp4``, ``matroska``, …) so a side conversion table isn't
    needed.

    ``max_video_height`` is the largest resolution that
    direct-plays reliably. ``hdr`` controls whether HDR10/HDR10+/
    Dolby Vision profiles pass through without transcoding-with-
    tonemap (a hugely expensive operation on most transcoders).

    ``notes`` is human-facing context surfaced in the
    rule-suggestion review modal — operators see "your device
    doesn't passthrough TrueHD — here's the rule".
    """

    key: str
    """Stable identifier the suggestion engine references."""

    label: str
    """Human-facing name for the review UI."""

    video_codecs: frozenset[str]
    audio_codecs: frozenset[str]
    containers: frozenset[str]
    max_video_height: int
    hdr: bool = False
    hevc_10bit: bool = False
    """Some devices direct-play HEVC 8-bit but not 10-bit; the
    distinction matters because 10-bit content forces a transcode
    on those clients. Defaults False because the safe assumption
    is "no 10-bit support"."""

    subtitle_burn: bool = True
    """Whether the client forces server-side subtitle burn-in
    when subtitles are enabled. ``True`` (the default for most
    clients) means picking a subtitle track usually triggers a
    transcode."""

    notes: str = ""
    """Surfaced in the suggestion review modal as "Why this
    rule"; freeform string."""

    platform_hints: frozenset[str] = field(default_factory=frozenset)
    """Substrings to match against the playback event's
    ``platform`` / ``product`` to identify this device. The
    matcher walks the catalog in registration order and picks
    the FIRST hint that fits; put more-specific hints (a
    particular Apple TV model) ahead of broader ones (any
    tvOS device)."""


# Worst-case fallback for devices we don't recognise. Conservative
# enough that suggestions over an unknown client pool stay
# reasonable (H.264 1080p 8-bit AAC stereo in MP4 — the lowest
# common denominator).
UNKNOWN_CLIENT = DeviceCapability(
    key="unknown",
    label="Unknown / unmatched client",
    video_codecs=frozenset({"h264"}),
    audio_codecs=frozenset({"aac", "mp3"}),
    containers=frozenset({"mp4"}),
    max_video_height=1080,
    hevc_10bit=False,
    hdr=False,
    notes=(
        "Auditarr didn't recognise this client; treating it as "
        "the lowest-common-denominator (H.264 8-bit, AAC stereo, "
        "MP4 only). Add an entry to device_specs.py if this is a "
        "common client on your install — your suggestions will get "
        "more specific."
    ),
)


# Order matters: the matcher picks the FIRST entry whose
# ``platform_hints`` substring-match the playback event. Put
# narrow hints (specific model strings) ahead of broad ones
# (generic "tvos") so an Apple TV 4K doesn't get classified as
# "tvOS, no HEVC" just because its platform string contains
# "tvOS".
DEVICE_SPECS: list[DeviceCapability] = [
    # ── Apple TV 4K / Apple TV HD ────────────────────────────────
    # All Apple TV 4K models (1st-gen 2017+) decode HEVC 10-bit
    # HDR direct-play. Apple TV HD (4th-gen, non-4K) maxes out
    # at H.264 1080p — distinguished by product/model strings.
    DeviceCapability(
        key="apple_tv_4k",
        label="Apple TV 4K (HEVC 10-bit HDR)",
        video_codecs=frozenset({"h264", "hevc"}),
        audio_codecs=frozenset({
            "aac", "ac3", "eac3", "mp3", "flac", "opus", "truehd",
        }),
        containers=frozenset({"mp4", "matroska", "mov"}),
        max_video_height=2160,
        hevc_10bit=True,
        hdr=True,
        notes=(
            "Apple TV 4K direct-plays HEVC Main10 + HDR10 + Dolby "
            "Vision Profile 5/7/8 and passes through every "
            "lossless audio codec we know about. Subtitles still "
            "force burn-in for PGS/VOBSUB."
        ),
        platform_hints=frozenset({"appletv4k", "apple tv 4k", "tvos"}),
    ),
    DeviceCapability(
        key="apple_tv_hd",
        label="Apple TV HD (4th gen, no 4K)",
        video_codecs=frozenset({"h264"}),
        audio_codecs=frozenset({
            "aac", "ac3", "eac3", "mp3", "flac",
        }),
        containers=frozenset({"mp4", "mov"}),
        max_video_height=1080,
        notes=(
            "Apple TV HD has no HEVC decode; HEVC files transcode "
            "every time."
        ),
        platform_hints=frozenset(
            {"appletv4", "appletv hd", "apple tv hd", "apple tv"}
        ),
    ),
    # ── Roku ─────────────────────────────────────────────────────
    DeviceCapability(
        key="roku_ultra",
        label="Roku Ultra / Stick 4K+ (HEVC 10-bit)",
        video_codecs=frozenset({"h264", "hevc", "vp9", "av1"}),
        audio_codecs=frozenset({
            "aac", "ac3", "eac3", "mp3", "flac", "opus",
        }),
        containers=frozenset({"mp4", "matroska"}),
        max_video_height=2160,
        hevc_10bit=True,
        hdr=True,
        notes=(
            "Roku Ultra and Stick 4K+ direct-play HEVC, VP9, and "
            "AV1 in MKV up to 4K HDR. TrueHD is bitstreamed only "
            "with a compatible AVR — assume transcode."
        ),
        platform_hints=frozenset({"roku ultra", "roku streaming stick 4k"}),
    ),
    DeviceCapability(
        key="roku_express",
        label="Roku Express / Premiere (1080p, H.264 only)",
        video_codecs=frozenset({"h264"}),
        audio_codecs=frozenset({"aac", "ac3", "mp3"}),
        containers=frozenset({"mp4"}),
        max_video_height=1080,
        notes=(
            "Roku Express series stops at H.264 1080p AAC/AC3. "
            "Everything else transcodes."
        ),
        platform_hints=frozenset({"roku express", "roku premiere"}),
    ),
    # ── NVIDIA Shield ────────────────────────────────────────────
    DeviceCapability(
        key="nvidia_shield",
        label="NVIDIA Shield TV (HEVC + DV)",
        video_codecs=frozenset({"h264", "hevc", "vp9", "av1"}),
        audio_codecs=frozenset({
            "aac", "ac3", "eac3", "mp3", "flac", "opus", "dts",
            "dts-hd", "truehd",
        }),
        containers=frozenset({"mp4", "matroska", "ts"}),
        max_video_height=2160,
        hevc_10bit=True,
        hdr=True,
        notes=(
            "Shield TV (2019+) direct-plays everything that fits "
            "in MKV/TS and passes through every audio codec with "
            "an HDMI-pass AVR."
        ),
        platform_hints=frozenset({"shield", "nvidia shield"}),
    ),
    # ── Plex Web (browser) ───────────────────────────────────────
    # Plex Web's codec support depends on the BROWSER, not just
    # "is the host running Chrome". Chrome / Edge get HEVC via
    # the OS decoder on macOS/Windows 11; Safari handles HEVC
    # natively. Firefox is strictly H.264 + VP9. We list the
    # safe baseline here — Chrome HEVC is a heuristic enrichment
    # the engine applies when it sees Plex Web on a known OS.
    # ── Chromecast (BEFORE plex_web_baseline so the "chrome"
    # substring on the baseline doesn't capture Chromecasts).
    DeviceCapability(
        key="chromecast",
        label="Chromecast (any gen)",
        video_codecs=frozenset({"h264", "vp9"}),
        audio_codecs=frozenset({"aac", "mp3", "opus"}),
        containers=frozenset({"mp4", "webm"}),
        max_video_height=2160,
        notes=(
            "Chromecast Ultra / 4K do direct-play HEVC + HDR but "
            "many older Chromecast 1st/2nd-gen devices on the "
            "network still get classified the same way. Conservative "
            "baseline assumes H.264/VP9 only."
        ),
        platform_hints=frozenset({"chromecast"}),
    ),
    DeviceCapability(
        key="plex_web_baseline",
        label="Plex Web (browser baseline)",
        video_codecs=frozenset({"h264", "vp9"}),
        audio_codecs=frozenset({"aac", "opus", "mp3"}),
        containers=frozenset({"mp4", "webm"}),
        max_video_height=1080,
        notes=(
            "Browser playback uses Media Source Extensions which "
            "doesn't pass HEVC reliably across vendors. Assume "
            "anything beyond H.264 1080p AAC/Opus in MP4/WebM "
            "transcodes. Note: ``chrome`` is intentionally NOT in "
            "the platform hints because it substring-matches "
            "``chromecast`` — Chromecasts get classified above."
        ),
        platform_hints=frozenset({"firefox", "safari", "edge", "plex web"}),
    ),
    # ── Mobile (iOS / Android) ───────────────────────────────────
    DeviceCapability(
        key="ios_mobile",
        label="iOS Plex / Jellyfin app (HEVC, no DV)",
        video_codecs=frozenset({"h264", "hevc"}),
        audio_codecs=frozenset({"aac", "ac3", "eac3", "mp3"}),
        containers=frozenset({"mp4", "mov"}),
        max_video_height=2160,
        hevc_10bit=True,
        notes=(
            "iOS direct-plays HEVC up to the device's hardware "
            "ceiling (1080p on older iPhones, 4K on iPhone X+ / "
            "iPad Pro). Dolby Vision is iOS-version-specific; "
            "treat as transcode."
        ),
        platform_hints=frozenset({"ios", "iphone", "ipad"}),
    ),
    DeviceCapability(
        key="android_mobile",
        label="Android Plex / Jellyfin app",
        video_codecs=frozenset({"h264", "hevc", "vp9"}),
        audio_codecs=frozenset({"aac", "ac3", "eac3", "mp3", "opus"}),
        containers=frozenset({"mp4", "matroska", "webm"}),
        max_video_height=2160,
        hevc_10bit=True,
        notes=(
            "Android direct-play capability varies wildly by SoC. "
            "We assume the modern flagship baseline (HEVC 10-bit "
            "up to 4K, AC3/EAC3 passthrough). Older devices may "
            "still transcode."
        ),
        platform_hints=frozenset({"android"}),
    ),
    # ── Smart TVs ────────────────────────────────────────────────
    DeviceCapability(
        key="lg_webos",
        label="LG webOS TV",
        video_codecs=frozenset({"h264", "hevc"}),
        audio_codecs=frozenset({"aac", "ac3", "eac3", "mp3"}),
        containers=frozenset({"mp4", "matroska"}),
        max_video_height=2160,
        hevc_10bit=True,
        hdr=True,
        notes=(
            "Modern LG OLED panels direct-play HEVC Main10 + HDR10 "
            "from MKV. Atmos passthrough depends on the panel + "
            "soundbar combination."
        ),
        platform_hints=frozenset({"lg", "webos"}),
    ),
    DeviceCapability(
        key="samsung_tizen",
        label="Samsung Tizen TV",
        video_codecs=frozenset({"h264", "hevc"}),
        audio_codecs=frozenset({"aac", "ac3", "eac3", "mp3"}),
        containers=frozenset({"mp4", "matroska"}),
        max_video_height=2160,
        hevc_10bit=True,
        hdr=True,
        notes=(
            "Samsung Tizen direct-plays HEVC up to 4K HDR10 from "
            "MKV. Dolby Vision support is panel-specific; assume "
            "transcode unless the operator has tested otherwise."
        ),
        platform_hints=frozenset({"samsung", "tizen"}),
    ),
]


def match_device_spec(
    *,
    platform: str | None = None,
    product: str | None = None,
    device_name: str | None = None,
) -> DeviceCapability:
    """Walk the catalog and return the first capability whose
    ``platform_hints`` substring-match any of the three identifying
    fields the playback event carries.

    Returns the worst-case :data:`UNKNOWN_CLIENT` when nothing
    matches — callers should treat that as "the engine can't say
    what this device direct-plays; emit lower-confidence
    suggestions and surface the gap to the operator."

    Match is case-insensitive substring. We prefer this over an
    exact-equality table because Plex and Jellyfin both stamp
    platform / product strings with version numbers / build IDs
    that change between releases — substring + ordered list
    handles that without re-curating after every Plex Web update.
    """
    needles = []
    for source in (platform, product, device_name):
        if source:
            needles.append(str(source).lower())
    if not needles:
        return UNKNOWN_CLIENT
    haystack = " ".join(needles)
    for cap in DEVICE_SPECS:
        for hint in cap.platform_hints:
            if hint.lower() in haystack:
                return cap
    return UNKNOWN_CLIENT
