"""Proactive suggestion engine + auto-approval pipeline (v1.10).

Covers:

* Codec-compatibility heuristic emits a suggestion when a client's
  spec doesn't list the source codec AND the playback combo was
  observed enough times.
* Bitrate-ceiling heuristic stays silent when ``max_upload_mbps`` is
  unset and fires once the operator supplies a ceiling.
* Resolution-ceiling heuristic requires transcoder HW.
* Look-ahead heuristic flags eligibility for auto-approval.
* Auto-approval pipeline respects ``auto_approve_suggestions`` +
  the per-concurrent-item cap.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.integration import Integration
from app.models.library import Library
from app.models.media import MediaFile
from app.models.operator_context import (
    DEFAULT_OPERATOR_CONTEXT_ID,
    OperatorContext,
)
from app.models.playback import PlaybackEvent
from app.models.playback_device import PlaybackDevice
from app.models.rule import Rule
from app.models.rule_suggestion import RuleSuggestion
from app.services.proactive import (
    ProactiveAutoApprovalService,
    ProactiveSuggestionEngine,
)
from app.storage.base import Base
from app.storage.database import get_database


@pytest_asyncio.fixture
async def proactive_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated SQLite DB seeded with the singleton OperatorContext +
    one library and one integration. Tests add playback devices /
    events / media files as needed."""
    db_path = tmp_path / "proactive.db"
    monkeypatch.setenv("AUDITARR_DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv(
        "AUDITARR_SECRET_KEY", "test-key-must-be-at-least-sixteen-chars"
    )

    from app.core.settings import get_settings

    get_settings.cache_clear()
    db = get_database()
    db._engine = None  # noqa: SLF001
    db._sessionmaker = None  # noqa: SLF001

    await db.connect()
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with db.session() as session:
        # Seed singleton OperatorContext (migration 0033 does this on
        # the real install; tests need to insert it explicitly).
        session.add(OperatorContext(id=DEFAULT_OPERATOR_CONTEXT_ID))
        lib = Library(
            name="Movies", root_path="/mnt/media/Movies", kind="movies"
        )
        session.add(lib)
        integration = Integration(
            name="Stub",
            kind="stubplex",
            enabled=True,
            poll_interval_seconds=900,
            config={"base_url": "http://stub/"},
            health_status="ok",
        )
        session.add(integration)
        await session.flush()
        integration_id = integration.id
        library_id = lib.id
        await session.commit()

    yield {
        "db": db,
        "integration_id": integration_id,
        "library_id": library_id,
    }

    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await db.disconnect()
    get_settings.cache_clear()


def _make_device(
    *,
    integration_id: str,
    name: str,
    platform: str,
    product: str | None = None,
    playback_count: int = 5,
    transcode_count: int = 5,
    client_key: str | None = None,
) -> PlaybackDevice:
    return PlaybackDevice(
        integration_id=integration_id,
        client_key=client_key or f"ck-{name}",
        name=name,
        platform=platform,
        product=product or name,
        playback_count=playback_count,
        transcode_count=transcode_count,
        direct_play_count=max(0, playback_count - transcode_count),
        direct_stream_count=0,
        last_seen_at=_dt.datetime.now(_dt.UTC),
    )


def _make_event(
    *,
    integration_id: str,
    media_file_id: str | None,
    upstream_id: str,
    decision: str,
    source_codec: str | None = None,
    source_container: str | None = None,
    source_height: int | None = None,
    device_name: str | None = None,
    minutes_ago: int = 60,
) -> PlaybackEvent:
    return PlaybackEvent(
        integration_id=integration_id,
        media_file_id=media_file_id,
        source_path=f"/mnt/media/Movies/{upstream_id}.mkv",
        decision=decision,
        source_codec=source_codec,
        source_container=source_container,
        source_height=source_height,
        device_name=device_name,
        upstream_id=upstream_id,
        started_at=_dt.datetime.now(_dt.UTC)
        - _dt.timedelta(minutes=minutes_ago),
    )


def _make_media(
    *,
    library_id: str,
    suffix: int,
    video_codec: str,
    container: str = "mkv",
    height: int = 1080,
) -> MediaFile:
    return MediaFile(
        library_id=library_id,
        path=f"/mnt/media/Movies/file-{suffix:04d}.mkv",
        relative_path=f"file-{suffix:04d}.mkv",
        filename=f"file-{suffix:04d}.mkv",
        extension="mkv",
        size_bytes=2_000_000_000,
        bitrate_kbps=15_000,
        mtime=_dt.datetime.now(_dt.UTC),
        category="media",
        severity="ok",
        severity_rank=10,
        has_subtitles=False,
        video_codec=video_codec,
        container=container,
        height=height,
        seen_at=_dt.datetime.now(_dt.UTC),
        is_orphaned=False,
    )


# ── Heuristic: codec compatibility ───────────────────────────


@pytest.mark.asyncio
async def test_codec_compat_emits_when_spec_lacks_source_codec(
    proactive_env,
) -> None:
    """A Chrome client (h264/vp9 only) seeing HEVC transcodes 5×
    should produce a proactive_codec_compat suggestion."""
    db = proactive_env["db"]
    iid = proactive_env["integration_id"]
    lib_id = proactive_env["library_id"]

    async with db.session() as session:
        session.add(
            _make_device(
                integration_id=iid,
                name="Chrome",
                platform="Windows",
                product="Plex Web",
                playback_count=5,
                transcode_count=5,
            )
        )
        for i in range(5):
            session.add(_make_media(library_id=lib_id, suffix=i, video_codec="hevc"))
        for i in range(5):
            session.add(
                _make_event(
                    integration_id=iid,
                    media_file_id=None,
                    upstream_id=f"e{i}",
                    decision="transcode",
                    source_codec="HEVC",  # uppercase to test normalization
                    source_container="mkv",
                    source_height=1080,
                    device_name="Chrome",
                )
            )
        await session.commit()

    async with db.session() as session:
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        engine = ProactiveSuggestionEngine(
            session=session, operator_context=opctx
        )
        suggestions, ctx = await engine.generate()

    codec_suggestions = [
        s for s in suggestions if s.heuristic == "proactive_codec_compat"
    ]
    assert len(codec_suggestions) >= 1
    assert any("HEVC" in s.name or "hevc" in s.evidence.get("codec", "")
               for s in codec_suggestions)
    # Library impact surfaces in evidence.
    s = codec_suggestions[0]
    assert s.evidence["library_files_affected"] == 5


# ── Heuristic: bitrate ceiling ───────────────────────────────


@pytest.mark.asyncio
async def test_bitrate_ceiling_silent_without_uplink(proactive_env) -> None:
    """Without ``max_upload_mbps`` set, the bitrate heuristic should
    refuse to fire — we have no ceiling to compare against."""
    db = proactive_env["db"]

    async with db.session() as session:
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        assert opctx.max_upload_mbps is None
        engine = ProactiveSuggestionEngine(
            session=session, operator_context=opctx
        )
        suggestions, _ = await engine.generate()

    bitrate_suggestions = [
        s for s in suggestions if s.heuristic == "proactive_bitrate_ceiling"
    ]
    assert bitrate_suggestions == []


@pytest.mark.asyncio
async def test_bitrate_ceiling_fires_when_uplink_set(proactive_env) -> None:
    """Once the operator supplies ``max_upload_mbps=50``, the
    heuristic must emit one suggestion with a ceiling computed as
    ``50 × 1000 × 0.8 = 40000`` kbps. We seed 5 media files at
    50 Mbps so the heuristic finds actual files above the ceiling
    (the heuristic now early-returns when zero files are above)."""
    db = proactive_env["db"]
    lib_id = proactive_env["library_id"]

    async with db.session() as session:
        for i in range(5):
            mf = _make_media(library_id=lib_id, suffix=i, video_codec="h264")
            mf.bitrate_kbps = 50_000  # well above the 40k ceiling
            session.add(mf)
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        opctx.max_upload_mbps = 50
        await session.commit()

    async with db.session() as session:
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        engine = ProactiveSuggestionEngine(
            session=session, operator_context=opctx
        )
        suggestions, _ = await engine.generate()

    bitrate_suggestions = [
        s for s in suggestions if s.heuristic == "proactive_bitrate_ceiling"
    ]
    assert len(bitrate_suggestions) == 1
    s = bitrate_suggestions[0]
    assert s.evidence["kbps_ceiling"] == 40_000
    # The rule definition matches against ``bitrate_kbps`` field.
    conditions = s.definition["match"]["all"]
    assert any(
        c["field"] == "bitrate_kbps" and c["op"] == "gt" and c["value"] == 40_000
        for c in conditions
    )


# ── Heuristic: look-ahead → auto-approve eligible ────────────


@pytest.mark.asyncio
async def test_look_ahead_marks_auto_approve_eligible(
    proactive_env,
) -> None:
    """Look-ahead requires a recent transcoder client; when present,
    the heuristic must emit a suggestion with
    ``eligible_for_auto_approve=True``. The look-ahead now reads
    ``last_transcoded_at`` from PlaybackEvent (not from
    ``PlaybackDevice.last_seen_at`` which is touched on any
    playback), so the test seeds real transcode events."""
    db = proactive_env["db"]
    iid = proactive_env["integration_id"]

    async with db.session() as session:
        session.add(
            _make_device(
                integration_id=iid,
                name="Apple TV",
                platform="tvOS",
                product="Plex for Apple TV",
                playback_count=10,
                transcode_count=10,
            )
        )
        for i in range(5):
            session.add(
                _make_event(
                    integration_id=iid,
                    media_file_id=None,
                    upstream_id=f"at{i}",
                    decision="transcode",
                    source_codec="hevc",
                    source_container="mkv",
                    source_height=2160,
                    device_name="Apple TV",
                )
            )
        await session.commit()

    async with db.session() as session:
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        engine = ProactiveSuggestionEngine(
            session=session, operator_context=opctx
        )
        suggestions, _ = await engine.generate()

    look_ahead = [
        s for s in suggestions if s.heuristic == "proactive_look_ahead_tv"
    ]
    assert len(look_ahead) == 1
    assert look_ahead[0].eligible_for_auto_approve is True


# ── Auto-approval pipeline ───────────────────────────────────


@pytest.mark.asyncio
async def test_auto_approval_off_persists_but_does_not_deploy(
    proactive_env,
) -> None:
    """With ``auto_approve_suggestions=False`` (the default), the
    pipeline must persist suggestions as ``pending`` without creating
    any Rule rows."""
    db = proactive_env["db"]
    iid = proactive_env["integration_id"]

    async with db.session() as session:
        session.add(
            _make_device(
                integration_id=iid,
                name="Apple TV",
                platform="tvOS",
                product="Plex for Apple TV",
                playback_count=10,
                transcode_count=10,
            )
        )
        for i in range(5):
            session.add(
                _make_event(
                    integration_id=iid,
                    media_file_id=None,
                    upstream_id=f"aev{i}",
                    decision="transcode",
                    source_codec="hevc",
                    source_container="mkv",
                    source_height=2160,
                    device_name="Apple TV",
                )
            )
        await session.commit()

    async with db.session() as session:
        svc = ProactiveAutoApprovalService(session=session)
        result = await svc.run_once()

    assert result.auto_approve_active is False
    assert result.suggestions_persisted >= 1
    assert result.rules_auto_deployed == 0

    async with db.session() as session:
        # No rules deployed.
        rules = (
            (await session.execute(select(Rule))).scalars().all()
        )
        assert rules == []
        # But pending suggestions exist.
        pending = (
            (
                await session.execute(
                    select(RuleSuggestion).where(
                        RuleSuggestion.status == "pending"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(pending) >= 1
        # The look-ahead suggestion carries the auto-approve flag in
        # evidence so a later run with the toggle on can promote it.
        look_ahead = [
            s for s in pending if s.heuristic == "proactive_look_ahead_tv"
        ]
        assert len(look_ahead) == 1
        assert look_ahead[0].evidence.get("auto_approve_eligible") is True


@pytest.mark.asyncio
async def test_auto_approval_on_deploys_look_ahead(
    proactive_env,
) -> None:
    """When the operator flips ``auto_approve_suggestions=True``,
    the look-ahead suggestion is materialized as a Rule."""
    db = proactive_env["db"]
    iid = proactive_env["integration_id"]

    async with db.session() as session:
        session.add(
            _make_device(
                integration_id=iid,
                name="Apple TV",
                platform="tvOS",
                product="Plex for Apple TV",
                playback_count=10,
                transcode_count=10,
            )
        )
        for i in range(5):
            session.add(
                _make_event(
                    integration_id=iid,
                    media_file_id=None,
                    upstream_id=f"adp{i}",
                    decision="transcode",
                    source_codec="hevc",
                    source_container="mkv",
                    source_height=2160,
                    device_name="Apple TV",
                )
            )
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        opctx.auto_approve_suggestions = True
        opctx.auto_approve_max_concurrent_items = 2
        await session.commit()

    async with db.session() as session:
        svc = ProactiveAutoApprovalService(session=session)
        result = await svc.run_once()

    assert result.auto_approve_active is True
    assert result.rules_auto_deployed == 1

    async with db.session() as session:
        rules = (
            (await session.execute(select(Rule))).scalars().all()
        )
        assert len(rules) == 1
        assert rules[0].name.startswith("Proactive:")
        assert rules[0].enabled is True
        # The deployed rule's suggestion row links back to it.
        deployed_sugg = await session.scalar(
            select(RuleSuggestion).where(
                RuleSuggestion.heuristic == "proactive_look_ahead_tv"
            )
        )
        assert deployed_sugg.status == "deployed"
        assert deployed_sugg.deployed_rule_id == rules[0].id


@pytest.mark.asyncio
async def test_auto_approval_respects_concurrency_cap(
    proactive_env,
) -> None:
    """With the cap already reached, the pipeline must NOT deploy
    any more rules, and must surface the block in the result."""
    db = proactive_env["db"]
    iid = proactive_env["integration_id"]

    async with db.session() as session:
        # Pre-seed the cap: 2 existing auto-deployed proactive rules
        # (origin="proactive_auto" — the cap counts those, not the
        # name prefix, so an operator manually deploying a proactive
        # suggestion via POST /suggestions/{id}/deploy can't sneak
        # past the cap).
        session.add(
            Rule(
                name="Proactive: filler one",
                enabled=True,
                priority=200,
                origin="proactive_auto",
                definition={
                    "match": {
                        "all": [
                            {"field": "category", "op": "eq", "value": "media"}
                        ]
                    },
                    "actions": [
                        {"type": "add_tag", "tag": "filler-one"}
                    ],
                },
            )
        )
        session.add(
            Rule(
                name="Proactive: filler two",
                enabled=True,
                priority=200,
                origin="proactive_auto",
                definition={
                    "match": {
                        "all": [
                            {"field": "category", "op": "eq", "value": "media"}
                        ]
                    },
                    "actions": [
                        {"type": "add_tag", "tag": "filler-two"}
                    ],
                },
            )
        )
        for i in range(5):
            session.add(
                _make_event(
                    integration_id=iid,
                    media_file_id=None,
                    upstream_id=f"acap{i}",
                    decision="transcode",
                    source_codec="hevc",
                    source_container="mkv",
                    source_height=2160,
                    device_name="Apple TV",
                )
            )
        session.add(
            _make_device(
                integration_id=iid,
                name="Apple TV",
                platform="tvOS",
                product="Plex for Apple TV",
                playback_count=10,
                transcode_count=10,
            )
        )
        opctx = await session.scalar(
            select(OperatorContext).where(
                OperatorContext.id == DEFAULT_OPERATOR_CONTEXT_ID
            )
        )
        opctx.auto_approve_suggestions = True
        opctx.auto_approve_max_concurrent_items = 2
        await session.commit()

    async with db.session() as session:
        svc = ProactiveAutoApprovalService(session=session)
        result = await svc.run_once()

    assert result.auto_approve_active is True
    assert result.rules_auto_deployed == 0
    assert result.rules_blocked_by_concurrency_cap >= 1


@pytest.mark.asyncio
async def test_run_once_is_idempotent(proactive_env) -> None:
    """Running the pipeline twice in a row must not insert duplicate
    suggestion rows — the dedup_key check protects against that."""
    db = proactive_env["db"]
    iid = proactive_env["integration_id"]

    async with db.session() as session:
        session.add(
            _make_device(
                integration_id=iid,
                name="Apple TV",
                platform="tvOS",
                product="Plex for Apple TV",
                playback_count=10,
                transcode_count=10,
            )
        )
        for i in range(5):
            session.add(
                _make_event(
                    integration_id=iid,
                    media_file_id=None,
                    upstream_id=f"aid{i}",
                    decision="transcode",
                    source_codec="hevc",
                    source_container="mkv",
                    source_height=2160,
                    device_name="Apple TV",
                )
            )
        await session.commit()

    async with db.session() as session:
        svc = ProactiveAutoApprovalService(session=session)
        first = await svc.run_once()

    async with db.session() as session:
        svc = ProactiveAutoApprovalService(session=session)
        second = await svc.run_once()

    assert second.suggestions_persisted == 0
    assert second.suggestions_skipped_existing == first.suggestions_persisted
