"""v1.11.1 — Reclaim preview endpoint.

Pins ``POST /api/v1/dashboard/reclaim-preview``:

  * estimate math: ``duration * target_bitrate_kbps * 125`` per
    file → reclaim = max(0, current_size - est_new)
  * filters by source codec, container, min size, min bitrate
  * only counts files whose current bitrate is above the target
    (transcoding to a higher bitrate would inflate)
  * sample list is sorted by per-file reclaim descending and
    capped at 20 entries; aggregates cover the full match
  * empty filter set still works — operator just sees every file
    above the target bitrate as a candidate
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.main import create_app
from app.models.library import Library
from app.models.media import MediaFile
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
    db_path = tmp_path / "reclaim_preview.db"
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


async def _seed_library() -> str:
    async with get_database().session() as sess:
        lib = Library(name="Movies", root_path="/data/movies", kind="movies")
        sess.add(lib)
        await sess.commit()
        return lib.id


async def _seed_file(
    library_id: str,
    *,
    filename: str,
    size_bytes: int,
    duration_seconds: float | None,
    bitrate_kbps: int | None,
    video_codec: str | None = "hevc",
    container: str | None = "mkv",
) -> str:
    now = utcnow()
    async with get_database().session() as sess:
        mf = MediaFile(
            library_id=library_id,
            path=f"/data/movies/{filename}",
            relative_path=filename,
            filename=filename,
            extension=filename.rsplit(".", 1)[-1],
            size_bytes=size_bytes,
            mtime=now,
            category="media",
            severity="ok",
            severity_rank=10,
            has_subtitles=False,
            seen_at=now,
            is_orphaned=False,
            duration_seconds=duration_seconds,
            bitrate_kbps=bitrate_kbps,
            video_codec=video_codec,
            container=container,
        )
        sess.add(mf)
        await sess.commit()
        return mf.id


@pytest.mark.asyncio
async def test_empty_library_zero_reclaim(client: AsyncClient) -> None:
    """No files → zero candidates + zero bytes."""
    headers = await _admin_headers(client)
    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["candidate_count"] == 0
    assert body["est_reclaim_bytes"] == 0
    assert body["samples"] == []
    assert body["target_codec"] == "hevc"
    assert body["target_bitrate_kbps"] == 6000


@pytest.mark.asyncio
async def test_reclaim_math_uses_target_bitrate(
    client: AsyncClient,
) -> None:
    """Reclaim per file = current_size - duration * target_kbps * 125.

    A 2-hour file at 20 Mbps source → 18 GB current.
    At a 6 Mbps target → 5.4 GB target. Reclaim ~12.6 GB.

    The endpoint computes the same equation, so a single seeded
    file should yield those numbers exactly (within rounding)."""
    headers = await _admin_headers(client)
    lib = await _seed_library()
    # 2h * 3600s = 7200s. 20 Mbps = 20000 kbps. Current size =
    # 7200 * 20000 * 125 = 18_000_000_000 bytes.
    await _seed_file(
        lib,
        filename="big.mkv",
        size_bytes=18_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=20000,
    )

    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
        },
    )
    body = response.json()
    assert body["candidate_count"] == 1
    # 7200 * 6000 * 125 = 5_400_000_000
    assert body["total_target_bytes"] == 5_400_000_000
    assert body["est_reclaim_bytes"] == 18_000_000_000 - 5_400_000_000


@pytest.mark.asyncio
async def test_filters_out_files_at_or_below_target_bitrate(
    client: AsyncClient,
) -> None:
    """Files whose current bitrate is at or below the target are
    NOT candidates — transcoding them won't reclaim anything."""
    headers = await _admin_headers(client)
    lib = await _seed_library()
    # Above target → candidate.
    await _seed_file(
        lib,
        filename="big.mkv",
        size_bytes=12_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=14000,
    )
    # At target → not a candidate.
    await _seed_file(
        lib,
        filename="medium.mkv",
        size_bytes=5_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=6000,
    )
    # Below target → not a candidate.
    await _seed_file(
        lib,
        filename="small.mkv",
        size_bytes=3_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=4000,
    )

    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
        },
    )
    body = response.json()
    assert body["candidate_count"] == 1
    assert body["samples"][0]["filename"] == "big.mkv"


@pytest.mark.asyncio
async def test_source_codec_filter(client: AsyncClient) -> None:
    """``source_codecs`` filter restricts the candidate set to
    matching codecs. Files in other codecs drop out even when
    their bitrate is above the target."""
    headers = await _admin_headers(client)
    lib = await _seed_library()
    await _seed_file(
        lib,
        filename="h264.mkv",
        size_bytes=12_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=14000,
        video_codec="h264",
    )
    await _seed_file(
        lib,
        filename="hevc.mkv",
        size_bytes=12_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=14000,
        video_codec="hevc",
    )

    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
            "source_codecs": ["h264"],
        },
    )
    body = response.json()
    assert body["candidate_count"] == 1
    assert body["samples"][0]["filename"] == "h264.mkv"
    assert body["samples"][0]["source_codec"] == "h264"


@pytest.mark.asyncio
async def test_min_size_filter(client: AsyncClient) -> None:
    """``min_size_bytes`` drops everything smaller than the
    threshold — operator wants to focus on the fat files."""
    headers = await _admin_headers(client)
    lib = await _seed_library()
    await _seed_file(
        lib,
        filename="huge.mkv",
        size_bytes=20_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=14000,
    )
    await _seed_file(
        lib,
        filename="medium.mkv",
        size_bytes=2_000_000_000,
        duration_seconds=3600.0,
        bitrate_kbps=14000,
    )

    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
            "min_size_bytes": 5_000_000_000,
        },
    )
    body = response.json()
    assert body["candidate_count"] == 1
    assert body["samples"][0]["filename"] == "huge.mkv"


@pytest.mark.asyncio
async def test_files_missing_duration_or_bitrate_drop_out(
    client: AsyncClient,
) -> None:
    """Files the scanner couldn't probe (no duration / no
    bitrate) drop out — we can't estimate the new size without
    those, and a transcode profile wouldn't be able to act on
    them either."""
    headers = await _admin_headers(client)
    lib = await _seed_library()
    await _seed_file(
        lib,
        filename="probed.mkv",
        size_bytes=12_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=14000,
    )
    await _seed_file(
        lib,
        filename="no_duration.mkv",
        size_bytes=12_000_000_000,
        duration_seconds=None,
        bitrate_kbps=14000,
    )
    await _seed_file(
        lib,
        filename="no_bitrate.mkv",
        size_bytes=12_000_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=None,
    )

    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
        },
    )
    body = response.json()
    assert body["candidate_count"] == 1
    assert body["samples"][0]["filename"] == "probed.mkv"


@pytest.mark.asyncio
async def test_samples_sorted_by_per_file_reclaim_desc(
    client: AsyncClient,
) -> None:
    """The biggest-reclaim files appear first in the sample list
    so the operator sees the highest-impact candidates without
    paging through.

    File A: 3h at 18 Mbps → 24 GB.  Target 6 Mbps → 8 GB. Reclaim 16 GB.
    File B: 2h at 14 Mbps → 12.6 GB. Target 6 Mbps → 5.4 GB. Reclaim 7.2 GB.
    """
    headers = await _admin_headers(client)
    lib = await _seed_library()
    await _seed_file(
        lib,
        filename="A_big.mkv",
        size_bytes=24_300_000_000,
        duration_seconds=10800.0,
        bitrate_kbps=18000,
    )
    await _seed_file(
        lib,
        filename="B_med.mkv",
        size_bytes=12_600_000_000,
        duration_seconds=7200.0,
        bitrate_kbps=14000,
    )

    response = await client.post(
        "/api/v1/dashboard/reclaim-preview",
        headers=headers,
        json={
            "target_codec": "hevc",
            "target_container": "mkv",
            "target_bitrate_kbps": 6000,
        },
    )
    body = response.json()
    assert body["candidate_count"] == 2
    assert [s["filename"] for s in body["samples"]] == [
        "A_big.mkv",
        "B_med.mkv",
    ]
    # First sample's reclaim is bigger than the second's.
    assert (
        body["samples"][0]["est_reclaim_bytes"]
        > body["samples"][1]["est_reclaim_bytes"]
    )
