"""v1.11.1 — Needs-attention extra counters.

Pins the contract of ``GET /api/v1/dashboard/attention-stats``:

  * ``executables_count``   — extension-match against the operator's
                              executable allow-list (or the seeded
                              default when nothing is configured).
  * ``vt_suspicious_count`` — ``vt_status IN ('malicious','suspicious')``.
  * ``junk_unknown_count``  — ``category IN ('junk','unknown')``.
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
    db_path = tmp_path / "attention_stats.db"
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
        lib = Library(name="Mix", root_path="/data/mix", kind="movies")
        sess.add(lib)
        await sess.commit()
        return lib.id


async def _seed(
    library_id: str,
    *,
    filename: str,
    extension: str,
    category: str = "media",
    vt_status: str | None = None,
) -> str:
    now = utcnow()
    async with get_database().session() as sess:
        mf = MediaFile(
            library_id=library_id,
            path=f"/data/mix/{filename}",
            relative_path=filename,
            filename=filename,
            extension=extension,
            size_bytes=1024,
            mtime=now,
            category=category,
            severity="ok",
            severity_rank=10,
            has_subtitles=False,
            seen_at=now,
            is_orphaned=False,
            vt_status=vt_status,
        )
        sess.add(mf)
        await sess.commit()
        return mf.id


@pytest.mark.asyncio
async def test_empty_library_returns_zero_counters(
    client: AsyncClient,
) -> None:
    """No files at all → every counter is 0."""
    headers = await _admin_headers(client)
    await _seed_library()

    response = await client.get(
        "/api/v1/dashboard/attention-stats", headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "executables_count": 0,
        "vt_suspicious_count": 0,
        "junk_unknown_count": 0,
    }


@pytest.mark.asyncio
async def test_counts_executables_via_default_allowlist(
    client: AsyncClient,
) -> None:
    """The static ``EXECUTABLE_EXTS`` seed is used when the
    operator hasn't configured a runtime override. ``exe`` and
    ``apk`` qualify; ``mkv`` does not."""
    headers = await _admin_headers(client)
    library_id = await _seed_library()
    await _seed(library_id, filename="setup.exe", extension="exe")
    await _seed(library_id, filename="thing.apk", extension="apk")
    await _seed(library_id, filename="movie.mkv", extension="mkv")

    response = await client.get(
        "/api/v1/dashboard/attention-stats", headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["executables_count"] == 2
    # Other counters quiet — the media file isn't junk + has no vt
    # verdict.
    assert body["vt_suspicious_count"] == 0
    assert body["junk_unknown_count"] == 0


@pytest.mark.asyncio
async def test_counts_vt_malicious_and_suspicious(
    client: AsyncClient,
) -> None:
    """``vt_status`` of ``malicious`` or ``suspicious`` both
    count; ``clean`` / ``not_found`` / ``error`` / NULL do not."""
    headers = await _admin_headers(client)
    library_id = await _seed_library()
    await _seed(
        library_id,
        filename="bad.mkv",
        extension="mkv",
        vt_status="malicious",
    )
    await _seed(
        library_id,
        filename="iffy.mkv",
        extension="mkv",
        vt_status="suspicious",
    )
    await _seed(
        library_id,
        filename="ok.mkv",
        extension="mkv",
        vt_status="clean",
    )
    await _seed(
        library_id, filename="unchecked.mkv", extension="mkv"
    )

    response = await client.get(
        "/api/v1/dashboard/attention-stats", headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["vt_suspicious_count"] == 2


@pytest.mark.asyncio
async def test_counts_junk_and_unknown_categories(
    client: AsyncClient,
) -> None:
    """``junk`` and ``unknown`` both count toward the cleanup
    bucket; ``media`` / ``subtitle`` etc. do not."""
    headers = await _admin_headers(client)
    library_id = await _seed_library()
    await _seed(
        library_id,
        filename="thumb.db",
        extension="db",
        category="junk",
    )
    await _seed(
        library_id,
        filename="weird.xyz",
        extension="xyz",
        category="unknown",
    )
    await _seed(
        library_id,
        filename="movie.mkv",
        extension="mkv",
        category="media",
    )
    await _seed(
        library_id,
        filename="sub.srt",
        extension="srt",
        category="subtitle",
    )

    response = await client.get(
        "/api/v1/dashboard/attention-stats", headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["junk_unknown_count"] == 2
