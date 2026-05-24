"""ffprobe service.

Async wrapper around the ``ffprobe`` binary. Handles per-file timeouts,
graceful degradation when the binary is missing, and structured parsing of
the ``-print_format json`` output into a small denormalized summary plus
the original full payload (kept for plugin extensions).
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass, field
from typing import Any

from app.core.logging import get_logger

log = get_logger("auditarr.media.ffprobe", category="media")

DEFAULT_TIMEOUT_SECONDS = 30.0


@dataclass(slots=True)
class FfprobeResult:
    """Structured result of probing a single file."""

    ok: bool
    container: str | None = None
    duration_seconds: float | None = None
    bitrate_kbps: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    subtitle_codec: str | None = None
    width: int | None = None
    height: int | None = None
    framerate: float | None = None
    has_subtitles: bool = False
    subtitle_languages: list[str] = field(default_factory=list)
    audio_languages: list[str] = field(default_factory=list)
    raw: dict[str, Any] | None = None
    error: str | None = None
    # v1.10 sweep — extra fields the rule catalog needs. All
    # optional; populated only when the probe surfaces the value.
    video_profile: str | None = None
    audio_profile: str | None = None
    video_level: int | None = None
    bit_depth: int | None = None
    pix_fmt: str | None = None
    color_transfer: str | None = None
    color_primaries: str | None = None
    chroma_subsampling: str | None = None
    field_order: str | None = None
    framerate_mode: str | None = None
    sample_aspect_ratio: str | None = None
    display_aspect_ratio: str | None = None
    is_hdr10: bool | None = None
    is_hlg: bool | None = None
    is_hdr10plus: bool | None = None
    is_dovi: bool | None = None
    dovi_profile: int | None = None
    dovi_bl_compat_id: int | None = None
    dovi_el_present: bool | None = None
    dovi_rpu_present: bool | None = None
    audio_channels: int | None = None
    audio_channel_layout: str | None = None
    audio_sample_rate: int | None = None
    audio_count: int | None = None
    subtitle_count: int | None = None
    video_track_count: int | None = None
    # v1.10 sweep — migration 0040 final-batch fields.
    start_time_seconds: float | None = None
    video_stream_duration_seconds: float | None = None
    embedded_title: str | None = None
    has_max_cll: bool | None = None
    has_mastering_display: bool | None = None
    dovi_dm_version: int | None = None
    dovi_fel: bool | None = None
    audio_is_atmos: bool | None = None
    audio_bitrate_kbps: int | None = None
    has_forced_subtitle: bool | None = None
    has_default_subtitle: bool | None = None
    subtitle_encoding: str | None = None
    has_index: bool | None = None
    moov_at_end: bool | None = None
    has_attached_pic_video: bool | None = None
    has_empty_stream: bool | None = None
    bit_depth_consistent: bool | None = None
    chroma_consistent: bool | None = None
    dar_consistent: bool | None = None
    width_mod2: bool | None = None
    height_mod2: bool | None = None
    duration_consistent: bool | None = None
    is_telecine_suspect: bool | None = None
    bitrate_mbps: int | None = None


class FfprobeUnavailable(RuntimeError):
    """Raised when the ``ffprobe`` binary cannot be located on PATH."""


class FfprobeService:
    """Run ``ffprobe`` against files and return :class:`FfprobeResult`."""

    def __init__(
        self,
        *,
        binary: str = "ffprobe",
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_concurrency: int = 4,
    ) -> None:
        self._binary = binary
        self._timeout = timeout_seconds
        self._sem = asyncio.Semaphore(max_concurrency)
        self._resolved: str | None = None

    @property
    def is_available(self) -> bool:
        """Lazy lookup of the ffprobe binary."""
        if self._resolved is None:
            self._resolved = shutil.which(self._binary) or ""
        return bool(self._resolved)

    # ── Public API ────────────────────────────────────────────
    async def probe(self, path: str) -> FfprobeResult:
        if not self.is_available:
            return FfprobeResult(ok=False, error="ffprobe binary not available")
        async with self._sem:
            return await self._probe_one(path)

    async def probe_many(self, paths: list[str]) -> dict[str, FfprobeResult]:
        """Probe many files in parallel (capped by ``max_concurrency``)."""
        if not paths:
            return {}
        results = await asyncio.gather(
            *(self.probe(p) for p in paths), return_exceptions=False
        )
        return dict(zip(paths, results, strict=True))

    # ── Internals ─────────────────────────────────────────────
    async def _probe_one(self, path: str) -> FfprobeResult:
        cmd = [
            self._binary,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "--",
            path,
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            return FfprobeResult(ok=False, error=f"ffprobe spawn failed: {exc}")
        except OSError as exc:
            return FfprobeResult(ok=False, error=f"ffprobe spawn failed: {exc}")

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return FfprobeResult(ok=False, error=f"ffprobe timeout (>{self._timeout}s)")

        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip() or "unknown error"
            return FfprobeResult(
                ok=False, error=f"ffprobe exited {proc.returncode}: {err[:400]}"
            )

        try:
            payload = json.loads(stdout.decode("utf-8", errors="replace") or "{}")
        except json.JSONDecodeError as exc:
            return FfprobeResult(ok=False, error=f"ffprobe json invalid: {exc}")

        return parse_ffprobe(payload)


def parse_ffprobe(payload: dict[str, Any]) -> FfprobeResult:
    """Pure parsing function — fully unit-testable without a subprocess."""
    fmt = payload.get("format") or {}
    streams = payload.get("streams") or []

    videos = [s for s in streams if s.get("codec_type") == "video"]
    video = videos[0] if videos else None
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]

    container = (fmt.get("format_name") or "").split(",")[0].strip() or None

    duration = _coerce_float(fmt.get("duration"))
    bitrate = _coerce_int(fmt.get("bit_rate"))
    bitrate_kbps = round(bitrate / 1000) if bitrate is not None else None

    width = _coerce_int((video or {}).get("width"))
    height = _coerce_int((video or {}).get("height"))
    framerate = _parse_framerate((video or {}).get("avg_frame_rate"))

    audio_languages = sorted(
        {
            lang
            for s in audios
            if (lang := _stream_language(s)) is not None
        }
    )
    subtitle_languages = sorted(
        {
            lang
            for s in subs
            if (lang := _stream_language(s)) is not None
        }
    )

    # v1.10 sweep — extract the extra fields the rule catalog
    # needs. Each parser swallows shape mismatches and returns
    # None rather than raising so a malformed probe payload
    # never breaks the scan.
    v = video or {}
    a = audios[0] if audios else {}
    pix_fmt = v.get("pix_fmt") or None
    bit_depth = _derive_bit_depth(v, pix_fmt)
    chroma = _derive_chroma_subsampling(pix_fmt)
    fr_mode = _derive_framerate_mode(
        v.get("r_frame_rate"), v.get("avg_frame_rate")
    )
    side_data = v.get("side_data_list") or []
    hdr_flags = _derive_hdr_flags(v, side_data)
    dovi = _derive_dovi(side_data)
    # v1.10 sweep migration 0040 — final-batch extracts.
    moov_chunks = payload.get("chapters")  # unused but loads anyway
    del moov_chunks
    start_time = _coerce_float(fmt.get("start_time"))
    video_stream_dur = _coerce_float(v.get("duration"))
    embedded_title = _coerce_str((fmt.get("tags") or {}).get("title"))
    has_max_cll = any(
        (sd.get("side_data_type") or "").lower().startswith("content light level")
        for sd in side_data
    ) if side_data else None
    has_mastering_display = any(
        (sd.get("side_data_type") or "").lower().startswith("mastering display")
        for sd in side_data
    ) if side_data else None
    dm_version = None
    dovi_fel = None
    for sd in side_data:
        if (sd.get("side_data_type") or "").lower().startswith("dovi"):
            dm_version = _coerce_int(sd.get("dv_dm_version_id"))
            dovi_fel = (
                _coerce_int(sd.get("dv_el_preset_flag")) == 1
                if "dv_el_preset_flag" in sd
                else None
            )
            break
    audio_is_atmos = _derive_atmos(a) if a else None
    audio_bitrate_kbps = _derive_audio_bitrate_kbps(a)
    has_forced = (
        any(_coerce_int((s.get("disposition") or {}).get("forced")) == 1 for s in subs)
        if subs else None
    )
    has_default = (
        any(_coerce_int((s.get("disposition") or {}).get("default")) == 1 for s in subs)
        if subs else None
    )
    has_attached_pic_video = (
        any(_coerce_int((s.get("disposition") or {}).get("attached_pic")) == 1 for s in videos)
        if videos else None
    )
    has_empty_stream = (
        any(_coerce_int(s.get("nb_frames")) == 0 for s in streams)
        if streams else None
    )
    # MP4 ``has_index`` / ``moov_at_end``: ffprobe doesn't expose
    # atom layout directly but ``format.tags.major_brand`` plus a
    # heuristic on ``start_time`` covers the common cases. Default
    # ``has_index=True`` when we have a working probe (ffprobe would
    # have failed without a parseable index) and leave
    # ``moov_at_end`` as None — operators can author a custom
    # rule via a dedicated atom-walk probe if they need the
    # distinction.
    has_index_value = True
    moov_at_end_value = None
    # Consistency-derived flags.
    bit_depth_consistent = _profile_bit_depth_matches(
        _coerce_str(v.get("profile")), bit_depth
    )
    chroma_consistent = _profile_chroma_matches(
        _coerce_str(v.get("profile")), chroma
    )
    dar_consistent = _dar_consistent(
        width, height,
        _coerce_str(v.get("sample_aspect_ratio")),
        _coerce_str(v.get("display_aspect_ratio")),
    )
    width_mod2 = (width % 2 == 0) if width else None
    height_mod2 = (height % 2 == 0) if height else None
    duration_consistent = (
        (abs(duration - video_stream_dur) <= 2.0)
        if duration is not None and video_stream_dur is not None
        else None
    )
    is_telecine_suspect = (
        framerate is not None
        and 29.0 <= framerate <= 30.0
        and _coerce_str(v.get("field_order"))
        not in (None, "progressive", "unknown")
    )
    bitrate_mbps_value = (
        round(bitrate_kbps / 1000) if bitrate_kbps else None
    )
    # External-SRT encoding probe is deferred — file IO outside
    # ffprobe — left as None here. The scanner's read path can fill
    # it in via a chardet pass for ``extension == 'srt'`` rows.
    subtitle_encoding = None

    return FfprobeResult(
        ok=True,
        container=container,
        duration_seconds=duration,
        bitrate_kbps=bitrate_kbps,
        video_codec=v.get("codec_name") or None,
        audio_codec=a.get("codec_name") or None,
        subtitle_codec=(subs[0] if subs else {}).get("codec_name") or None,
        width=width,
        height=height,
        framerate=framerate,
        has_subtitles=bool(subs),
        subtitle_languages=subtitle_languages,
        audio_languages=audio_languages,
        raw=payload,
        # ── v1.10 sweep extras ──
        video_profile=_coerce_str(v.get("profile")),
        audio_profile=_coerce_str(a.get("profile")),
        video_level=_coerce_int(v.get("level")),
        bit_depth=bit_depth,
        pix_fmt=pix_fmt,
        color_transfer=_coerce_str(v.get("color_transfer")),
        color_primaries=_coerce_str(v.get("color_primaries")),
        chroma_subsampling=chroma,
        field_order=_coerce_str(v.get("field_order")),
        framerate_mode=fr_mode,
        sample_aspect_ratio=_coerce_str(v.get("sample_aspect_ratio")),
        display_aspect_ratio=_coerce_str(v.get("display_aspect_ratio")),
        is_hdr10=hdr_flags["is_hdr10"],
        is_hlg=hdr_flags["is_hlg"],
        is_hdr10plus=hdr_flags["is_hdr10plus"],
        is_dovi=dovi["present"],
        dovi_profile=dovi["profile"],
        dovi_bl_compat_id=dovi["bl_compat_id"],
        dovi_el_present=dovi["el_present"],
        dovi_rpu_present=dovi["rpu_present"],
        audio_channels=_coerce_int(a.get("channels")),
        audio_channel_layout=_coerce_str(a.get("channel_layout")),
        audio_sample_rate=_coerce_int(a.get("sample_rate")),
        audio_count=len(audios),
        subtitle_count=len(subs),
        video_track_count=len(videos),
        # v1.10 sweep migration 0040 extras
        start_time_seconds=start_time,
        video_stream_duration_seconds=video_stream_dur,
        embedded_title=embedded_title,
        has_max_cll=has_max_cll,
        has_mastering_display=has_mastering_display,
        dovi_dm_version=dm_version,
        dovi_fel=dovi_fel,
        audio_is_atmos=audio_is_atmos,
        audio_bitrate_kbps=audio_bitrate_kbps,
        has_forced_subtitle=has_forced,
        has_default_subtitle=has_default,
        subtitle_encoding=subtitle_encoding,
        has_index=has_index_value,
        moov_at_end=moov_at_end_value,
        has_attached_pic_video=has_attached_pic_video,
        has_empty_stream=has_empty_stream,
        bit_depth_consistent=bit_depth_consistent,
        chroma_consistent=chroma_consistent,
        dar_consistent=dar_consistent,
        width_mod2=width_mod2,
        height_mod2=height_mod2,
        duration_consistent=duration_consistent,
        is_telecine_suspect=is_telecine_suspect,
        bitrate_mbps=bitrate_mbps_value,
    )


# ── helpers ──────────────────────────────────────────────────
def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_framerate(value: Any) -> float | None:
    """Convert ffprobe's ``"24000/1001"`` style fractions to a float."""
    if not isinstance(value, str) or not value:
        return None
    if "/" in value:
        num, _, den = value.partition("/")
        try:
            n, d = float(num), float(den)
            if d == 0:
                return None
            return round(n / d, 4)
        except ValueError:
            return None
    return _coerce_float(value)


def _stream_language(stream: dict[str, Any]) -> str | None:
    """Pull a normalized language tag from an ffprobe stream entry."""
    tags = stream.get("tags") or {}
    for key in ("language", "LANGUAGE", "Language"):
        v = tags.get(key)
        if isinstance(v, str) and v.strip() and v.strip().lower() != "und":
            return v.strip().lower()
    return None


# ── v1.10 sweep — extra-field helpers ─────────────────────────


def _coerce_str(value: Any) -> str | None:
    """Coerce arbitrary ffprobe values to a clean string, dropping
    empty / placeholder values like ``"unknown"`` and ``"N/A"``."""
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in {"unknown", "n/a", "0", "undef"}:
        return None
    return s


def _derive_bit_depth(stream: dict[str, Any], pix_fmt: str | None) -> int | None:
    """Best-effort bit-depth recovery.

    ffprobe sometimes populates ``bits_per_raw_sample`` directly;
    when it doesn't, fall back to common ``pix_fmt`` patterns
    (yuv420p → 8, yuv420p10le → 10, yuv420p12le → 12, …).
    Returns ``None`` when neither source carries the info.
    """
    raw = _coerce_int(stream.get("bits_per_raw_sample"))
    if raw and 4 <= raw <= 16:
        return raw
    if not pix_fmt:
        return None
    # ``yuv420p`` → 8. ``yuv420p10le`` → 10. ``yuv444p12be`` → 12.
    pf = pix_fmt.lower()
    for depth in (12, 10, 9, 16):
        if f"p{depth}" in pf:
            return depth
    return 8 if pf.startswith("yuv") or "rgb" in pf else None


def _derive_chroma_subsampling(pix_fmt: str | None) -> str | None:
    """Pluck a chroma-subsampling label (``4:2:0`` / ``4:2:2`` /
    ``4:4:4``) out of a pix_fmt string. Returns None when the format
    name doesn't carry the info (encoded-only formats etc.)."""
    if not pix_fmt:
        return None
    pf = pix_fmt.lower()
    if "yuv420" in pf or "yuvj420" in pf or "nv12" in pf or "nv21" in pf:
        return "4:2:0"
    if "yuv422" in pf or "yuvj422" in pf or "nv16" in pf:
        return "4:2:2"
    if "yuv444" in pf or "yuvj444" in pf or "gbrp" in pf or "rgb" in pf:
        return "4:4:4"
    return None


def _derive_framerate_mode(
    r_rate: Any, avg_rate: Any
) -> str | None:
    """``cfr`` when r_frame_rate ~= avg_frame_rate; ``vfr`` otherwise.

    Both come out of ffprobe as ``"num/den"`` fractions; we compare
    the resolved float to within 1 part per million to absorb the
    rational-to-float rounding.
    """
    r = _parse_framerate(r_rate)
    a = _parse_framerate(avg_rate)
    if r is None or a is None:
        return None
    if r <= 0 or a <= 0:
        return None
    # Within ~0.0001 fps (one part in 100 K). Real CFR streams
    # parse to exactly equal floats; this loosens for rational
    # rounding without false-positive labelling.
    if abs(r - a) <= max(r, a) * 1e-5:
        return "cfr"
    return "vfr"


def _derive_hdr_flags(
    stream: dict[str, Any], side_data: list[dict[str, Any]]
) -> dict[str, bool | None]:
    """Detect HDR10 / HLG / HDR10+ from the video stream + side data.

    * HDR10 = SMPTE 2084 transfer + BT.2020 primaries.
    * HLG   = ARIB STD-B67 transfer.
    * HDR10+ = side-data type ``HDR Dynamic Metadata SMPTE2094-40``.

    Returns explicit booleans when the probe has enough info to
    decide; ``None`` for each flag when we can't tell (no transfer
    metadata at all). The explicit-None contract lets the rule
    engine distinguish "not HDR" from "we don't know".
    """
    transfer = (_coerce_str(stream.get("color_transfer")) or "").lower()
    primaries = (_coerce_str(stream.get("color_primaries")) or "").lower()

    if not transfer and not primaries and not side_data:
        return {"is_hdr10": None, "is_hlg": None, "is_hdr10plus": None}

    is_hdr10 = transfer in ("smpte2084", "smpte-st-2084") and primaries == "bt2020"
    is_hlg = transfer in ("arib-std-b67", "bt2020-10")
    is_hdr10plus = any(
        (sd.get("side_data_type") or "").lower().startswith("hdr dynamic metadata")
        for sd in side_data
    )
    return {
        "is_hdr10": bool(is_hdr10),
        "is_hlg": bool(is_hlg),
        "is_hdr10plus": bool(is_hdr10plus),
    }


def _derive_dovi(side_data: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse Dolby Vision side_data into discrete flags.

    Side-data shape (ffprobe):

        {
          "side_data_type": "DOVI configuration record",
          "dv_version_major": 1, "dv_version_minor": 0,
          "dv_profile": 8, "dv_level": 5,
          "rpu_present_flag": 1, "el_present_flag": 0,
          "bl_present_flag": 1, "dv_bl_signal_compatibility_id": 1
        }

    Returns ``present=False`` when no DOVI record is in the list.
    """
    record = None
    for sd in side_data:
        if (sd.get("side_data_type") or "").lower().startswith("dovi"):
            record = sd
            break
    if record is None:
        return {
            "present": None,
            "profile": None,
            "bl_compat_id": None,
            "el_present": None,
            "rpu_present": None,
        }
    return {
        "present": True,
        "profile": _coerce_int(record.get("dv_profile")),
        "bl_compat_id": _coerce_int(
            record.get("dv_bl_signal_compatibility_id")
        ),
        "el_present": _coerce_int(record.get("el_present_flag")) == 1,
        "rpu_present": _coerce_int(record.get("rpu_present_flag")) == 1,
    }


# ── v1.10 sweep migration 0040 — helpers for the final batch ────


def _derive_atmos(audio_stream: dict[str, Any]) -> bool | None:
    """Heuristic Atmos detection on an audio stream.

    ffprobe doesn't expose an Atmos flag directly. We rely on the
    JOC / Atmos signature in two places:

    * ``profile`` carries strings like ``Dolby TrueHD + Dolby Atmos``
      or ``Dolby Digital Plus + Dolby Atmos`` on newer builds.
    * ``channel_layout`` lists ``+JOC`` (Joint Object Coding) for
      Atmos-encoded EAC3 streams.

    Returns ``None`` when neither marker is present (we don't
    claim certainty either way for older / partial probes).
    """
    if not audio_stream:
        return None
    profile = (audio_stream.get("profile") or "").lower()
    layout = (audio_stream.get("channel_layout") or "").lower()
    if "atmos" in profile or "joc" in layout:
        return True
    return None


def _derive_audio_bitrate_kbps(audio_stream: dict[str, Any]) -> int | None:
    if not audio_stream:
        return None
    raw = _coerce_int(audio_stream.get("bit_rate"))
    if raw is None:
        return None
    return round(raw / 1000)


# H.264 / HEVC profile strings carry the bit depth and chroma
# indirectly. Detect the explicit markers; return None when the
# string doesn't carry enough info to decide.
_PROFILE_BIT_DEPTH_MAP = {
    "high 10": 10,
    "high10": 10,
    "main 10": 10,
    "high 12": 12,
    "main 12": 12,
    "rext": 10,
    "high 422": 10,
    "high 444": 10,
    "high 4:2:2": 10,
    "high 4:4:4": 10,
}


def _profile_bit_depth_matches(profile: str | None, bit_depth: int | None) -> bool | None:
    """True when profile-implied bit depth agrees with pix_fmt-
    derived bit depth. Returns None when we can't decide either way.
    """
    if profile is None or bit_depth is None:
        return None
    profile_l = profile.lower()
    for marker, depth in _PROFILE_BIT_DEPTH_MAP.items():
        if marker in profile_l:
            return depth == bit_depth
    # Profiles without explicit bit-depth markers (Baseline, Main,
    # High, …) imply 8-bit unless the pix_fmt says otherwise.
    if any(p in profile_l for p in ("baseline", "high", "main")) and "10" not in profile_l and "12" not in profile_l:
        return bit_depth == 8
    return None


def _profile_chroma_matches(profile: str | None, chroma: str | None) -> bool | None:
    """True when profile-implied chroma matches pix_fmt-derived chroma."""
    if profile is None or chroma is None:
        return None
    profile_l = profile.lower()
    if "4:4:4" in profile_l or "high 444" in profile_l:
        return chroma == "4:4:4"
    if "4:2:2" in profile_l or "high 422" in profile_l:
        return chroma == "4:2:2"
    # Default Main / High / Baseline profiles imply 4:2:0.
    if any(p in profile_l for p in ("baseline", "high", "main")):
        return chroma == "4:2:0"
    return None


def _dar_consistent(
    width: int | None,
    height: int | None,
    sar: str | None,
    dar: str | None,
) -> bool | None:
    """Check that (width * sar_num / sar_den) / height ≈ dar.

    Returns ``None`` when any input is missing or malformed; ``True``
    when within 5% tolerance; ``False`` otherwise. The tolerance
    absorbs the fractional rounding in ffprobe's reported aspect
    ratios.
    """
    if not (width and height and sar and dar):
        return None
    try:
        s_num, s_den = (int(x) for x in sar.split(":"))
        d_num, d_den = (int(x) for x in dar.split(":"))
    except (ValueError, TypeError):
        return None
    if s_den == 0 or d_den == 0 or height == 0:
        return None
    declared = d_num / d_den
    computed = (width * s_num / s_den) / height
    if declared == 0:
        return None
    return abs(computed - declared) / declared <= 0.05


_service: FfprobeService | None = None


def get_ffprobe_service() -> FfprobeService:
    global _service
    if _service is None:
        _service = FfprobeService()
    return _service


def reset_ffprobe_service() -> None:
    global _service
    _service = None
