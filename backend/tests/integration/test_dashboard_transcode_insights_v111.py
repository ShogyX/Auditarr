"""v1.11.1 — Silently-costing card aggregates.

Pins ``GET /api/v1/dashboard/transcode-insights``:

  * top video + audio codecs causing transcodes (per-codec counts)
  * top devices triggering transcodes + each device's top reasons
  * top transcode reasons overall
  * direct-play vs transcode totals
  * average source bitrate split by decision
  * range is bounded by ``?days=`` and only counts events inside
    the trailing window
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.main import create_app
from app.models.integration import Integration
from app.models.library import Library
from app.models.media import MediaFile
from app.models.playback import PlaybackEvent
from app.models.user import User
from app.storage.base import Base
from app.storage.cache import get_redis
from app.storage.database import get_database
from app.utils.datetime import utcnow

PASSWORD = "supersecret-password-1!"


@pytest_asyncio.fixture
async def client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    db_path = tmp_path / "transcode_insights.db"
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
    app = create_app()
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as c:
            yield c
    finally:
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await db.disconnect()
        try:
            await get_redis().disconnect()
        except Exception:  # noqa: BLE001
            pass
        get_settings.cache_clear()


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "a@example.com",
            "username": "admin",
            "password": PASSWORD,
        },
    )
    user = response.json()
    async with get_database().session() as sess:
        await sess.execute(
            update(User).where(User.id == user["id"]).values(role="admin")
        )
        await sess.commit()
    login = await client.post(
        "/api/v1/auth/login",
        json={"login": "admin", "password": PASSWORD},
    )
    return {"authorization": f"Bearer {login.json()['access_token']}"}


async def _seed_integration() -> str:
    async with get_database().session() as sess:
        ig = Integration(
            name="plex-test",
            kind="plex",
            enabled=True,
            config={},
        )
        sess.add(ig)
        await sess.commit()
        return ig.id


async def _seed_media_file(*, audio_codec: str | None = "ac3") -> str:
    async with get_database().session() as sess:
        lib = Library(name="Movies", root_path="/data/movies", kind="movies")
        sess.add(lib)
        await sess.flush()
        mf = MediaFile(
            library_id=lib.id,
            path="/data/movies/m.mkv",
            relative_path="m.mkv",
            filename="m.mkv",
            extension="mkv",
            size_bytes=4_000_000_000,
            mtime=utcnow(),
            category="media",
            severity="ok",
            severity_rank=10,
            has_subtitles=False,
            seen_at=utcnow(),
            is_orphaned=False,
            audio_codec=audio_codec,
        )
        sess.add(mf)
        await sess.commit()
        return mf.id


async def _seed_event(
    *,
    integration_id: str,
    decision: str,
    source_codec: str | None = None,
    reason_code: str | None = None,
    device_kind: str | None = None,
    device_name: str | None = None,
    source_bitrate_kbps: int | None = None,
    media_file_id: str | None = None,
    days_ago: float = 0.0,
    upstream_id: str | None = None,
) -> str:
    started = utcnow() - _dt.timedelta(days=days_ago)
    async with get_database().session() as sess:
        ev = PlaybackEvent(
            integration_id=integration_id,
            media_file_id=media_file_id,
            source_path="/data/movies/m.mkv",
            device_kind=device_kind,
            device_name=device_name,
            decision=decision,
            reason_code=reason_code,
            source_codec=source_codec,
            source_bitrate_kbps=source_bitrate_kbps,
            target_codec=None,
            target_bitrate_kbps=None,
            started_at=started,
            upstream_id=upstream_id or f"u-{started.timestamp()}",
        )
        sess.add(ev)
        await sess.commit()
        return ev.id


@pytest.mark.asyncio
async def test_empty_window_returns_zeros(client: AsyncClient) -> None:
    """No events at all → all aggregates empty / zero."""
    headers = await _admin_headers(client)
    response = await client.get(
        "/api/v1/dashboard/transcode-insights?days=30", headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["range_days"] == 30
    assert body["transcode_total"] == 0
    assert body["direct_play_total"] == 0
    assert body["top_video_codecs"] == []
    assert body["top_audio_codecs"] == []
    assert body["top_devices"] == []
    assert body["top_reasons"] == []
    assert body["avg_bitrate_kbps"] == {
        "direct_play_kbps": None,
        "transcode_kbps": None,
    }


@pytest.mark.asyncio
async def test_top_video_codecs_only_counts_transcodes(
    client: AsyncClient,
) -> None:
    """``source_codec`` is grouped + counted, but ONLY for events
    with decision=transcode. Direct-play events are silent on
    this surface."""
    headers = await _admin_headers(client)
    ig = await _seed_integration()
    # 3 hevc transcodes, 1 h264 transcode, 1 hevc direct-play (no
    # contribution).
    for i in range(3):
        await _seed_event(
            integration_id=ig,
            decision="transcode",
            source_codec="hevc",
            upstream_id=f"hevc-{i}",
        )
    await _seed_event(
        integration_id=ig,
        decision="transcode",
        source_codec="h264",
        upstream_id="h264",
    )
    await _seed_event(
        integration_id=ig,
        decision="direct_play",
        source_codec="hevc",
        upstream_id="hevc-dp",
    )

    response = await client.get(
        "/api/v1/dashboard/transcode-insights?days=30", headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["transcode_total"] == 4
    assert body["direct_play_total"] == 1
    # Codecs ordered by count desc.
    assert body["top_video_codecs"] == [
        {"codec": "hevc", "count": 3},
        {"codec": "h264", "count": 1},
    ]


@pytest.mark.asyncio
async def test_top_audio_codecs_joins_media_file(
    client: AsyncClient,
) -> None:
    """The audio codec breakdown joins MediaFile.audio_codec
    because PlaybackEvent doesn't carry that column itself.
    Events whose media_file_id is NULL drop out of the audio
    breakdown (rather than collapsing into a meaningless null
    row)."""
    headers = await _admin_headers(client)
    ig = await _seed_integration()
    truehd_media = await _seed_media_file(audio_codec="truehd")
    for i in range(2):
        await _seed_event(
            integration_id=ig,
            decision="transcode",
            source_codec="hevc",
            media_file_id=truehd_media,
            upstream_id=f"truehd-{i}",
        )
    # Event with no media_file_id — should not appear in the
    # audio breakdown.
    await _seed_event(
        integration_id=ig,
        decision="transcode",
        source_codec="hevc",
        upstream_id="orphan",
    )

    response = await client.get(
        "/api/v1/dashboard/transcode-insights?days=30", headers=headers
    )
    body = response.json()
    assert body["top_audio_codecs"] == [
        {"codec": "truehd", "count": 2},
    ]


@pytest.mark.asyncio
async def test_top_devices_carry_top_reasons(
    client: AsyncClient,
) -> None:
    """Devices ordered by transcode count; each device's
    top_reasons list shows what THAT device most often fails on.

    Apple TV mostly fails on video_codec_unsupported, Roku mostly
    on audio_codec_unsupported. The list per device is the
    most-common reasons FOR THAT DEVICE — not the overall mix."""
    headers = await _admin_headers(client)
    ig = await _seed_integration()
    for i in range(3):
        await _seed_event(
            integration_id=ig,
            decision="transcode",
            device_kind="Apple TV",
            reason_code="video_codec_unsupported",
            upstream_id=f"apple-{i}",
        )
    await _seed_event(
        integration_id=ig,
        decision="transcode",
        device_kind="Apple TV",
        reason_code="audio_codec_unsupported",
        upstream_id="apple-audio",
    )
    for i in range(2):
        await _seed_event(
            integration_id=ig,
            decision="transcode",
            device_kind="Roku",
            reason_code="audio_codec_unsupported",
            upstream_id=f"roku-{i}",
        )

    response = await client.get(
        "/api/v1/dashboard/transcode-insights?days=30", headers=headers
    )
    body = response.json()
    assert len(body["top_devices"]) == 2
    assert body["top_devices"][0]["device"] == "Apple TV"
    assert body["top_devices"][0]["count"] == 4
    # Apple TV's most common reason should be video_codec_unsupported.
    assert (
        body["top_devices"][0]["top_reasons"][0]
        == "video_codec_unsupported"
    )
    # Roku's only reason is audio_codec_unsupported.
    assert body["top_devices"][1]["device"] == "Roku"
    assert body["top_devices"][1]["top_reasons"] == [
        "audio_codec_unsupported"
    ]


@pytest.mark.asyncio
async def test_avg_bitrate_split_by_decision(
    client: AsyncClient,
) -> None:
    """Average source bitrate is reported separately for
    direct-played vs transcoded streams. Confirms the operator's
    "transcoded streams cost more per-stream" insight."""
    headers = await _admin_headers(client)
    ig = await _seed_integration()
    # Three direct-play streams averaging 4 Mbps.
    for kbps in (3000, 4000, 5000):
        await _seed_event(
            integration_id=ig,
            decision="direct_play",
            source_bitrate_kbps=kbps,
            upstream_id=f"dp-{kbps}",
        )
    # Three transcode streams averaging 20 Mbps source.
    for kbps in (18000, 20000, 22000):
        await _seed_event(
            integration_id=ig,
            decision="transcode",
            source_bitrate_kbps=kbps,
            upstream_id=f"tc-{kbps}",
        )

    response = await client.get(
        "/api/v1/dashboard/transcode-insights?days=30", headers=headers
    )
    body = response.json()
    assert body["avg_bitrate_kbps"]["direct_play_kbps"] == 4000
    assert body["avg_bitrate_kbps"]["transcode_kbps"] == 20000


@pytest.mark.asyncio
async def test_days_window_excludes_older_events(
    client: AsyncClient,
) -> None:
    """An event 200 days ago does NOT count when ``?days=30`` is
    queried. The endpoint is range-bounded so the operator can
    align with the dashboard range selector."""
    headers = await _admin_headers(client)
    ig = await _seed_integration()
    await _seed_event(
        integration_id=ig,
        decision="transcode",
        source_codec="hevc",
        days_ago=200,
        upstream_id="old",
    )
    await _seed_event(
        integration_id=ig,
        decision="transcode",
        source_codec="hevc",
        days_ago=5,
        upstream_id="recent",
    )

    response = await client.get(
        "/api/v1/dashboard/transcode-insights?days=30", headers=headers
    )
    body = response.json()
    assert body["transcode_total"] == 1
    assert body["top_video_codecs"] == [{"codec": "hevc", "count": 1}]
